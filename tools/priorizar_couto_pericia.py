# -*- coding: utf-8 -*-
"""Perícia pelos MAIORES GASTOS DO PERÍODO COUTO primeiro (dono, 19/12/2026: «vamos priorizar os maiores gastos do
periodo couto primeiro nas pericias»).

Medido 19/12: dentro de um estágio a fila anda por (prioridade, disponivel_em, id) e a prioridade é a do CONTRATO do
estágio (plana: periciar 36, fatos 41; `planejador.reaplicar_contrato` a reescreve a cada recarga). Resultado: a fila
seguia a ordem de chegada — 22 de 104 perícias e 492 de 5.230 leituras do E8 eram do período Couto, e as primeiras nem
tinham OB paga.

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
from pathlib import Path

from compliance_agent.aplicacao.estagios import fatos as E8
from compliance_agent.fluxo.fila import conectar
from compliance_agent.reporting.intel_base import moeda

TIPOS = ("periciar", "fatos")
MONTANTE = ("texto", "ocr", "confirmar_ocr")     # só os de processos com perícia na fila


def _chave(proc: str | None, inv: dict[str, str]) -> str:
    return inv.get(proc or "") or re.sub(r"\D", "", proc or "")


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
    finally:
        f.close()
    inv = {p: k for k, p in E8.pastas_por_chave().items()}
    con = conectar()
    try:
        for tipo in TIPOS + MONTANTE:
            so_da_pericia = tipo in MONTANTE
            rs = con.execute("SELECT id, payload->>'processo', disponivel_em FROM jobs j WHERE tipo = %s AND estado = 'fila' "
                             "AND disponivel_em <= now()" + (
                                 " AND EXISTS (SELECT 1 FROM jobs d WHERE d.tipo = 'periciar' AND d.estado = 'fila' "
                                 "AND d.payload->>'processo' = j.payload->>'processo')" if so_da_pericia else ""),
                             (tipo,)).fetchall()
            if not rs:
                print(f"{tipo}: nada elegível"); continue
            def ordem(r):
                ob, couto = valores.get(_chave(r[1], inv), (0.0, False))
                return (0 if couto else 1 if ob > 0 else 2, -ob)
            rs.sort(key=ordem)
            base = min(r[2] for r in rs)
            if so_da_pericia:   # à frente de TODO elegível do tipo, não só dos selecionados
                base = min(base, con.execute("SELECT min(disponivel_em) FROM jobs WHERE tipo = %s AND estado = 'fila' "
                                             "AND disponivel_em <= now()", (tipo,)).fetchone()[0])
            n_c = sum(1 for r in rs if ordem(r)[0] == 0)
            print(f"{tipo}: {len(rs)} elegíveis, {n_c} do período Couto vão à frente")
            for r in rs[:5]:
                ob, couto = valores.get(_chave(r[1], inv), (0.0, False))
                print(f"   {r[1]}  OB paga {moeda(ob)}  couto={couto}")
            if a.aplicar:
                with con.transaction():
                    for i, r in enumerate(rs):
                        con.execute("UPDATE jobs SET disponivel_em = %s - make_interval(secs => %s) "
                                    "WHERE id = %s AND estado = 'fila'", (base, len(rs) - i, r[0]))
                print(f"   {tipo}: reordenado")
        destravar = ("UPDATE jobs f SET disponivel_em = now() WHERE f.tipo = 'fatos' AND f.estado = 'fila' "
                     "AND f.disponivel_em > now() AND f.erro_resumo LIKE 'esperando texto:%%' "
                     "AND EXISTS (SELECT 1 FROM jobs p WHERE p.tipo = 'periciar' AND p.estado = 'fila' "
                     "AND p.payload->>'processo' = f.payload->>'processo') "
                     "AND NOT EXISTS (SELECT 1 FROM jobs m WHERE m.tipo = ANY(%s) AND m.estado IN ('fila', 'reservado') "
                     "AND m.payload->>'processo' = f.payload->>'processo')")
        if a.aplicar:
            with con.transaction():
                n = con.execute(destravar, (list(MONTANTE) + ["capturar"],)).rowcount
            print(f"fatos esperando texto já servido: {n} voltam agora")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
