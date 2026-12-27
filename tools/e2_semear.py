# -*- coding: utf-8 -*-
"""Semeador do backlog do E2 (O9.0, 25/11/2026): processos SEI-RJ com OB paga e SEM árvore viram jobs
`arvore:<processo>` do estágio nativo, na PRIORIDADE ÚNICA, com teto por ciclo.

Por que existe: o `sweep_sei` (desligado na religação, `substituida_por: E2`) varria o backlog da fila antiga; o E2
nativo só nasce de evento (`coleta/ob_nova` do e1_eventos, citado, reabertura). Sem este passo, processo com OB paga
que nunca teve árvore ficaria sem entrada.

Ordem: a de `aplicacao/estagios/arvore.fila` = `fluxo/prioridade.ordenar` (plano §3.7 + §16.3): urgente do dono,
os degraus do sei_sweep (legível/à mão/direta grande/lacuna/OSINT/folha por último), o ESCALAR de valor da OB paga do
SIAFE (`ob_paga_sql`, nunca empenho) + bônus de lente, desempate por valor, risco e idade; a cota Couto de 50% é
RESERVA intercalada (`foco.intercalar`), nunca peso. Nunca a posição na árvore nem a ordem/score do arquivo antigo:
as filas antigas (`data/sei_fila_*.json`, `data/bombeiros_sei_fila.json`) só entram como fonte do nº do processo.

Universo semeável = processo com OB paga > 0 OU presente numa fila antiga; fora: quem já tem leitura de árvore
(`arvore_leitura`) ou árvore legada carregada no PG (`arvores`, O3.1) e quem já tem job `arvore:` em qualquer estado (idempotência pela chave; `fila.enfileirar` também
não duplica). Teto por ciclo (`--teto`). Cada job leva `payload.prioridade` = os componentes (`prioridade.explicar`)
e a posição na ordem.

Só LÊ o compliance.db (mode=ro, sem immutable: o banco é vivo) e o PG.

    python -m tools.e2_semear [--teto 40] [--ensaio] [--mostrar 20]
    python -m tools.e2_semear --tac      # processos de Termo de Ajuste de Contas publicados no DOERJ (25/12/2026)
    python -m tools.e2_semear --diretas  # processos de contratação direta grande do SIGA (26/12/2026)
    python -m tools.e2_semear --origens  # processos de origem que a perícia declarou «sem acervo capturado» (26/12/2026)
    python -m tools.e2_semear --atualizar  # processo já lido e não encerrado, depois que a fila principal acaba (27/12/2026)
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "compliance.db"
FILAS_ANTIGAS = ("sei_fila_dinheiro.json", "sei_fila_vinculo_ob.json", "bombeiros_sei_fila.json",
                 "sei_fila_licitacao.json")   # 27/11: processo da licitação citado (tools/e2_licitacao_relacionada)
TETO = 40
COTA_FAMILIA = 0.25                   # família dos urgentes: até 10 de 40 por lote (o resto segue para os vigentes)
CORRELACAO = "e2_semear"
ATUALIZACAO = "atualizacao_periodica"
FILA_ACABOU = 200                     # pedidos de primeira leitura ainda na fila: acima disto a atualização espera
DIAS_PARA_ATUALIZAR = 30
TAC_ALTO = 500_000.0                  # TAC a partir daqui passa à frente da fila; os demais vão na prioridade do contrato
PRIORIDADE_TAC = 44                   # fora da faixa que o priorizar_urgentes recalcula (contrato 50, até 5 degraus)


def filas_antigas(pasta: Path = RAIZ / "data") -> dict[str, set[str]]:
    """Nº de processo das filas antigas (fonte do nº; a ordem delas não vale). Ausente = fonte vazia declarada."""
    out = {}
    for nome in FILAS_ANTIGAS:
        p = pasta / nome
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            out[f"fila_antiga:{nome}"] = set()
            continue
        out[f"fila_antiga:{nome}"] = {str(x.get("sei") or "") for x in d if isinstance(x, dict) and x.get("sei")}
    return out


# 26/12/2026: o registro antigo (data/sei_restritos.json) deixou de barrar o pedido. Ele marcava RESTRITO quando a árvore não abria
# em duas leituras, e só a recusa do SEI prova restrição: das 2.421 marcas que barravam, 55 tinham recusa, 253 já tinham árvore
# lida e 2.113 não tinham prova (907 com OB paga, R$ 3.985.966.975,54). O recusado de fato tem job `arvore:` em quarentena, e
# `ja_tem` o deixa de fora.


def ja_tem(con_pg, legado: bool = True) -> set[str]:
    """Processos com leitura de árvore OU com job `arvore:` (qualquer estado). Tabela ausente = vazio declarado.
    `legado=False` não conta a árvore legada (carga O3.1): para o urgente do dono ela não basta — 417 contratos
    vigentes tinham só a árvore legada, sem captura nenhuma (4/12/2026)."""
    out: set[str] = set()
    if con_pg is None:
        return out
    for t in ("public.arvore_leitura", "public.arvores")[: 2 if legado else 1]:   # E2 nativo e legada (O3.1)
        if con_pg.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0]:
            # árvore com 0 documento é captura que voltou VAZIA, não processo lido: contava como feita e 2.566 processos
            # nunca mais eram pedidos (26/12/2026; um deles com R$ 276,5 mi em OB)
            out |= {r[0] for r in con_pg.execute(f"SELECT DISTINCT processo FROM {t} WHERE n_docs > 0")}
    if con_pg.execute("SELECT to_regclass('fluxo.jobs')").fetchone()[0]:
        out |= {r[0].split(":", 1)[1] for r in con_pg.execute("SELECT chave FROM fluxo.jobs WHERE tipo = 'arvore'")}
    return out


def extras_urgentes(lentes_res: dict) -> dict[str, set[str]]:
    """Fonte do nº das lentes URGENTES do dono (ex.: contratos vigentes do SIGA, 4/12/2026): o processo entra no universo
    do E2 mesmo sem OB nem fila antiga — sem isto a lente só reordenaria quem já estava lá."""
    return {f"lente_urgente:{n}": set(l.processos or ()) for n, l in lentes_res.items() if l.urgente and l.processos}


def familia_dos_urgentes(lentes_res: dict, pasta: Path = RAIZ / "data") -> dict[str, str]:
    """{familiar: processo urgente que o cita} (5/12/2026, perícia passo 1). A contratação de origem mora no processo
    CITADO pelo de pagamento; sem herdar a urgência ele não tem OB própria e nunca era semeado (70 vigentes com família
    conhecida, 674 familiares sem nenhum job de árvore). Fontes: `sei_familia.json` (citação no texto do acervo) e
    `sei_fila_licitacao.json` (licitação citada). O familiar que já é urgente fica como está. Ausente = vazio."""
    from compliance_agent.dominio import processo_id as PI
    urg = set().union(*(set(l.processos or ()) for l in lentes_res.values() if getattr(l, "urgente", False)))
    if not urg:
        return {}
    pares: list[tuple[str, str]] = []
    fam, lic = pasta / "sei_familia.json", pasta / "sei_fila_licitacao.json"
    if fam.exists():
        cita = json.loads(fam.read_text(encoding="utf-8")).get("cita") or {}
        pares += [(pai, filho) for pai, filhos in cita.items() for filho in (filhos or {})]
    if lic.exists():
        pares += [(x.get("origem") or "", x.get("sei") or "") for x in json.loads(lic.read_text(encoding="utf-8"))
                  if isinstance(x, dict)]
    out: dict[str, str] = {}
    for pai, filho in pares:
        pai, filho = PI.chave_processo(pai), PI.chave_processo(filho)
        if pai in urg and filho and filho not in urg:
            out.setdefault(filho, pai)
    return out


def com_familia(lentes_res: dict, familia: dict[str, str]) -> dict:
    """Cópia das lentes com uma lente urgente a mais, `familia_urgente`, só para o semeador (a lente do painel não muda)."""
    from dataclasses import replace
    base = next((l for l in lentes_res.values() if getattr(l, "urgente", False)), None)
    if base is None or not familia:
        return lentes_res
    return {**lentes_res, "familia_urgente": replace(base, nome="familia_urgente", processos=frozenset(familia),
                                                     prioridade=0.0)}


def selecionar(fonte: sqlite3.Connection, excluir: set[str], teto: int, extras: dict[str, set[str]],
               lentes_res: dict | None = None, fila=None, excluir_urgente: set[str] | None = None,
               familia: set[str] | None = None, cota_familia: float = COTA_FAMILIA) -> list[tuple]:
    """[(item, explicar, posição)] — os `teto` primeiros semeáveis na ordem única. A família dos urgentes ocupa no
    máximo `cota_familia` do lote (5/12/2026: sem cota ela levava 40 de 40 e os vigentes sem job paravam)."""
    teto_fam = math.ceil(teto * cota_familia) if familia else 0
    n_fam = 0
    from compliance_agent.aplicacao.estagios import arvore as A
    if lentes_res is None:
        from compliance_agent.fluxo import lentes as L
        lentes_res, _ = L.resolver(L.carregar(), fonte)
    antigas = set().union(*(v for k, v in extras.items() if k.startswith("fila_antiga:"))) if extras else set()
    from compliance_agent.dominio import processo_id as PI
    antigas = {PI.chave_processo(p) for p in antigas} - {None, ""}
    out = []
    for pos, (it, e) in enumerate((fila or A.fila)(fonte, lentes_res, None, extras=extras), start=1):
        urgente = bool((e.get("sinais") or {}).get("urgente_dono"))
        # urgente do dono (lente `urgente`, ex.: contratos vigentes — 4/12/2026) entra mesmo sem OB paga
        fora = excluir_urgente if (urgente and excluir_urgente is not None) else excluir
        if it.processo in fora or not (it.ob_paga > 0 or it.processo in antigas or urgente):
            continue
        if familia and it.processo in familia:
            if n_fam >= teto_fam:
                continue
            n_fam += 1
        out.append((it, e, pos))
        if len(out) >= teto:
            break
    return out


def semear(con_fluxo, g, escolhidos: list[tuple], familia: dict[str, str] | None = None) -> dict:
    """Enfileira `arvore:<processo>` com o contrato do estágio nativo E2. Idempotente pela chave."""
    from compliance_agent.fluxo import fila
    c = g.contrato_do_estagio("E2")
    base = g.payload_do_estagio("E2")
    novos = 0
    for it, e, pos in escolhidos:
        p = {**base, "processo": it.processo, "prioridade": {**e, "posicao": pos}, "origem": CORRELACAO}
        if familia and it.processo in familia:      # priorizar_urgentes mantém o citado do urgente 1 ponto à frente
            p["citado_por"] = familia[it.processo]
        if fila.enfileirar(con_fluxo, "arvore", f"arvore:{it.processo}", p, prioridade=c["prioridade"],
                           recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
                           correlation_id=CORRELACAO) is not None:
            novos += 1
    return {"escolhidos": len(escolhidos), "novos": novos}


def tac_sem_job(fonte: sqlite3.Connection, excluir: set[str]) -> list[tuple[str, float]]:
    """[(processo, valor publicado)] dos TACs do DOERJ ainda sem árvore pedida, do maior ao menor. O semeador por OB leva
    40 por ciclo e não conhece o Diário: em 25/12/2026, 11.824 dos 14.418 processos de TAC nunca tinham sido pedidos."""
    from compliance_agent.dominio import processo_id as PI
    soma: dict[str, float] = {}
    for p, v in fonte.execute("SELECT processo, valor FROM doerj_tac WHERE processo <> ''"):
        k = PI.chave_processo(p)
        if k and k not in excluir:
            soma[k] = soma.get(k, 0.0) + (v or 0.0)
    return sorted(soma.items(), key=lambda x: (-x[1], x[0]))


DIRETA_MINIMA, DIRETAS_DESDE = 3_000_000.0, "2023"


def diretas_sem_job(fonte: sqlite3.Connection, excluir: set[str]) -> list[tuple[str, float]]:
    """[(processo, valor contratado)] das dispensas e inexigibilidades grandes do SIGA ainda sem árvore pedida, do maior ao menor.
    O pagamento corre em outro processo, então o da contratação não tem OB e o semeador por OB nunca o pedia (26/12/2026: 413
    processos, R$ 6,66 bi). Fora: concessionárias de luz, água, gás e telefonia."""
    from compliance_agent.dominio import processo_id as PI
    from compliance_agent.fracionamento_siafe import _CREDOR_CONCESSIONARIA
    soma: dict[str, float] = {}
    for p, v, f in fonte.execute(
            "SELECT processo, valor_contrato, fornecedor FROM contratos_siga WHERE data_contratacao >= ? AND "
            "(tipo_aquisicao LIKE 'Inexig%' OR tipo_aquisicao LIKE 'Dispensa%')", (DIRETAS_DESDE,)):
        k = PI.chave_processo(p or "")
        if k and k not in excluir and not _CREDOR_CONCESSIONARIA.search(f or ""):
            soma[k] = soma.get(k, 0.0) + (v or 0.0)
    return sorted(((k, v) for k, v in soma.items() if v >= DIRETA_MINIMA), key=lambda x: (-x[1], x[0]))


def origens_sem_job(con_pg, excluir: set[str]) -> list[tuple[str, float]]:
    """[(processo, nº de laudos)] das origens que a perícia vigente declarou «sem acervo capturado» e ninguém pediu, da mais
    citada à menos. O E11 só pede a árvore do periciado: 26/12/2026, 449 origens de 285 laudos nunca tinham sido pedidas."""
    from compliance_agent.dominio import processo_id as PI
    laudos: dict[str, set] = {}
    for p, laudo in con_pg.execute(
            "SELECT f->>'processo', l.processo FROM sombra.laudos_v2 l, jsonb_array_elements(l.cobertura->'origem'->'fora') f "
            "WHERE l.vigente AND jsonb_typeof(l.cobertura->'origem'->'fora') = 'array' AND f->>'motivo' = 'sem acervo capturado'"):
        k = PI.chave_processo(p or "")
        if k and k not in excluir:
            laudos.setdefault(k, set()).add(laudo)
    return sorted(((k, float(len(v))) for k, v in laudos.items()), key=lambda x: (-x[1], x[0]))


def abertos_a_atualizar(con_pg, teto: int, dias: int = DIAS_PARA_ATUALIZAR) -> list[str]:
    """Processos já lidos que o SEI pode ter feito andar: sem «Termo de Encerramento de Processo» entre os 3 últimos
    documentos, lidos há mais de `dias` e sem pedido em aberto. Primeiro os que têm laudo vigente, depois o mais antigo.
    O processo que recebe OB nova volta na hora, pelo evento coleta/ob_nova; aqui entram aditivo, parecer e contas."""
    return [r[0] for r in con_pg.execute("""
        WITH u AS (SELECT DISTINCT ON (processo) processo, docs, lida_em FROM public.arvore_leitura
                    WHERE n_docs > 0 ORDER BY processo, id DESC)
        SELECT u.processo FROM u JOIN fluxo.jobs j ON j.chave = 'arvore:' || u.processo AND j.estado = 'feito'
         WHERE u.lida_em < now() - make_interval(days => %s)
           AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(u.docs) WITH ORDINALITY d(v, o)
                            WHERE o > jsonb_array_length(u.docs) - 3 AND v->>'titulo' ILIKE 'termo de encerramento de processo%%')
         ORDER BY NOT EXISTS (SELECT 1 FROM sombra.laudos_v2 l WHERE l.processo = u.processo AND l.vigente), u.lida_em, u.processo
         LIMIT %s""", (dias, teto))]


def _main_atualizar(a) -> int:
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    con = fila.conectar()
    try:
        espera = con.execute("SELECT count(*) FROM fluxo.jobs WHERE tipo = 'arvore' AND estado = 'fila' "
                             "AND correlation_id IS DISTINCT FROM %s", (ATUALIZACAO,)).fetchone()[0]
        if espera > FILA_ACABOU and not a.ensaio:
            print(f"e2_semear: atualização espera a fila principal ({espera} pedidos)")
            return 0
        alvos = abertos_a_atualizar(con, a.teto)
        g = G.carregar()
        c, base = g.contrato_do_estagio("E2"), g.payload_do_estagio("E2")
        novos = 0 if a.ensaio else sum(
            fila.enfileirar(con, "arvore", f"arvore:{p}", {**base, "processo": p, "origem": ATUALIZACAO}, prioridade=c["prioridade"],
                            recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"], correlation_id=ATUALIZACAO,
                            reabrir=True) is not None for p in alvos)
    finally:
        con.close()
    for p in alvos[: a.mostrar if a.ensaio else 0]:
        print(f"  {p}")
    print(f"e2_semear: semeados {novos} de {len(alvos)} (atualização de processo aberto{', ENSAIO' if a.ensaio else ''})")
    return 0


def semear_tac(con_fluxo, g, processos: list[tuple[str, float]], origem: str = "tac_doerj", alto: float = TAC_ALTO) -> int:
    """Enfileira `arvore:<processo>` dos TACs (ou das diretas); idempotente pela chave. Devolve quantos entraram."""
    from compliance_agent.fluxo import fila
    c, base = g.contrato_do_estagio("E2"), g.payload_do_estagio("E2")
    return sum(fila.enfileirar(con_fluxo, "arvore", f"arvore:{p}", {**base, "processo": p, "origem": origem, "valor_tac": round(v, 2)},
                               prioridade=min(PRIORIDADE_TAC, c["prioridade"]) if v >= alto else c["prioridade"],
                               recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
                               correlation_id=origem) is not None for p, v in processos)


def _motivo(e: dict) -> str:
    s = e.get("sinais") or {}
    partes = [f"OB paga R$ {s.get('ob_paga', 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")]
    partes += [n for n in ("manual", "legivel", "lacuna_provada", "osint", "couto") if s.get(n)]
    if e.get("direta_grande"):
        partes.append("direta_grande")
    if s.get("folha"):
        partes.append("folha(rebaixada)")
    if s.get("lente"):
        partes.append(f"lente {s['lente']} (+{e.get('bonus_lente', 0)})")
    return "; ".join(partes)


def _main_tac(a) -> int:
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    con = fila.conectar()
    fonte = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        fora = ja_tem(con, legado=False)
        if a.origens:
            alvos, origem, nome, alto = origens_sem_job(con, fora), "origem_da_pericia", "origem citada em laudo", 0.0
        else:
            escolher, origem, nome = ((diretas_sem_job, "contratos_siga", "contratação direta do SIGA") if a.diretas
                                      else (tac_sem_job, "tac_doerj", "TAC do DOERJ"))
            alvos, alto = escolher(fonte, fora), TAC_ALTO
        novos = 0 if a.ensaio else semear_tac(con, G.carregar(), alvos, origem, alto)
    finally:
        fonte.close()
        con.close()
    for p, v in alvos[: a.mostrar if a.ensaio else 0]:
        print(f"  {p:<28} {v:.0f} laudo(s)" if a.origens
              else f"  {p:<28} R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    print(f"e2_semear: semeados {novos} de {len(alvos)} ({nome}{', ENSAIO' if a.ensaio else ''})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.e2_semear")
    ap.add_argument("--teto", type=int, default=TETO)
    ap.add_argument("--ensaio", action="store_true", help="só mostra os escolhidos com o motivo; não grava")
    ap.add_argument("--mostrar", type=int, default=20)
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--tac", action="store_true", help="só os processos de TAC publicados no DOERJ, sem teto")
    ap.add_argument("--diretas", action="store_true", help="só as contratações diretas grandes do SIGA, sem teto")
    ap.add_argument("--origens", action="store_true", help="só as origens que a perícia declarou faltar, sem teto")
    ap.add_argument("--atualizar", action="store_true", help="relê processo não encerrado, só depois que a fila principal acaba")
    a = ap.parse_args(argv)
    if a.atualizar:
        return _main_atualizar(a)
    if a.tac or a.diretas or a.origens:
        return _main_tac(a)
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.evidencias import dsn_vigente
    from compliance_agent.fluxo import grafo as G
    fonte = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    pg = None
    try:
        if dsn_vigente():
            from compliance_agent.fluxo import schema
            pg = schema.conectar_leitura(dsn_vigente())
        extras = {**A.extras_locais(None), **filas_antigas()}
        if pg is not None and pg.execute("SELECT to_regclass('public.processos')").fetchone()[0]:
            extras["identidade_pg"] = {r[0] for r in pg.execute("SELECT processo FROM public.processos")}
        from compliance_agent.fluxo import lentes as L
        lentes_res, _ = L.resolver(L.carregar(), fonte)
        # a família só depois do pai: o vigente cujo processo já tem job/árvore nativa puxa a contratação de origem;
        # sem isso os familiares (com mais sinais) passavam à frente de 2.905 vigentes ainda sem job (medido 5/12)
        nativos = ja_tem(pg, legado=False) if pg is not None else set()
        familia = {f: pai for f, pai in familia_dos_urgentes(lentes_res).items() if pai in nativos}
        lentes_res = com_familia(lentes_res, familia)
        extras.update(extras_urgentes(lentes_res))
        excluir = ja_tem(pg)
        escolhidos = selecionar(fonte, excluir, a.teto, extras, lentes_res,
                                excluir_urgente=ja_tem(pg, legado=False), familia=set(familia))
    finally:
        fonte.close()
        if pg is not None:
            pg.close()
    for it, e, pos in escolhidos[: a.mostrar]:
        print(f"  #{pos:>6}  {it.processo:<28} {_motivo(e)}")
    if a.ensaio:
        print(f"e2_semear: ENSAIO — {len(escolhidos)} escolhido(s) (teto {a.teto}), {len(excluir)} já com árvore/job; "
              "nada gravado")
        return 0
    from compliance_agent.fluxo import fila
    con = fila.conectar()
    try:
        r = semear(con, G.carregar(), escolhidos, familia)
    finally:
        con.close()
    print(f"e2_semear: semeados {r['novos']} de {r['escolhidos']} (teto {a.teto})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
