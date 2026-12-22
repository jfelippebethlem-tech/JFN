#!/usr/bin/env python3
"""Repetidos do HD2 viram um conteúdo só, com TODOS os caminhos valendo (hardlink NTFS). Dono 21/12/2026: «veja se tudo que
esta nos hds […] nao tem nada repetido».

Regra: candidato = mesmo nome e mesmo tamanho; só junta com o sha256 do conteúdo INTEIRO igual nos dois. Nenhum caminho some
e nenhum leitor muda. Só tipos que a casa nunca edita no lugar (PDF, imagem, pacote) — em banco ou texto editável o
hardlink faria a mudança de um aparecer no outro.

    python tools/hd2_repetidos.py /mnt/f                 # simula: quanto há
    python tools/hd2_repetidos.py /mnt/f --aplicar [--teto-gb 60]
    python tools/hd2_repetidos.py data/sei_cache --qualquer-nome --aplicar     # 22/12/2026: 74,8 GB repetidos no it-campo
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

IMUTAVEIS = frozenset({".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".tar", ".gz", ".zst", ".zip"})
MINIMO = 64 * 1024
FORA = ("$RECYCLE.BIN", "System Volume Information")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(4 << 20):
            h.update(b)
    return h.hexdigest()


def candidatos(raiz: Path, qualquer_nome: bool = False) -> list[tuple[int, list[Path]]]:
    """(tamanho, caminhos) de cada grupo de mesmo (nome, tamanho) — ou só tamanho, com `qualquer_nome` — que ainda ocupam mais de um conteúdo no disco."""
    g: dict[tuple[str, int], dict[int, Path]] = defaultdict(dict)
    for d, subs, nomes in os.walk(raiz):
        subs[:] = [s for s in subs if s not in FORA]
        for n in nomes:
            if os.path.splitext(n)[1].lower() not in IMUTAVEIS:
                continue
            p = Path(d, n)
            try:
                st = p.lstat()
            except OSError:
                continue
            if st.st_size >= MINIMO and not p.is_symlink():
                g[("" if qualquer_nome else n, st.st_size)].setdefault(st.st_ino, p)
    return [(tam, list(x.values())) for (_n, tam), x in sorted(g.items(), key=lambda kv: -kv[0][1]) if len(x) > 1]


def juntar(fica: Path, sai: Path) -> None:
    """`sai` passa a apontar para o conteúdo de `fica`, por troca atômica: em nenhum instante o caminho falta."""
    tmp = sai.with_name(sai.name + ".jfnlink")
    tmp.unlink(missing_ok=True)
    os.link(fica, tmp)
    os.replace(tmp, sai)


def rodar(raiz: Path, aplicar: bool = False, teto_gb: float = 60.0, qualquer_nome: bool = False) -> dict:
    grupos = candidatos(raiz, qualquer_nome)
    r = {"grupos": len(grupos), "possivel_gb": round(sum(tam * (len(v) - 1) for tam, v in grupos) / 1e9, 2),
         "juntados": 0, "liberado_gb": 0.0, "conteudo_diferente": 0, "falhas": 0}
    livre = 0
    for _tam, v in grupos if aplicar else []:
        if livre >= teto_gb * 1e9:
            r["parou"] = "teto do ciclo"
            break
        vistos: dict[str, Path] = {}
        for p in v:
            try:
                antes = p.stat()
                h = sha256(p)
                if h not in vistos:
                    vistos[h] = p
                    continue
                if (p.stat().st_mtime_ns, p.stat().st_size) != (antes.st_mtime_ns, antes.st_size):
                    continue                                    # mexido durante a leitura
                juntar(vistos[h], p)
                r["juntados"] += 1
                livre += antes.st_size
            except FileNotFoundError:
                continue                                        # cache vivo: o arquivamento apagou no meio
            except OSError as exc:
                r["falhas"] += 1
                print(f"hd2_repetidos: {type(exc).__name__} em {p.name}", file=sys.stderr)
        r["conteudo_diferente"] += len(vistos) - 1
    r["liberado_gb"] = round(livre / 1e9, 2)
    return r


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("raiz", type=Path)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--teto-gb", type=float, default=60.0)
    ap.add_argument("--qualquer-nome", action="store_true", help="cache de captura: o mesmo PDF tem nome diferente em cada processo")
    a = ap.parse_args()
    if not a.raiz.is_dir():
        print(f"hd2_repetidos: {a.raiz} não está montado", file=sys.stderr)
        return 75
    r = rodar(a.raiz, a.aplicar, a.teto_gb, a.qualquer_nome)
    print("hd2_repetidos: " + json.dumps(r, ensure_ascii=False))
    return 1 if r["falhas"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
