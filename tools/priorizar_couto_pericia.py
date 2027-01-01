# -*- coding: utf-8 -*-
"""Perícia pelos MAIORES GASTOS DO PERÍODO COUTO primeiro (dono, 19/12/2026: «vamos priorizar os maiores gastos do
periodo couto primeiro nas pericias»).

Medido 19/12: dentro de um estágio a fila anda por (prioridade, disponivel_em, id) e a prioridade é a do CONTRATO do
estágio (plana: periciar 36, fatos 41; `planejador.reaplicar_contrato` a reescreve a cada recarga). Resultado: a fila
seguia a ordem de chegada — 22 de 104 perícias e 492 de 5.230 leituras do E8 eram do período Couto, e as primeiras nem
tinham OB paga.

24/12/2026, dono: «pode ordenar pelo dinheiro e deixar os pequenos sem sinal pra depois». Dentro de cada grupo a ordem é
R$ pago ÷ fatias estimadas (texto do processo ÷ 40 mil letras): 25% da cota da fila cobre 94% do dinheiro, contra 89%.
Pago abaixo de R$ 100 mil sem indício de detector (E10) nem TAC vai para o fim, inclusive o do período Couto; nenhum sai
da fila. Sem OB paga não é «pequeno»: é valor desconhecido. O pago soma todas as UGs do processo, então troca de UG não muda a ordem.

O que faz: nos jobs ELEGÍVEIS (estado 'fila', disponivel_em ≤ agora) de `fatos` e `periciar`, reescreve SÓ o
`disponivel_em`, em segundos antes do menor já existente: Couto por OB paga (SIAFE) decrescente, depois o resto por
OB paga decrescente, depois os sem OB paga. Não toca prioridade/contrato, nem job adiado (backoff, lote em curso).
Valor = OB paga (`fatos.ob_paga_por_processo`, régua da casa) — nunca empenho.

A MONTANTE (medido 19/12 11h40): as 34 perícias da frente esperavam os fatos, e os fatos esperavam texto/OCR (527
textos e 140 OCR desses processos, prontos mas atrás de 153 mil textos). Por isso também `texto`, `ocr` e
`confirmar_ocr` — mas SÓ os jobs de processos que já têm `periciar` na fila; esses vão à frente de todos os
elegíveis do tipo, na mesma ordem. O resto da fila não é tocado.

DESTRAVAR: fatos «esperando texto» volta por relógio (6 h fixas, supervisor), não quando o texto chega. Nos processos
com `periciar` na fila que não têm mais texto/OCR/captura pendente, o fatos adiado volta já (o E8 reconfere a porta;
fora dela não chama modelo).

    JFN_FATOS_FONTE=data/compliance.db .venv/bin/python tools/priorizar_couto_pericia.py [--aplicar]
"""
from __future__ import annotations

import argparse
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path

from compliance_agent.aplicacao.estagios import fatos as E8
from compliance_agent.fluxo.fila import conectar
from compliance_agent.ob_processo import chave_processo
from compliance_agent.reporting.intel_base import moeda

TIPOS = ("periciar", "fatos")
MONTANTE = ("texto", "ocr", "confirmar_ocr")     # só os de processos com perícia na fila


def _so_digitos(proc: str | None) -> str:
    return re.sub(r"\D", "", proc or "")


def _chave(proc: str | None, inv: dict[str, str]) -> str:
    return inv.get(proc or "") or chave_processo(proc or "") or _so_digitos(proc)


PEQUENO = 100_000.0
FATIA = 40_000          # letras por fatia da perícia
LETRAS_DOC = 7_605      # média por documento lido (24/12): documento ainda sem leitura não conta como zero
LETRAS_PROC = 86_321    # mediana por processo: processo sem documento registrado

_SQL_TAMANHO = """SELECT d.processo, sum(coalesce(l.c, %s)) FROM (SELECT DISTINCT processo, doc_id FROM public.documentos
    WHERE processo = ANY(%s)) d LEFT JOIN (SELECT processo, doc_id, max(chars) c FROM public.docs_lidos
    WHERE processo = ANY(%s) GROUP BY 1, 2) l USING (processo, doc_id) GROUP BY 1"""
