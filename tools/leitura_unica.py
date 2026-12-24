# -*- coding: utf-8 -*-
"""LEITURA ÚNICA: uma chamada por processo, sobre os FATOS já extraídos de todos os documentos, diz onde a perícia inteira deve ir primeiro.

Por que existe (24/12/2026, dono: «quantas semanas de cota gastariamos pra fazer todas as pericias? isso tem que diminuir»). Medido às
cegas contra 32 laudos prontos (16 com achado grave, 4 a 60 fatias), Sonnet 5.6: peso médio 0,09 por processo (a perícia inteira custa
de 1,5 a 3); separa grave de não grave com AUC 0,75; conferidos um a um, 43 dos 46 fatos graves já aparecem nas suspeitas. Os 3 que
escaparam pedem conta dentro do documento (memória de cálculo, índice de reajuste, demanda de energia). Haiku: AUC 0,64, reprovado.

Não é laudo e não descarta ninguém: a suspeita é HIPÓTESE a confirmar no documento, e a nota só muda a ORDEM da fila da perícia.

    python -m tools.leitura_unica --processo 030001/061034/2024 [--seco]
    python -m tools.leitura_unica --fila 60        # rotina: processos com fatos completos e ainda sem laudo, na ordem da fila
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

VERSAO = "unica-1"
TETO_LETRAS = 230_000        # ~58 mil tokens; acima disso cada documento fica com os primeiros N fatos
NOTA_ALTA = 6                # 9 de 16 graves e 3 de 16 não graves na medição: serve para ordenar, não para cortar
PRIORIDADE_NOTA_ALTA = 32    # um degrau à frente de `priorizar_urgentes.PRIORIDADE_PERICIA_LIVRE`
PARALELO = 4
DDL = ("CREATE TABLE IF NOT EXISTS leitura_unica (processo text PRIMARY KEY, versao text NOT NULL, lido_em timestamptz NOT NULL DEFAULT "
       "now(), nota smallint, n_fatos integer NOT NULL, leitura jsonb NOT NULL)")

SISTEMA = (
    "Você é perito em contratação e despesa pública do Estado do Rio de Janeiro. Recebe os FATOS já extraídos de TODOS os documentos de um "
    "processo administrativo, agrupados por documento. Não recebe os documentos. Sua tarefa é a TRIAGEM: dizer se vale gastar a leitura integral e onde.\n"
    "Procure o que só aparece cruzando documentos: despesa sem contrato ou sem empenho prévio, pagamento acima do medido ou atestado, atesto ausente, "
    "tardio ou por quem não podia, serviço antes da autorização, prorrogação ou emergência repetida, preço sem pesquisa válida, pesquisa entre empresas "
    "ligadas, cláusula restritiva, licitante mais barato afastado sem diligência, parecer jurídico contrário ou condicionado e não atendido, conflito de "
    "interesse, glosa ou sanção não aplicada, datas impossíveis.\n"
    "Grau de cada suspeita: 2 = indício grave (dano, favorecimento ou ilegalidade material, se confirmado no documento); 1 = falha formal ou a esclarecer. "
    "Não infle: rotina bem documentada é nota baixa. Ausência de fato na lista não prova ausência do documento: diga que é lacuna.\n"
    'Responda SÓ com JSON: {"nota": 0 a 10 (chance de haver indício grave), "resumo": "1 frase", "suspeitas": [{"grau": 1|2, "o_que": "1 frase", '
    '"docs": ["sei:..."]}], "documentos_a_ler": ["sei:..." — só os necessários para confirmar ou derrubar as suspeitas de grau 2 e as principais de grau 1]}')


def montar(fatos: list[tuple], titulos: dict[str, str], teto: int = TETO_LETRAS) -> str:
    """[(doc_id, tipo, valor, descricao)] → texto por documento, sem fato repetido; estourou o teto, corta por documento e diz quanto."""
    por: dict[str, list[str]] = {}
    vistos: set[tuple[str, str]] = set()
    for d, t, v, x in fatos:
        s = " ".join(f"{t}: {x or ''}{' = ' + v if v and v not in (x or '') else ''}".split())[:260]
        if (d, s) not in vistos:
            vistos.add((d, s))
            por.setdefault(d, []).append(s)
    txt = ""
    for n in (10**6, 120, 60, 35, 20, 12, 8):
        txt = "\n".join(f"## {d} {(titulos.get(d) or '')[:70]}\n" + "\n".join(f[:n]) + (f"\n(+{len(f) - n} fatos)" if len(f) > n else "")
                        for d, f in sorted(por.items()))
        if len(txt) <= teto:
            break
    sem = [f"{d} {(t or '')[:60]}" for d, t in titulos.items() if d not in por]
    return txt[:teto] + ("\n\nDOCUMENTOS SEM FATO EXTRAÍDO:\n" + "\n".join(sem[:150]) if sem else "")


def conferir(bruto: str, docs: set[str]) -> dict | None:
    """A resposta só com documentos que existem no processo; suspeita sem nenhum documento real cai. Sem JSON ou sem nota = None."""
    m = re.search(r"\{.*\}", bruto or "", re.S)
    try:
        r = json.loads(m[0]) if m else None
    except ValueError:
        return None
    if not isinstance(r, dict) or not isinstance(r.get("nota"), (int, float)):
        return None

    def reais(xs) -> list[str]:
        achados = (re.search(r"[a-z]+:\d+", str(x)) for x in xs or [])
        return list(dict.fromkeys(a[0] for a in achados if a and a[0] in docs))
    r["nota"] = int(min(max(r["nota"], 0), 10))
    r["suspeitas"] = [{**s, "docs": ds} for s in r.get("suspeitas") or [] if isinstance(s, dict) and (ds := reais(s.get("docs")))]
    r["documentos_a_ler"] = reais(r.get("documentos_a_ler"))
    return r


def alvos(con, con_fluxo, esquema_laudos: str, teto: int) -> list[str]:
    """Fatos completos (nenhuma leitura pendente), sem laudo lido e sem leitura única desta versão; na ordem da fila da perícia."""
    fila = [p for (p,) in con_fluxo.execute(
        "SELECT j.payload->>'processo' FROM jobs j WHERE j.tipo = 'periciar' AND j.estado = 'fila' AND NOT EXISTS (SELECT 1 FROM jobs f "
        "WHERE f.tipo = 'fatos' AND f.estado IN ('fila', 'reservado') AND f.payload->>'processo' = j.payload->>'processo') "
        "ORDER BY j.prioridade, j.disponivel_em, j.id").fetchall()]
    fora = {p for (p,) in con.execute(
        f'SELECT processo FROM leitura_unica WHERE versao = %s UNION SELECT processo FROM "{esquema_laudos}".laudos_v2 WHERE vigente AND '
        "coalesce((cobertura->>'docs_julgados')::int, 0) > 0", (VERSAO,)).fetchall()}
    return [p for p in dict.fromkeys(fila) if p not in fora][:teto]


def _pedido(con, processo: str) -> tuple[str, set[str], int]:
    titulos = dict(con.execute("SELECT DISTINCT ON (doc_id) doc_id, titulo FROM documentos WHERE processo = %s ORDER BY doc_id, visto_em DESC",
                               (processo,)).fetchall())
    fatos = con.execute("SELECT doc_id, tipo, valor, descricao FROM fatos WHERE processo = %s AND estado = 'VERIFICADO' ORDER BY id",
                        (processo,)).fetchall()
    return f"PROCESSO {processo}\n\n{montar(fatos, titulos)}", set(titulos) | {f[0] for f in fatos}, len(fatos)


def _chamar(pedido: str) -> str:
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.aplicacao.estagios import periciar as P
    return G.chamar(P.TAREFA, [{"role": "system", "content": SISTEMA}, {"role": "user", "content": pedido}], prompt_version=VERSAO,
                    modelo_pref=P.MODELO_SIMPLES, classe_dado="interno", max_tokens=6000, timeout=900, so_camadas=[2], espera=900.0).texto or ""


def gravar(con, processo: str, r: dict, n_fatos: int) -> None:
    con.execute("INSERT INTO leitura_unica (processo, versao, nota, n_fatos, leitura) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (processo) DO "
                "UPDATE SET versao = excluded.versao, lido_em = now(), nota = excluded.nota, n_fatos = excluded.n_fatos, leitura = excluded.leitura",
                (processo, VERSAO, r["nota"], n_fatos, json.dumps(r, ensure_ascii=False)))


def adiantar_nota_alta(con, con_fluxo) -> int:
    procs = [p for (p,) in con.execute("SELECT processo FROM leitura_unica WHERE nota >= %s", (NOTA_ALTA,)).fetchall()]
    return con_fluxo.execute("UPDATE jobs SET prioridade = %s WHERE tipo = 'periciar' AND estado = 'fila' AND prioridade > %s AND "
                             "payload->>'processo' = ANY(%s)", (PRIORIDADE_NOTA_ALTA, PRIORIDADE_NOTA_ALTA, procs)).rowcount


def rodar_fila(teto: int, seco: bool) -> int:
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.aplicacao.estagios import conferir as E12
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.fluxo import fila
    con, cf = E8._conectar_captura({}), fila.conectar()
    con.autocommit = True
    lidos = 0
    try:
        con.execute(DDL)
        procs = alvos(con, cf, E12.esquema_vigente(), teto)
        print(f"por ler agora: {len(procs)}")
        for i in range(0, 0 if seco else len(procs), PARALELO):
            if m := P.motivo_assinatura(cf):
                print(f"cota contida: {m}")
                break
            grupo = [(p, *_pedido(con, p)) for p in procs[i:i + PARALELO]]
            with ThreadPoolExecutor(PARALELO) as ex:
                futuros = [(p, docs, n, ex.submit(_chamar, pedido)) for p, pedido, docs, n in grupo if n]
            parar = False
            for p, docs, n, f in futuros:
                try:
                    r = conferir(f.result(), docs)
                except (G.SemProvedor, G.OrcamentoEsgotado) as e:
                    print(f"{p}: não lido agora — {str(e)[:160]}")
                    parar = True
                    continue
                if r is None:
                    print(f"{p}: resposta sem JSON")
                    continue
                gravar(con, p, r, n)
                lidos += 1
                print(f"{p}: nota {r['nota']}, {len(r['suspeitas'])} suspeita(s)")
            if parar:
                break
        print(f"leitura_unica: {lidos} lido(s); {0 if seco else adiantar_nota_alta(con, cf)} perícia(s) adiantada(s)")
    finally:
        cf.close()
        con.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--processo")
    g.add_argument("--fila", type=int, metavar="N")
    ap.add_argument("--seco", action="store_true", help="monta e mede, sem chamar modelo nem mexer na fila")
    a = ap.parse_args(argv)
    if a.fila is not None:
        return rodar_fila(a.fila, a.seco)
    from compliance_agent.aplicacao.estagios import fatos as E8
    con = E8._conectar_captura({})
    try:
        pedido, docs, n = _pedido(con, a.processo)
    finally:
        con.close()
    print(f"{a.processo}: {n} fatos, {len(docs)} documentos, {len(pedido)} letras")
    if n and not a.seco:
        print(json.dumps(conferir(_chamar(pedido), docs), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
