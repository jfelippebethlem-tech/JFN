"""Lê o gabarito de recortes com UM motor, no ambiente dele, e grava os textos (24/12/2026). Quem dá a nota é
`tools.atualizar_ocr`, no ambiente do worker; aqui não se importa nada do JFN além do servidor do próprio motor.

    <python do ambiente> tools/prova_ocr.py <motor> <pasta do gabarito> <saida.json> [pasta do modelo]
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

LOTE = 16
SERVIDORES = Path(__file__).resolve().parents[1] / "deploy" / "itcampo" / "ocr_gpu"


def _servidor(nome: str):
    spec = importlib.util.spec_from_file_location(nome, SERVIDORES / f"{nome}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def leitor(motor: str, modelo: str | None):
    """lista de PNG → lista de textos, pela MESMA função e no MESMO lote que a produção usa."""
    if motor == "ppocrv6":
        s = _servidor("ppocrv6_servidor")
        s._carregar()
        return lambda dados: [s._ler_pagina(d)["texto"] for d in dados]
    return _servidor("vlm_servidor").carregar(motor, modelo)


def main(motor: str, pasta: str, saida: str, modelo: str | None = None) -> None:
    raiz = Path(pasta)
    ler = leitor(motor, modelo)
    imgs = sorted((x["img"] for x in json.loads((raiz / "gab.json").read_text())), key=lambda i: (raiz / i).stat().st_size)
    textos = {}
    for k in range(0, len(imgs), LOTE):
        textos.update(zip(imgs[k:k + LOTE], ler([(raiz / i).read_bytes() for i in imgs[k:k + LOTE]]), strict=True))
    Path(saida).write_text(json.dumps(textos, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