_SQL_INDICIO = """WITH a AS (SELECT e.processo p, e.resultado r FROM sombra.execucao_regra e JOIN sombra.achado a
    ON a.execucao_regra_id = e.id WHERE a.status <> 'arquivado' AND a.estado = 'INDICIO')
    SELECT regexp_replace(p, '\\D', '', 'g') FROM a WHERE p IS NOT NULL
    UNION SELECT regexp_replace(x->>'processo', '\\D', '', 'g') FROM a, jsonb_array_elements(
    CASE WHEN jsonb_typeof(r->'vinculo_processo'->'processos') = 'array' THEN r->'vinculo_processo'->'processos' ELSE '[]' END) x"""


def chave_ordem(ob: float, couto: bool, fatias: float, sinal: bool) -> tuple:
    """(grupo, -R$ pago por fatia). Grupos: 0 Couto, 1 com OB paga, 2 sem OB paga conhecida, 3 pequeno sem sinal."""
    if 0 < ob < PEQUENO and not sinal:
        return (3, -ob / fatias)
    return (0 if couto else 1 if ob > 0 else 2, -ob / fatias)


# 28/12/2026: os maiores valores da fila eram folha, dívida do Estado e repasse a prefeitura, sem contrato a fiscalizar; os 2,6 mil
# processos com R$ 1 mi ou mais pago a empresa ou entidade somam 86% do que a fila pagou a elas. Consórcio tem código interno, não CNPJ.
SEM_CONTRATO = re.compile(
    r"\b(FOLHA|ENCARGOS|PRECATORIOS?|FUNDO|FUNDOS|PREFEITURA|MUNICIPIOS?|MUNICIPAL|SECRETARIA|MINISTERIO|TESOURO|TRIBUNAL|DRA|SUCADP|"
    r"SUPCODP|PASEP|INSS|DEFENSORIA|ASSEMBLEIA|BOLSISTAS?|AUXILIO|PECUNIA|INSTITUTO ESTADUAL|FUNDACAO SAUDE|RECEITA FEDERAL|"
    r"UNIAO FEDERAL|INSTITUTO NACIONAL DO SEGURO SOCIAL|DEPARTAMENTO|BANCO DO BRASIL|CAIXA ECONOMICA)\b"
    r"|S\.C\.P|\bCONTRATO 12\.|^PROGRAMA |^UNIAO$")
FAIXAS_FATOS = ((50e6, 12), (20e6, 13), (10e6, 14), (5e6, 15), (2e6, 16), (1e6, 17))   # R$ pago a quem se contrata → prioridade


def tem_contrato_a_fiscalizar(nome: str | None) -> bool:
    """O credor é alguém que o Estado contrata (empresa, entidade, consórcio)? Folha, dívida, órgão e prefeitura, não."""
    n = "".join(x for x in unicodedata.normalize("NFD", (nome or "").upper()) if unicodedata.category(x) != "Mn").strip()
    return bool(n) and not SEM_CONTRATO.search(n)


def faixa_fatos(pago: float) -> int | None:
    return next((p for piso, p in FAIXAS_FATOS if pago >= piso), None)


