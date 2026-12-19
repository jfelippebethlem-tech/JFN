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
        for tipo in TIPOS:
            rs = con.execute("SELECT id, payload->>'processo', disponivel_em FROM jobs WHERE tipo = %s AND estado = 'fila' "
                             "AND disponivel_em <= now()", (tipo,)).fetchall()
            if not rs:
                print(f"{tipo}: nada elegível"); continue
            def ordem(r):
                ob, couto = valores.get(_chave(r[1], inv), (0.0, False))
                return (0 if couto else 1 if ob > 0 else 2, -ob)
            rs.sort(key=ordem)
            base = min(r[2] for r in rs)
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
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
