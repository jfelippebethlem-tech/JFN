# -*- coding: utf-8 -*-
"""Urgente do dono em TODA a cadeia (4/12/2026, dono: «priorizar as perícias de todos os contratos vigentes no Governo
do Estado do RJ»).

Por que existe: dentro de um estágio todo job tem a MESMA `prioridade` (a do contrato do yaml: E2 = 50, E11 = 40…) e
a fila anda por chegada (`fila.reservar`: ORDER BY prioridade, …, disponivel_em). A faixa 0 da prioridade única só
escolhe QUAIS processos o semeador do E2 põe na fila — com 8.552 árvores na frente e ~99 feitas por dia, o vigente
semeado hoje esperaria ~86 dias. Esta rotina põe o job em fila de processo de lente `urgente` UM ponto à frente do
seu estágio (prioridade do contrato − 1). Os contratos são múltiplos de 5: o −1 nunca passa outro estágio.

  · só jobs NATIVOS em 'fila' com `payload.processo` e prioridade == a do contrato do estágio (idempotente; o que o
    dono ajustou à mão fica como está);
  · `planejador.reaplicar_contrato` (yaml recarregado) devolve ao valor do contrato — a próxima rodada (10 min) refaz;
  · desligar = tirar `urgente: true` da lente em config/lentes.yaml (a rotina passa a não achar ninguém) e rodar com
    `--desfazer` (volta os ajustados ao valor do contrato).

    python -m tools.priorizar_urgentes [--aplicar] [--desfazer]

15/12/2026 (dono, item 26: «fila por valor»): dois degraus à frente do estágio. Urgente do dono (ou citado por ele) =
contrato − 2; processo com OB PAGA ≥ VALOR_ALTO no SIAFE (régua `dominio.pagamento.ob_paga_sql`) = contrato − 1; o
resto = contrato. Medido na fila da árvore: 1.811 de 15.451 (12%) ≥ R$ 1 mi — cerca de um dia de vazão do E2.
17/12/2026 (dono: «vamos dar prioridade nas pericias ao periodo governo couto agora»): processo com OB PAGA emitida a
partir de `governo_couto.INICIO` sobe MAIS 3 pontos, com teto em contrato − 4 (o −5 empataria com o estágio anterior):
Couto comum = −3 (à frente do urgente de fora do período, −2); Couto com valor alto ou urgente = −4.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "compliance.db"


VALOR_ALTO = 1_000_000.00


def pago_por_processo(fonte: sqlite3.Connection) -> dict[str, float]:
    """{processo (chave canônica): soma da OB paga}, de todas as UGs."""
    from compliance_agent.dominio import processo_id as PI
    from compliance_agent.dominio.pagamento import ob_paga_sql
    pago, soma = ob_paga_sql(fonte), {}
    for p, v in fonte.execute(f"SELECT processo, SUM(CASE WHEN {pago} THEN valor ELSE 0 END) FROM ob_orcamentaria_siafe "
                              "WHERE COALESCE(processo, '') <> '' GROUP BY 1"):
        k = PI.chave_processo(p)
        if k:
            soma[k] = soma.get(k, 0.0) + float(v or 0.0)
    return soma


def pagos_em_outro_processo(fonte: sqlite3.Connection) -> set[str]:
    """Contrato num processo e fatura em outro: pago pelo empenho deste ou pelo que a observação da OB diz (`fatos.ob_paga_por_processo`).
    31/12/2026: dos 905 processos «sem OB» da fila da perícia, 162 foram pagos assim (R$ 1,14 bilhão)."""
    from compliance_agent.aplicacao.estagios.fatos import ob_paga_por_processo
    from compliance_agent.dominio import processo_id as PI
    return {c for k, (v, _) in ob_paga_por_processo(fonte).items() if v > 0 and (c := PI.chave_processo(k))}


def do_periodo_couto(fonte: sqlite3.Connection) -> set[str]:
    """Processos (chave canônica) com OB paga emitida em `governo_couto.INICIO` ou depois. `data_emissao` do SIAFE é
    TEXTO DD/MM/AAAA (ordenar cru ordena por dia): compara em AAAA-MM-DD; linha fora do formato não entra."""
    from compliance_agent import governo_couto as GC
    from compliance_agent.dominio import processo_id as PI
    from compliance_agent.dominio.pagamento import ob_paga_sql
    iso = "(substr(data_emissao, 7, 4) || '-' || substr(data_emissao, 4, 2) || '-' || substr(data_emissao, 1, 2))"
    sql = (f"SELECT DISTINCT processo FROM ob_orcamentaria_siafe WHERE COALESCE(processo, '') <> '' "
           f"AND {ob_paga_sql(fonte)} AND data_emissao GLOB '[0-3][0-9]/[01][0-9]/[12][0-9][0-9][0-9]*' AND {iso} >= ?")
    return {k for (p,) in fonte.execute(sql, (str(GC.INICIO)[:10],)) if (k := PI.chave_processo(p))}


COUTO_A_MAIS, TETO_DEGRAUS = 3, 4


def urgentes(fonte: sqlite3.Connection) -> dict[str, frozenset[str]]:
    """{lente: processos} das lentes urgentes do dono, derivados da fonte."""
    from compliance_agent.fluxo import lentes as L
    res, _ = L.resolver(L.carregar(), fonte)
    return {n: l.processos for n, l in res.items() if l.urgente and l.processos}


# o CAMINHO até a perícia e a conferência dela; fora: E7 arquivar (guarda o original), E9/E13–E18 (manutenção/visões)
CADEIA = ("E2", "E3", "E4", "E5", "E6", "E8", "E10", "E11", "E12")


def prioridades_base() -> dict[str, int]:
    """{tipo: prioridade do contrato} dos estágios da CADEIA até a perícia."""
    from compliance_agent.fluxo import grafo as G
    g = G.carregar()
    return {g.estagios[ek].tipo: int(g.contrato_do_estagio(ek)["prioridade"]) for ek in CADEIA}


# o processo é urgente OU foi citado por um urgente (5/12/2026, perícia passo 1: a contratação de origem mora no citado
# — com ele no fim da FIFO do E2, a família do vigente nunca chegava ao acervo e a perícia lia só o pagamento)
_DO_URGENTE = ("(COALESCE(payload->>'processo', '') = ANY(%s) OR COALESCE(payload->>'citado_por', '') = ANY(%s))")


def de_pericia_nova(con) -> set[str]:
    """18/12/2026 (dono: «queremos novas pericias»): processo com perícia (E11) esperando na fila, elegível agora — a
    re-perícia estacionada (disponivel_em no futuro) fica de fora. A cadeia dele vai ao teto (contrato − 4)."""
    return {p for (p,) in con.execute("SELECT payload->>'processo' FROM jobs WHERE tipo = 'periciar' AND estado = 'fila' "
                                      "AND disponivel_em <= now() AND payload ? 'processo'")}


# 23/12/2026 (medido): gravar tudo numa instrução só prendia dezenas de milhares de jobs por ~1 min; a reserva escolhia um
# deles, esperava COM a trava global na mão e as 4 máquinas paravam de pegar trabalho. Em lotes a espera é de milissegundos.
LOTE_GRAVA = 500


def aplicar(con, procs: set[str], base: dict[str, int], desfazer: bool = False,
            valor: set[str] = frozenset(), couto: set[str] = frozenset(),
            nova: set[str] = frozenset()) -> dict[str, int]:
    """Ajusta (ou desfaz) e devolve {tipo: subiram, tipo:devolvidos: voltaram ao contrato}. Uma instrução por tipo,
    só sobre 'fila' e só na faixa contrato−2…contrato (o que o dono pôs à mão fora dela fica como está)."""
    out: dict[str, int] = {}
    lista, val, cou, nov = sorted(procs), sorted(valor), sorted(couto), sorted(nova)
    for tipo, pr in sorted(base.items()):
        if desfazer:
            n = con.execute("UPDATE jobs SET prioridade = %s WHERE tipo = %s AND estado = 'fila' "
                            "AND prioridade BETWEEN %s AND %s", (pr, tipo, pr - TETO_DEGRAUS, pr - 1)).rowcount
            if n:
                out[tipo] = n
            continue
        mudar = con.execute(
            "SELECT id, antes, novo FROM (SELECT id, prioridade AS antes, %s - LEAST(%s, CASE WHEN " + _DO_URGENTE + " THEN 2 "
            "WHEN COALESCE(payload->>'processo', '') = ANY(%s) THEN 1 ELSE 0 END "
            "+ CASE WHEN COALESCE(payload->>'processo', '') = ANY(%s) THEN %s ELSE 0 END "
            "+ CASE WHEN COALESCE(payload->>'processo', '') = ANY(%s) THEN %s ELSE 0 END) AS novo FROM jobs "
            "WHERE tipo = %s AND estado = 'fila' AND prioridade BETWEEN %s AND %s) a WHERE novo <> antes ORDER BY id",
            (pr, TETO_DEGRAUS, lista, lista, val, cou, COUTO_A_MAIS, nov, TETO_DEGRAUS, tipo,
             pr - TETO_DEGRAUS, pr)).fetchall()
        novos = [r[0] for i in range(0, len(mudar), LOTE_GRAVA) for r in con.execute(
            "UPDATE jobs j SET prioridade = a.novo FROM unnest(%s::bigint[], %s::int[], %s::int[]) a(id, antes, novo) "
            "WHERE j.id = a.id AND j.estado = 'fila' AND j.prioridade = a.antes RETURNING a.novo",
            [list(x) for x in zip(*mudar[i:i + LOTE_GRAVA])]).fetchall()]
        subiram, voltaram = sum(1 for x in novos if x < pr), sum(1 for x in novos if x == pr)
        if subiram:
            out[tipo] = subiram
        if voltaram:            # deixou de ser urgente/valor alto (a régua mudou ou o contrato venceu)
            out[f"{tipo}:devolvidos"] = voltaram
    return out


# 23/12/2026 (dono: «vamos focar todo esforço em deixar tudo pronto para perícias»): MEDIDO — 7.512 `fatos` na fila; 788
# processos esperavam UM documento de OCR e 589 esperavam dois, no meio de 24.683 documentos por ordem de chegada.
# Quem está a poucos documentos de ficar pronto passa na frente. O OCR pesa 3 (lê e ainda confere os números). Faixas
# 30–36: fora dos degraus do contrato acima, que assim não as desfazem.
CUSTO_POR_FAIXA = (3, 6, 9, 15, 30, 60, 120)
FAIXA_QUASE_PRONTO = 30
PESO_OCR = 3
# 31/12/2026 (medido): contar documento tratava igual o de 1 e o de 1.276 páginas. Com as mesmas 600 mil páginas lidas, a ordem
# por documento completa 2.907 processos e a ordem por página, 14.834. `paginas_ocr` nasce em `planejador.jobs_nativos`.
CUSTO_OCR_SQL = f"GREATEST({PESO_OCR}, COALESCE((x.payload->>'paginas_ocr')::int, 1) + 2)"


def quase_prontos(con) -> dict[int, list[str]]:
    """{prioridade: processos} dos que têm `fatos` na fila, nada de árvore/captura pendente e pouca leitura faltando.

    29/12/2026 (medido): agrupar o 1 milhão de pendências da fila levava 62 s de banco por volta. Agora parte dos processos
    com `fatos` e busca as pendências de cada um pelo índice, parando na primeira que já o tira de todas as faixas."""
    out: dict[int, list[str]] = {}
    teto = CUSTO_POR_FAIXA[-1]
    for p, custo in con.execute(
            "WITH alvo AS MATERIALIZED (SELECT DISTINCT payload->>'processo' AS p FROM jobs WHERE tipo = 'fatos' AND estado = 'fila'), "
            "res AS MATERIALIZED (SELECT payload->>'processo' AS p, tipo, payload FROM jobs WHERE estado = 'reservado' AND tipo = ANY(%(t)s)) "
            "SELECT a.p, d.custo FROM alvo a CROSS JOIN LATERAL (SELECT sum(CASE WHEN x.tipo = 'ocr' THEN " + CUSTO_OCR_SQL + " ELSE 1 END) AS custo, "
            "count(*) FILTER (WHERE x.tipo IN ('arvore', 'capturar')) AS cap FROM ("
            "(SELECT j.tipo, j.payload FROM jobs j WHERE j.estado = 'fila' AND j.payload->>'processo' = a.p AND j.tipo = ANY(%(t)s) "
            "LIMIT %(lim)s) UNION ALL SELECT r.tipo, r.payload FROM res r WHERE r.p = a.p LIMIT %(lim)s) x) d "
            "WHERE d.cap = 0 AND d.custo <= %(teto)s ORDER BY 1",
            {"t": list(_LEITURA), "teto": teto, "lim": teto + 1}):
        faixa = next(i for i, t in enumerate(CUSTO_POR_FAIXA) if custo <= t)
        out.setdefault(FAIXA_QUASE_PRONTO + faixa, []).append(p)
    return out


def adiantar_quase_prontos(con) -> int:
    """Só troca de faixa quem está nela ou atrás dela: o que já está à frente de 30 (prova, pedido à mão) não é rebaixado."""
    n, faixas = 0, quase_prontos(con)
    for pr, procs in sorted(faixas.items()):
        for i in range(0, len(procs), 50):          # poucos processos por vez: ver LOTE_GRAVA
            n += con.execute("UPDATE jobs SET prioridade = %s WHERE estado = 'fila' AND tipo IN ('texto', 'ocr', 'confirmar_ocr') "
                             "AND prioridade <> %s AND prioridade >= %s AND payload->>'processo' = ANY(%s)",
                             (pr, pr, FAIXA_QUASE_PRONTO, procs[i:i + 50])).rowcount
    return n + devolver_ocr_longo(con, {p for procs in faixas.values() for p in procs})


def devolver_ocr_longo(con, perto: set[str]) -> int:
    """O OCR que está nas faixas de quase pronto e já não cabe nelas volta ao contrato: sem isto o documento de mil páginas fica na
    frente para sempre. Fora o processo cuja leitura de fatos foi adiantada pelo valor pago: a ordem dele é de `priorizar_couto_pericia`."""
    from tools.priorizar_couto_pericia import FAIXAS_FATOS
    valor = {p for (p,) in con.execute("SELECT DISTINCT payload->>'processo' FROM jobs WHERE tipo = 'fatos' AND estado = 'fila' "
                                       "AND prioridade <= %s", (FAIXAS_FATOS[-1][1],))}
    ultima = FAIXA_QUASE_PRONTO + len(CUSTO_POR_FAIXA) - 1
    ids = [i for i, p in con.execute("SELECT id, payload->>'processo' FROM jobs WHERE tipo = 'ocr' AND estado = 'fila' AND prioridade "
                                     "BETWEEN %s AND %s ORDER BY id", (FAIXA_QUASE_PRONTO, ultima)) if p not in perto and p not in valor]
    base, n = prioridades_base()["ocr"], 0
    for i in range(0, len(ids), LOTE_GRAVA):
        n += con.execute("UPDATE jobs SET prioridade = %s WHERE id = ANY(%s) AND estado = 'fila' AND prioridade BETWEEN %s AND %s",
                         (base, ids[i:i + LOTE_GRAVA], FAIXA_QUASE_PRONTO, ultima)).rowcount
    return n


PRIORIDADE_PROVA = 21           # logo abaixo do que serve perícia pronta (3 a 20)


def certames_sem_julgamento(con, esquema_captura: str = "public") -> set[str]:
    if con.execute("SELECT to_regclass(%s)", (f"{esquema_captura}.julgamento_sei",)).fetchone()[0] is None:
        return set()
    return {r[0] for r in con.execute(f"SELECT processo FROM {esquema_captura}.julgamento_sei WHERE resultado IS NULL")}


def adiantar_provas(con, pagos: set[str], certames: set[str] = frozenset()) -> int:
    """Texto marcado `prova` na expansão (texto.peca_de_prova) de processo com OB paga, e `certame` (texto.peca_de_certame) da
    licitação cujo julgamento ainda não foi achado. O adiamento não mexe na prioridade: o job que espera um nó volta neste
    mesmo degrau."""
    ids = [i for i, p, prova in con.execute("SELECT id, payload->>'processo', payload ? 'prova' FROM jobs WHERE tipo = 'texto' AND "
                                            "estado = 'fila' AND prioridade > %s AND payload ?| ARRAY['prova', 'certame'] ORDER BY id",
                                            (PRIORIDADE_PROVA,)) if p in (pagos if prova else certames)]
    return sum(con.execute("UPDATE jobs SET prioridade = LEAST(prioridade, %s) WHERE id = ANY(%s) AND estado = 'fila'",
                           (PRIORIDADE_PROVA, ids[i:i + LOTE_GRAVA])).rowcount for i in range(0, len(ids), LOTE_GRAVA))


def acordar_leitura_completa(con) -> int:
    """`fatos` reprovado na porta espera 6 h (supervisor.ESPERA_TEXTO_S). 23/12/2026 MEDIDO: 147 processos cuja última
    leitura terminou DEPOIS da reprovação, sem nada pendente, dormiam esse prazo. Voltam já; uma vez por mudança (a
    nova tentativa põe `iniciado_em` à frente da última leitura). Adiamento por cota ou ordem do dono (mais de 7 h)
    não é tocado."""
    # 29/12/2026 (medido): juntar o 1 milhão de pendências para o NOT EXISTS levava 76 s; agora busca uma por processo que mudou
    return con.execute(
        "WITH res AS MATERIALIZED (SELECT DISTINCT payload->>'processo' AS p FROM jobs WHERE estado = 'reservado' "
        "AND tipo = ANY(%(t)s)), "
        "mudou AS MATERIALIZED (SELECT payload->>'processo' AS p, max(concluido_em) AS q FROM jobs WHERE estado = 'feito' AND tipo IN "
        "('texto', 'ocr', 'confirmar_ocr', 'capturar') AND concluido_em > now() - interval '8 hours' GROUP BY 1) "
        "UPDATE jobs j SET disponivel_em = now() FROM mudou m WHERE m.p = j.payload->>'processo' AND j.tipo = 'fatos' "
        "AND j.estado = 'fila' AND j.disponivel_em > now() AND j.disponivel_em < now() + interval '7 hours' "
        "AND j.iniciado_em < m.q AND NOT EXISTS (SELECT 1 FROM res WHERE res.p = m.p) "
        # subconsulta com LIMIT 1 = busca por índice (com EXISTS o banco volta a ler a fila inteira)
        "AND (SELECT true FROM jobs f WHERE f.estado = 'fila' AND f.payload->>'processo' = m.p AND f.tipo = ANY(%(t)s) "
        "LIMIT 1) IS NULL", {"t": list(_LEITURA)}).rowcount


_LEITURA = ("arvore", "capturar", "texto", "ocr", "confirmar_ocr")
PRIORIDADE_COMPLETO = 37        # logo atrás da perícia (36), à frente de qualquer `fatos` que ainda espera texto


def adiantar_fatos_completos(con, esquema_captura: str = "public") -> int:
    """`fatos` do processo com TODO o texto lido e conferido passa na frente dos que vão ser barrados na porta.
    23/12/2026 MEDIDO: 820 completos no meio de 7.278; as vagas iam para quem voltava «esperando texto»."""
    if con.execute("SELECT to_regclass(%s)", (f"{esquema_captura}.ocr_conferencia",)).fetchone()[0] is None:
        return 0
    return con.execute(
        # parte dos `fatos` da fila (7 mil), nunca da tabela inteira (1,7 mi): agrupar tudo levou 113 s
        "WITH preso AS MATERIALIZED (SELECT payload->>'processo' AS p FROM jobs WHERE estado IN ('reservado', 'quarentena', "
        "'falhou_efeito') AND tipo = ANY(%(t)s)), "
        "alvo AS MATERIALIZED (SELECT j.id, j.payload->>'processo' AS p FROM jobs j WHERE j.tipo = 'fatos' AND j.estado = 'fila' "
        "AND j.prioridade > %(pr)s AND NOT EXISTS (SELECT 1 FROM jobs f WHERE f.estado = 'fila' AND f.payload->>'processo' = "
        "j.payload->>'processo' AND f.tipo = ANY(%(t)s))) "
        "UPDATE jobs j SET prioridade = %(pr)s FROM alvo a WHERE j.id = a.id AND NOT EXISTS (SELECT 1 FROM preso WHERE preso.p = a.p) "
        # subconsulta com LIMIT 1 = busca por índice; com EXISTS o banco lia as duas tabelas inteiras (36 s)
        f"AND (SELECT true FROM {esquema_captura}.transformacao x WHERE x.processo = a.p LIMIT 1) "
        f"AND (SELECT true FROM {esquema_captura}.ocr_conferencia c WHERE c.processo = a.p AND c.estado = 'a_conferir' LIMIT 1) IS NULL",
        {"pr": PRIORIDADE_COMPLETO, "t": list(_LEITURA)}).rowcount


PRIORIDADE_PERICIA_LIVRE = 33


def adiantar_pericia_livre(con) -> int:
    """Perícia sem nada a esperar passa na frente de leitura nova. 24/12/2026 MEDIDO: 52 livres empatavam em 36 com 721 `fatos`, e
    no empate vale o `disponivel_em`, que o reordenador por dinheiro põe mais cedo nos `fatos`: 1 perícia por vez, 16 vagas na
    leitura. Todas ficam no mesmo degrau, então entre elas segue valendo só a ordem por dinheiro."""
    return con.execute(
        "WITH presos AS MATERIALIZED (SELECT payload->>'processo' AS p FROM jobs WHERE tipo IN ('fatos', 'detectar') AND estado IN "
        "('fila', 'reservado')) UPDATE jobs j SET prioridade = %(pr)s WHERE j.tipo = 'periciar' AND j.estado = 'fila' AND "
        "j.prioridade > %(pr)s AND NOT EXISTS (SELECT 1 FROM presos WHERE presos.p = j.payload->>'processo')",
        {"pr": PRIORIDADE_PERICIA_LIVRE}).rowcount


def adiantar_leitura_com_pericia_a_espera(con) -> int:
    """A leitura do processo cuja perícia já está na fila vem logo depois das perícias livres; a que espera texto fica onde está."""
    return con.execute(
        "UPDATE jobs j SET prioridade = %(pr)s WHERE j.tipo IN ('fatos', 'detectar') AND j.estado = 'fila' AND j.prioridade > %(pr)s "
        "AND coalesce(j.erro_resumo, '') NOT LIKE 'esperando texto%%' AND j.payload->>'processo' IN "
        "(SELECT payload->>'processo' FROM jobs WHERE tipo = 'periciar' AND estado = 'fila')",
        {"pr": PRIORIDADE_PERICIA_LIVRE + 1}).rowcount


PRIORIDADE_TAC_PROVADO = {"periciar": 44, "fatos": 56}       # atrás de todos os outros do mesmo tipo (contrato: 40 e 45)


def adiar_tac_provado(con, esquema_tac: str = "public", esquema_sinal: str = "sombra") -> int:
    """O TAC pago já é grave por regra (24/12) e chega pronto como sinal (`sinais_regras.do_tac`): a IA lê por último o que só tem isso.
    Continua na fila, e fica onde está o que tem outro sinal de regra ou foi posto à frente. 31/12/2026: 169 processos de TAC levaram
    5.838 fatias, e 158 deram o grave que o código já sabia."""
    from compliance_agent.sinais_regras import SO_TAC
    if None in con.execute("SELECT to_regclass(%s), to_regclass(%s)", (f"{esquema_tac}.tac_alvo", f"{esquema_sinal}.sinal_regra")).fetchone():
        return 0
    base = prioridades_base()
    volta = sum(con.execute(          # 01/01/2027: a regra que passou a acender depois tira o processo do fim da fila
        f"UPDATE jobs j SET prioridade = %(b)s WHERE j.tipo = %(t)s AND j.estado = 'fila' AND j.prioridade = %(pr)s AND EXISTS (SELECT 1 FROM {esquema_sinal}.sinal_regra s "
        "WHERE s.processo_dig = regexp_replace(j.payload->>'processo', '\\D', '', 'g') AND s.forca >= 2 AND s.regra <> ALL(%(so_tac)s))",
        {"pr": pr, "t": t, "b": base[t], "so_tac": list(SO_TAC)}).rowcount for t, pr in PRIORIDADE_TAC_PROVADO.items())
    return volta + sum(con.execute(
        "UPDATE jobs j SET prioridade = %(pr)s WHERE j.tipo = %(t)s AND j.estado = 'fila' AND j.prioridade BETWEEN %(de)s AND %(pr)s - 1 "
        f"AND j.payload->>'processo' IN (SELECT processo FROM {esquema_tac}.tac_alvo WHERE pago > 0) AND NOT EXISTS (SELECT 1 FROM {esquema_sinal}.sinal_regra s "
        "WHERE s.processo_dig = regexp_replace(j.payload->>'processo', '\\D', '', 'g') AND s.forca >= 2 AND s.regra <> ALL(%(so_tac)s))",
        {"pr": pr, "t": t, "de": PRIORIDADE_PERICIA_LIVRE, "so_tac": list(SO_TAC)}).rowcount for t, pr in PRIORIDADE_TAC_PROVADO.items())


PRIORIDADE_COM_SINAL, PRIORIDADE_SEM_OB = 29, 42
# Sem OB no SIAFE, nem no processo nem em outro ligado a ele = não pago (dono, 31/12/2026). Só vale onde a nossa cópia traz o processo da OB: até 2023 o campo veio vazio
# (limites_de_fonte), e 144 de 403 processos antigos «sem OB» citam nos autos OB paga que está no SIAFE.
ANO_COM_PROCESSO_NA_OB = 2024


def pericia_por_rendimento(con, pagos: set[str], esquema_sinal: str = "sombra") -> int:
    """Perícia com sinal de regra na frente, não paga (sem OB no SIAFE) atrás das outras. 31/12/2026, 1.922 periciados: com sinal, 25% deram
    grave; sem sinal nem TAC, 6 a 11%; sem OB, 2,5% de 2024 em diante (4 de 160). Só mexe na faixa comum (30 a 41)."""
    from compliance_agent.sinais_regras import SO_TAC
    if con.execute("SELECT to_regclass(%s)", (f"{esquema_sinal}.sinal_regra",)).fetchone()[0] is None:
        return 0
    sinal = (f"EXISTS (SELECT 1 FROM {esquema_sinal}.sinal_regra s WHERE s.processo_dig = regexp_replace(j.payload->>'processo', '\\D', '', 'g') "
             "AND s.forca >= 2 AND s.regra <> ALL(%(so_tac)s))")
    base = "UPDATE jobs j SET prioridade = %(pr)s WHERE j.tipo = 'periciar' AND j.estado = 'fila' AND j.prioridade BETWEEN 30 AND 41 AND "
    n = con.execute(base + sinal, {"pr": PRIORIDADE_COM_SINAL, "so_tac": list(SO_TAC)}).rowcount
    if pagos:                                        # base de OB ilegível ou vazia não pode mandar a fila inteira para trás
        sem = [i for i, p in con.execute("SELECT id, payload->>'processo' FROM jobs WHERE tipo = 'periciar' AND estado = 'fila' AND "
                                         "prioridade BETWEEN 30 AND 41").fetchall()
               if p and p not in pagos and p[-4:].isdigit() and int(p[-4:]) >= ANO_COM_PROCESSO_NA_OB]
        n += con.execute(base + "j.id = ANY(%(ids)s)", {"pr": PRIORIDADE_SEM_OB, "ids": sem}).rowcount
        volta = [i for i, p in con.execute("SELECT id, payload->>'processo' FROM jobs WHERE tipo = 'periciar' AND estado = 'fila' AND "
                                           "prioridade = %s", (PRIORIDADE_SEM_OB,)).fetchall() if p in pagos]      # apareceu a OB
        n += con.execute("UPDATE jobs SET prioridade = %s WHERE id = ANY(%s) AND estado = 'fila'", (prioridades_base()["periciar"], volta)).rowcount
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.priorizar_urgentes")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--desfazer", action="store_true")
    ap.add_argument("--db", default=str(DB))
    a = ap.parse_args(argv)
    from compliance_agent.fluxo.fila import conectar
    fonte = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        por_lente = urgentes(fonte)
        pago = pago_por_processo(fonte)
        couto = do_periodo_couto(fonte)
        em_outro = pagos_em_outro_processo(fonte)
    finally:
        fonte.close()
    valor, pagos = {k for k, v in pago.items() if v >= VALOR_ALTO}, {k for k, v in pago.items() if v > 0}
    procs = set().union(*por_lente.values()) if por_lente else set()
    base = prioridades_base()
    con = conectar()
    try:
        if a.aplicar or a.desfazer:
            nova = de_pericia_nova(con)
            r = aplicar(con, procs, base, desfazer=a.desfazer, valor=valor, couto=couto, nova=nova)     # em lotes: ver LOTE_GRAVA
            if a.aplicar and (n := adiantar_quase_prontos(con)):
                r["quase prontos"] = n
            if a.aplicar and (n := adiantar_provas(con, pagos, certames_sem_julgamento(con))):
                r["provas"] = n
            if a.aplicar and (n := acordar_leitura_completa(con)):
                r["leitura completa"] = n
            if a.aplicar and (n := adiantar_fatos_completos(con)):
                r["fatos completos"] = n
            if a.aplicar and (n := adiantar_pericia_livre(con)):
                r["perícias livres"] = n
            if a.aplicar and (n := adiantar_leitura_com_pericia_a_espera(con)):
                r["leitura com perícia à espera"] = n
            if a.aplicar and (n := pericia_por_rendimento(con, pagos | em_outro)):
                r["perícia por rendimento"] = n
            if a.aplicar and (n := adiar_tac_provado(con)):          # por último: desfaz o adiantamento dos dois passos acima
                r["TAC já provado, no fim"] = n
        else:
            r = {t: con.execute("SELECT count(*) FROM jobs WHERE tipo = %s AND estado = 'fila' AND prioridade = %s "
                                f"AND {_DO_URGENTE}", (t, p, sorted(procs), sorted(procs))).fetchone()[0]
                 for t, p in base.items()}
            r = {t: n for t, n in r.items() if n}
    finally:
        con.close()
    modo = "desfeito" if a.desfazer else ("aplicado" if a.aplicar else "ENSAIO")
    print(f"priorizar_urgentes: {modo} — {len(procs)} processo(s) urgente(s) {sorted(por_lente)}; "
          f"{len(valor)} com OB paga ≥ R$ {VALOR_ALTO:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + "; "
          f"{len(couto)} do período Couto; "
          f"jobs ajustados por tipo {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
