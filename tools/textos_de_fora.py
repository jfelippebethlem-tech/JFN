# -*- coding: utf-8 -*-
"""Quais textos de documento só a outra máquina tem (31/12/2026). Chamado por `deploy/itcampo/replica/padroes_remoto.sh`.

O nome do lateral traz o hash do PDF (`sei_<nº>.<hash>.e4.json`), e cada máquina leu a sua captura: comparar nome ou tamanho, como o rsync
faz, trouxe 579 mil arquivos (27 GB) quando faltavam 263.819 documentos (4,6 GB). Aqui compara-se o DOCUMENTO: vem o que não existe aqui e o que
aqui é só a casca (sem texto) e lá não é.

    find … -printf '%s %P\\n' > aqui ; ssh nó find … > la ; python -m tools.textos_de_fora aqui la > lista_para_o_rsync
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict

CASCA = 1500          # bytes: lateral sem página nenhuma de texto (498 a 663 nos autos de 030001/031461/2026)


def _por_documento(linhas) -> dict[str, list[tuple[int, str]]]:
    d = defaultdict(list)
    for linha in linhas:
        tam, _, nome = linha.rstrip("\n").partition(" ")
        if m := re.match(r"\d{6}_\d{6}_\d{4}/sei_\d+(?=\.)", nome):
            d[m[0]].append((int(tam), nome))
    return d


def faltam(aqui, la) -> list[str]:
    maior = {k: max(t for t, _ in v) for k, v in _por_documento(aqui).items()}
    return sorted(n for k, v in _por_documento(la).items()
                  if k not in maior or maior[k] < CASCA and max(t for t, _ in v) > 3 * maior[k] for _, n in v)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as a, open(sys.argv[2], encoding="utf-8") as b:
        print("\n".join(faltam(a, b)))
