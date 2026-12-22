# -*- coding: utf-8 -*-
"""Recorte por PERÍODO ou GOVERNO — régua única do filtro global do painel (decisão do dono 29/11/2026).

`janela(governo=, de=, ate=)` → (de, ate) em ISO, ou None quando o governo ainda não começou. Governo e período se
cruzam (interseção). `cobertura(fonte, de, ate)` diz o que a base TEM naquela janela: COMPLETO, PARCIAL (com a nota)
ou INDISPONIVEL — nunca zero calado. Mandatos e cobertura vêm de `config/governos.yaml`.
"""
from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

ARQ = Path(__file__).resolve().parents[1] / "config" / "governos.yaml"


@lru_cache(maxsize=1)
def _cfg() -> dict:
    return yaml.safe_load(ARQ.read_text(encoding="utf-8"))


def governos() -> list[dict]:
    return list(_cfg()["governos"])


def governo(gid: str) -> dict:
    for g in governos():
        if g["id"] == gid:
            return g
    raise ValueError(f"governo desconhecido: {gid!r}")


def janela(governo: str | None = None, de: str | None = None, ate: str | None = None,
           hoje: date | None = None) -> tuple[str | None, str] | None:
    hoje_s = (hoje or date.today()).isoformat()
    a, b = de, ate or hoje_s
    if governo:
        g = globals()["governo"](governo)
        a = max(filter(None, (a, g["de"])))
        b = min(b, g["ate"] or hoje_s)
    b = min(b, hoje_s)
    if a and a > b:
        if governo and not de and not ate:
            return None                         # mandato que ainda não começou
        raise ValueError(f"período vazio: {a} > {b}")
    return a, b


def cobertura(fonte: str, de: str | None, ate: str) -> dict:
    f = _cfg()["fontes"][fonte]
    completo, parcial = f["completo_de"], f.get("parcial_de")
    base = {"fonte": f["rotulo"], "de": de, "ate": ate}
    if ate < (parcial or completo):
        return {**base, "estado": "INDISPONIVEL", "nota": f"{f['rotulo']} só existe na base a partir de "
                f"{(parcial or completo)[8:10]}/{(parcial or completo)[5:7]}/{(parcial or completo)[:4]}."}
    if de is not None and de >= completo:
        return {**base, "estado": "COMPLETO", "coberto_de": de}
    coberto_de = max(filter(None, (de, parcial or completo)))
    nota = f"Coberto só de {coberto_de[8:10]}/{coberto_de[5:7]}/{coberto_de[:4]} em diante"
    if parcial and coberto_de < completo:
        nota += f"; {f.get('nota_parcial', 'parte do período é parcial')}"
    return {**base, "estado": "PARCIAL", "coberto_de": coberto_de, "nota": nota.rstrip(".") + "."}