def pago_a_contratados(fonte) -> Counter:
    """Processo → R$ de OB paga nele mesmo a quem o Estado contrata (pessoa física fica fora)."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    out: Counter = Counter()
    for proc, credor, nome, v in fonte.execute(f"SELECT processo, credor, max(nome_credor), sum(valor) FROM ob_orcamentaria_siafe "
                                               f"WHERE {ob_paga_sql(fonte)} GROUP BY processo, credor"):
        if len(_so_digitos(credor)) != 11 and tem_contrato_a_fiscalizar(nome):
            out[chave_processo(proc or "") or _so_digitos(proc)] += float(v or 0)
    return out


def adiantar_fatos(con, contratados, chave) -> int:
    """A leitura de fatos do processo com R$ 1 mi ou mais pago a contratado passa à frente; nunca atrasa nem toca no urgente do dono."""
    alvo: dict[int, list[int]] = {}
    for i, proc, prio in con.execute("SELECT id, payload->>'processo', prioridade FROM jobs WHERE tipo = 'fatos' AND estado = 'fila'"):
        p = faixa_fatos(contratados.get(chave(proc), 0.0))
        if p is not None and prio > p:
            alvo.setdefault(p, []).append(i)
    n = 0
    for p, ids in alvo.items():
        with con.transaction():
            n += con.execute("UPDATE jobs SET prioridade = %s WHERE id IN (SELECT id FROM jobs WHERE id = ANY(%s) AND estado = 'fila' "
                             "AND prioridade > %s ORDER BY id FOR UPDATE SKIP LOCKED)", (p, ids, p)).rowcount
    return n


FALTA_POUCO = ((20, 28), (100, 31), (500, 32), (3000, 34))      # textos e páginas que faltam ao processo → prioridade do que falta
# 1º/01/2027 (medido): juntar os processos da frente com a fila lia o 1,6 milhão de tarefas à espera, 84 s por faixa e 10% do tempo do
# banco. O LATERAL com limite obriga a ir processo a processo pelo índice.
_SQL_MONTANTE = """WITH f AS MATERIALIZED (SELECT DISTINCT payload->>'processo' AS p FROM jobs WHERE tipo = 'fatos' AND estado = 'fila'
        AND prioridade <= %s)
    SELECT f.p, x.n FROM f CROSS JOIN LATERAL (SELECT sum(GREATEST(1, COALESCE((j.payload->>'paginas_ocr')::int, 1))) AS n FROM (
        SELECT payload FROM jobs WHERE estado = 'fila' AND payload->>'processo' = f.p AND tipo = ANY(%s) LIMIT %s) j) x WHERE x.n > 0"""
_SQL_SOBE = """UPDATE jobs SET prioridade = %(pr)s WHERE id IN (SELECT id FROM jobs WHERE estado = 'fila' AND tipo = ANY(%(tipos)s)
    AND payload->>'processo' = ANY(%(procs)s) AND prioridade > %(pr)s ORDER BY id FOR UPDATE SKIP LOCKED)"""


_SQL_DA_PERICIA = """WITH d AS MATERIALIZED (SELECT DISTINCT payload->>'processo' AS p FROM jobs WHERE tipo = 'periciar' AND estado = 'fila')
    SELECT x.id, d.p, x.disponivel_em FROM d CROSS JOIN LATERAL (SELECT id, disponivel_em FROM jobs WHERE estado = 'fila'
        AND payload->>'processo' = d.p AND tipo = %s AND disponivel_em <= now() LIMIT 1000000) x"""


def adiantar_o_que_falta(con) -> int:
    """28/12/2026: 154 leituras da frente voltaram da porta porque o texto delas estava no fim de 800 mil. O que falta ao processo
    adiantado sobe junto, primeiro o de quem falta pouco; acima de 3.000 (texto conta 1; OCR, as páginas) espera a vez."""
    faixas: dict[int, list[str]] = {}
    for proc, falta in con.execute(_SQL_MONTANTE, (FAIXAS_FATOS[-1][1], list(MONTANTE), FALTA_POUCO[-1][0] + 1)).fetchall():
        if pr := next((pr for ate, pr in FALTA_POUCO if falta <= ate), None):
            faixas.setdefault(pr, []).append(proc)
    n = 0
    for pr, procs in sorted(faixas.items()):
        for i in range(0, len(procs), 20):
            n += con.execute(_SQL_SOBE, {"pr": pr, "tipos": list(MONTANTE), "procs": procs[i:i + 20]}).rowcount
    return n


def reordenar(con, ids: list[int], base) -> int:
    """Grava a ordem de `ids`. Só mexe no que consegue travar AGORA, em ordem de id: quem está preso por outro processo fica
    para a próxima rodada. 26/12/2026: esperar pela trava dava impasse com a reserva e o `priorizar_urgentes` (15 rodadas perdidas)."""
    with con.transaction():
        livres = {r[0] for r in con.execute("SELECT id FROM jobs WHERE id = ANY(%s) AND estado = 'fila' ORDER BY id "
                                            "FOR UPDATE SKIP LOCKED", (ids,))}
        for i, j in enumerate(ids):
            if j in livres:
                con.execute("UPDATE jobs SET disponivel_em = %s - make_interval(secs => %s) WHERE id = %s", (base, len(ids) - i, j))
    return len(livres)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aplicar", action="store_true", help="sem isto só mostra a ordem")
    a = ap.parse_args(argv)
    local = Path(__file__).resolve().parents[1] / "data" / "compliance.db"   # VM-1: a fonte mora no data/ do repo
    if not os.environ.get(E8.ENV_FONTE) and local.exists():
        os.environ[E8.ENV_FONTE] = str(local)
    f = E8.abrir_fonte(None)
    try:
        valores = E8.ob_paga_por_processo(f)
        contratados = pago_a_contratados(f)
        tac = {_so_digitos(p) for (p,) in f.execute("SELECT DISTINCT processo FROM doerj_tac WHERE processo <> ''")}
    finally:
        f.close()
    inv = {p: k for k, p in E8.pastas_por_chave().items()}
    con = conectar()
    try:
        sinal = tac | {r[0] for r in con.execute(_SQL_INDICIO)}
        if a.aplicar:
            print(f"fatos: {adiantar_fatos(con, contratados, lambda p: _chave(p, inv))} com R$ 1 mi ou mais pago a contratado passam à frente")
            print(f"texto e OCR: {adiantar_o_que_falta(con)} peças que faltam a esses processos passam à frente")
        for tipo in TIPOS + MONTANTE:
            so_da_pericia = tipo in MONTANTE
            rs = con.execute(_SQL_DA_PERICIA if so_da_pericia else "SELECT id, payload->>'processo', disponivel_em FROM jobs WHERE "
                             "tipo = %s AND estado = 'fila' AND disponivel_em <= now()", (tipo,)).fetchall()
            if not rs:
                print(f"{tipo}: nada elegível"); continue
            procs = sorted({r[1] for r in rs if r[1]})
            letras = dict(con.execute(_SQL_TAMANHO, (LETRAS_DOC, procs, procs)).fetchall())

            def ordem(r):
                ob, couto = valores.get(_chave(r[1], inv), (0.0, False))
                fatias = max(1.0, float(letras.get(r[1]) or LETRAS_PROC) / FATIA)
                return chave_ordem(ob, couto, fatias, _so_digitos(r[1]) in sinal)
            rs.sort(key=ordem)
            base = min(r[2] for r in rs)
            if so_da_pericia:   # à frente de TODO elegível do tipo, não só dos selecionados
                base = min(base, con.execute("SELECT min(disponivel_em) FROM jobs WHERE tipo = %s AND estado = 'fila' "
                                             "AND disponivel_em <= now()", (tipo,)).fetchone()[0])
            n_c = sum(1 for r in rs if ordem(r)[0] == 0)
            print(f"{tipo}: {len(rs)} elegíveis, {n_c} do período Couto vão à frente, "
                  f"{sum(1 for r in rs if ordem(r)[0] == 3)} pequenos sem sinal por último")
            for r in rs[:5]:
                ob, couto = valores.get(_chave(r[1], inv), (0.0, False))
                print(f"   {r[1]}  OB paga {moeda(ob)}  couto={couto}")
            if a.aplicar:
                n = reordenar(con, [r[0] for r in rs], base)
                print(f"   {tipo}: reordenado ({n} de {len(rs)}; o resto estava em uso)")
        destravar = ("UPDATE jobs f SET disponivel_em = now() WHERE f.tipo = 'fatos' AND f.estado = 'fila' "
                     "AND f.disponivel_em > now() AND f.erro_resumo LIKE 'esperando texto:%%' "
                     "AND EXISTS (SELECT 1 FROM jobs p WHERE p.tipo = 'periciar' AND p.estado = 'fila' "
                     "AND p.payload->>'processo' = f.payload->>'processo') "
                     # dois NOT EXISTS: com `IN ('fila', 'reservado')` o índice da fila não serve (304 s, 1º/01/2027)
                     "AND NOT EXISTS (SELECT 1 FROM jobs m WHERE m.tipo = ANY(%(m)s) AND m.estado = 'fila' "
                     "AND m.payload->>'processo' = f.payload->>'processo') "
                     "AND NOT EXISTS (SELECT 1 FROM jobs m WHERE m.tipo = ANY(%(m)s) AND m.estado = 'reservado' "
                     "AND m.payload->>'processo' = f.payload->>'processo')")
        if a.aplicar:
            with con.transaction():
                n = con.execute(destravar, {"m": list(MONTANTE) + ["capturar"]}).rowcount
            print(f"fatos esperando texto já servido: {n} voltam agora")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
