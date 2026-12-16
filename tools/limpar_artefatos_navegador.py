"""Apaga as pastas `playwright-artifacts-*` órfãs do /tmp (downloads que o navegador deixou para trás).

16/12/2026, MEDIDO no it-campo: o /tmp do WSL é tmpfs de 13 GB (memória) e estava 100% cheio, com 2.894 pastas
(12 GB, de 15/12 10h39 a 16/12 08h56) que nenhum processo vivo usava. O Playwright só apaga a pasta quando o
navegador fecha normalmente. Job morto por timeout ou pelo governador a deixa para trás, e o documento já foi
copiado para o `sei_cache` (ou é baixado de novo do SEI). Efeitos: «No space left on device» em download e teste,
e a memória do tmpfs pressionando o nó (swap a 99,5%).

O zelador do it-campo só olhava `~/JFN-sessoes/*/tmp`, com idade de 2 dias e uma vez por dia; nesse ritmo, 12 GB por
dia não cabem. Esta rotina roda a cada 30 min em todo nó com navegador. Sai só a pasta com mais de `--idade-min`
minutos E que nenhum processo tem aberta (fd, cwd ou linha de comando).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path

PADRAO = "playwright-artifacts-*"


def _links(p: Path) -> list[str]:
    try:                                   # processo que terminou no meio da leitura (ou de outro usuário)
        return [os.readlink(f) for f in (p / "fd").iterdir()] + [os.readlink(p / "cwd")]
    except OSError:
        return []


def _argumentos(p: Path) -> list[str]:
    try:
        return (p / "cmdline").read_bytes().decode("utf-8", "replace").split("\0")
    except OSError:
        return []


def em_uso(raiz_proc: Path = Path("/proc")) -> set[str]:
    """Nomes das pastas de artefato que algum processo vivo referencia (fd aberto, cwd ou argumento)."""
    nomes: set[str] = set()
    for p in raiz_proc.glob("[0-9]*"):
        for a in _links(p) + _argumentos(p):
            for parte in Path(a).parts if a else ():
                if parte.startswith("playwright-artifacts-"):
                    nomes.add(parte)
    return nomes


def limpar(tmp: Path, idade_min: float, aplicar: bool, vivos: set[str] | None = None,
           agora: float | None = None) -> dict:
    agora = time.time() if agora is None else agora
    vivos = em_uso() if vivos is None else vivos
    out = {"pastas": 0, "apagadas": 0, "bytes": 0, "em_uso": 0, "novas": 0}
    for d in tmp.glob(PADRAO):
        if not d.is_dir() or d.is_symlink():
            continue
        out["pastas"] += 1
        if d.name in vivos:
            out["em_uso"] += 1
            continue
        if agora - d.stat().st_mtime < idade_min * 60:
            out["novas"] += 1
            continue
        n = sum(f.stat().st_size for f in d.rglob("*") if f.is_file() and not f.is_symlink())
        if aplicar:
            shutil.rmtree(d, ignore_errors=True)
            if d.exists():
                continue
        out["apagadas"] += 1
        out["bytes"] += n
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tmp", default="/tmp")
    ap.add_argument("--idade-min", type=float, default=60.0)
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)
    r = limpar(Path(a.tmp), a.idade_min, a.aplicar)
    livre = shutil.disk_usage(a.tmp)
    r["tmp_livre_pct"] = round(livre.free / livre.total * 100, 1)
    r["gb"] = round(r.pop("bytes") / 1e9, 2)
    print(json.dumps({**r, "aplicar": a.aplicar}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
