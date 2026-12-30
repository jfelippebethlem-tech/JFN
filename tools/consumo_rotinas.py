#!/usr/bin/env python3
"""Quem ocupa o disco e o tempo da máquina: lê `data/logs/fluxo/consumo_rotinas.jsonl` (gravado pelo estágio legado a cada rodada).

    python -m tools.consumo_rotinas [--dias 7] [--no vm1]

Duas perguntas: quais rotinas leem mais disco por dia, e quais chegam perto do teto de tempo antes de estourar."""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parent.parent / "data" / "logs" / "fluxo" / "consumo_rotinas.jsonl"
PERTO_DO_TETO = 0.7


def resumo(linhas: list[dict], dias: float) -> list[dict]:
    por: dict[str, list[dict]] = defaultdict(list)
    for x in linhas:
        por[x["rotina"]].append(x)
    fora = []
    for rid, xs in por.items():
        pior = max(xs, key=lambda x: x["s"] / max(1, x["teto_s"]))
        fora.append({"rotina": rid, "rodadas": len(xs), "gb_dia": round(sum(x["lidos_mb"] for x in xs) / 1e3 / dias, 2),
                     "mb_por_rodada": round(sum(x["lidos_mb"] for x in xs) / len(xs)), "horas_dia": round(sum(x["s"] for x in xs) / 3600 / dias, 2),
                     "uso_do_teto": round(pior["s"] / max(1, pior["teto_s"]), 2), "estouros": sum(124 in x["rcs"] for x in xs)})
    return sorted(fora, key=lambda x: -x["gb_dia"])


def ler(desde: float, no: str = "", arq: Path = ARQUIVO) -> list[dict]:
    fora = []
    if not arq.is_file():
        return fora
    for linha in arq.read_text(encoding="utf-8").splitlines():
        try:
            x = json.loads(linha)
        except ValueError:                 # linha cortada por queda no meio da escrita
            continue
        if x["em"] >= desde and (not no or x["no"] == no):
            fora.append(x)
    return fora


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dias", type=float, default=7)
    ap.add_argument("--no", default="")
    a = ap.parse_args()
    linhas = ler(time.time() - a.dias * 86400, a.no)
    if not linhas:
        print("INDISPONÍVEL: nenhuma rodada medida no período")
        return 0
    dias = max(0.04, min(a.dias, (time.time() - min(x["em"] for x in linhas)) / 86400))
    r = resumo(linhas, dias)
    print(f"{len(linhas)} rodadas em {dias:.1f} dia(s)\n{'GB/dia':>8} {'MB/rodada':>9} {'rodadas':>7} {'h/dia':>6} {'teto':>5}  rotina")
    for x in r[:30]:
        print(f"{x['gb_dia']:8.2f} {x['mb_por_rodada']:9d} {x['rodadas']:7d} {x['horas_dia']:6.2f} {x['uso_do_teto']:5.0%}  {x['rotina']}")
    perto = [f"{x['rotina']} ({x['uso_do_teto']:.0%})" for x in r if x["uso_do_teto"] >= PERTO_DO_TETO]
    print("perto do teto:", ", ".join(perto) or "nenhuma")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
