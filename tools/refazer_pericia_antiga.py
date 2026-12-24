# -*- coding: utf-8 -*-
"""Laudo julgado com regra antiga volta à perícia (dono, 24/12/2026: «se uma coisa muda aqui, impacta lá»).

A regra de julgar muda (`PROMPT_VERSION`/`VERSAO` do E11) e nada reabria o que a anterior julgou: 137 laudos com documento
lido seguiam valendo na pv2-1. Refazer gasta cota, por isso: só completa até `--teto` perícias prontas na fila (perícia nova vem
antes: dono, 18/12), período Couto e maior OB paga primeiro, prioridade do contrato do estágio. Quem rodou há menos de
REPETE_DIAS e não trocou de laudo não volta: seria laço.

    JFN_FATOS_FONTE=data/compliance.db .venv/bin/python -m tools.refazer_pericia_antiga [--teto 5] [--aplicar]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from compliance_agent.aplicacao.estagios import fatos as E8
from compliance_agent.aplicacao.estagios import periciar as E11
from compliance_agent.fluxo import fila
from compliance_agent.fluxo import grafo as G
from compliance_agent.ob_processo import chave_processo

TETO = 5
REPETE_DIAS = 7


def refazer(pg, cf, valores: dict, teto: int = TETO, aplicar: bool = True) -> list[str]:
    """Processos devolvidos à perícia nesta rodada, na ordem em que entram."""
    prontas = cf.execute("SELECT count(*) FROM jobs WHERE tipo = 'periciar' AND estado = 'fila' AND disponivel_em <= now()").fetchone()[0]
    if prontas >= teto:
        return []
    antigos = [r[0] for r in pg.execute(
        "SELECT processo FROM laudos_v2 WHERE vigente AND (cobertura->>'docs_julgados')::int > 0 "
        "AND (prompt_version, estagio_versao) IS DISTINCT FROM (%s, %s)", (E11.PROMPT_VERSION, E11.VERSAO))]
    livres = {r[0]: r[1] for r in cf.execute(
        "SELECT chave, payload FROM jobs WHERE chave = ANY(%s) AND estado IN ('feito', 'falhou_efeito') "
        "AND concluido_em < now() - make_interval(days => %s)", ([f"periciar:{p}" for p in antigos], REPETE_DIAS))}

    def ordem(p):
        ob, couto = valores.get(chave_processo(p), (0.0, False))
        return (not couto, -ob, p)
    vez = sorted((p for p in antigos if f"periciar:{p}" in livres), key=ordem)[:teto - prontas]
    g = G.carregar_grafo_cache()
    ek = next(k for k, e in g.estagios.items() if e.tipo == "periciar")
    c = g.contrato_do_estagio(ek)
    for p in vez if aplicar else []:
        fila.enfileirar(cf, "periciar", f"periciar:{p}", {**g.payload_do_estagio(ek), **livres[f"periciar:{p}"], "processo": p, "refazer": E11.versao_julgamento()},
                        prioridade=c["prioridade"], recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
                        correlation_id=f"refazer:{p}", reabrir=True)
    return vez


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--teto", type=int, default=TETO)
    ap.add_argument("--aplicar", action="store_true", help="sem isto só mostra a vez")
    a = ap.parse_args(argv)
    local = Path(__file__).resolve().parents[1] / "data" / "compliance.db"
    if not os.environ.get(E8.ENV_FONTE) and local.exists():
        os.environ[E8.ENV_FONTE] = str(local)
    f = E8.abrir_fonte(None)
    try:
        valores = E8.ob_paga_por_processo(f)
    finally:
        f.close()
    pg, cf = E11.conectar(), fila.conectar()
    try:
        vez = refazer(pg, cf, valores, a.teto, a.aplicar)
    finally:
        pg.close()
        cf.close()
    print(f"refazer_pericia_antiga: {len(vez)} laudo(s) de regra antiga {'de volta à perícia' if a.aplicar else 'na vez (ensaio)'}: {', '.join(vez)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
