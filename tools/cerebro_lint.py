# -*- coding: utf-8 -*-
"""Conferência do segundo cérebro (vault), sem IA: links quebrados, notas soltas, nomes repetidos e retomada única.

    python tools/cerebro_lint.py                 # mostra o placar
    python tools/cerebro_lint.py --gravar        # regrava `indices/MAPA-DAS-NOTAS.md` e `indices/SAUDE-DO-CEREBRO.md`
    python tools/cerebro_lint.py --maximo 30     # sai 1 se houver mais links quebrados que isto

Nunca apaga nem move nota. Link para uma memória do Claude (`~/.claude/projects/*/memory`) não é quebrado: a nota mora
fora do vault e se acha por `brain_recall`. Nasceu em 25/12/2026: 188 links para uma categoria que não existia e 1.076
notas sem ninguém apontando para elas.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

VAULT = Path(os.environ.get("JFN_VAULT") or Path.home() / "vault")
MEMORIAS = Path.home() / ".claude" / "projects"
PULAR = {".git", ".obsidian", ".trash", ".claude", ".stversions", "graphify-out", "node_modules"}
GERADAS = {"mapa-das-notas", "saude-do-cerebro"}
# pastas em que a nota se acha pela própria pasta ou por página gerada: não ter link de entrada é o esperado
SOLTA_ESPERADA = ("entidades/", "diario/", "arquivo/", "aprendizados/automelhoria/", "aprendizados/yoda-autoauditoria/",
                  "jfn/pericias-agente/", "jfn/itens/")
_LINK = re.compile(r"\[\[([^\]|#\n]+)")
_CODIGO = re.compile(r"```.*?```|`[^`\n]*`", re.S)
_RESUMO = re.compile(r"^(?:resumo|description):\s*[\"']?(.+?)[\"']?\s*$", re.M)


def _alvo(link: str) -> str:
    return link.strip().rstrip("\\").split("/")[-1].lower().removesuffix(".md")


def _notas(vault: Path) -> dict[Path, str]:
    return {p.relative_to(vault): p.read_text(encoding="utf-8", errors="replace") for p in sorted(vault.rglob("*.md"))
            if not PULAR & set(p.relative_to(vault).parts) and ".sync-conflict" not in p.name}


def memorias(raiz: Path = MEMORIAS) -> set[str]:
    return {p.stem.lower() for p in raiz.glob("*/memory/*.md")}


def conferir(vault: Path = VAULT, mem: set[str] | None = None) -> dict:
    notas = _notas(vault)
    mem = memorias() if mem is None else mem
    nomes = defaultdict(list)
    for r in notas:
        nomes[r.stem.lower()].append(str(r))
    anexos = {p.name.lower() for p in vault.rglob("*") if p.is_file() and p.suffix != ".md" and ".git" not in p.parts}
    entra, quebrados, para_memoria = Counter(), [], 0
    for r, t in notas.items():
        geradas = r.stem.lower() in GERADAS
        for link in _LINK.findall(_CODIGO.sub("", t)):
            a = _alvo(link)
            if a in nomes:
                if not geradas and a != r.stem.lower():
                    entra[a] += 1
            elif a in mem:
                para_memoria += 1
            elif a and a not in anexos:
                quebrados.append((str(r), link.strip()))
    soltas = [str(r) for r in notas if not entra[r.stem.lower()] and r.stem.lower() not in GERADAS
              and len(r.parts) > 1 and not str(r).startswith(SOLTA_ESPERADA)]
    retomadas = [str(r) for r in notas if r.stem.lower().startswith("retomada") and r.parts[0] != "arquivo"]
    return {"notas": len(notas), "quebrados": quebrados, "para_memoria": para_memoria, "soltas": soltas,
            "repetidos": {k: v for k, v in nomes.items() if len(v) > 1 and not re.fullmatch(r"[\d-]+", k)},
            "retomadas": retomadas, "_textos": notas}


def _resumo(texto: str) -> str:
    m = _RESUMO.search(texto[:3000])
    t = m.group(1) if m else next((x.lstrip("# ").strip() for x in texto.splitlines() if x.startswith("# ")), "")
    return re.sub(r"\[\[|\]\]|\|", " ", t)[:160].strip()


def mapa(r: dict) -> str:
    pastas = defaultdict(list)
    for n in r["soltas"]:
        pastas[str(Path(n).parent)].append(n)
    linhas = ["---", "tipo: indice", "gerado: tools/cerebro_lint.py", f"atualizado: {date.today()}", "---", "# Mapa das notas",
              "", "Notas que nenhuma outra cita, por pasta, para nada ficar solto. Gerado por código: não editar.", ""]
    for p, ns in sorted(pastas.items()):
        linhas += [f"## {p} ({len(ns)})", ""]
        linhas += [f"- [[{n[:-3]}]] · {_resumo(r['_textos'][Path(n)])}".rstrip(" ·") for n in ns] + [""]
    return "\n".join(linhas)


def saude(r: dict) -> str:
    linhas = ["---", "tipo: indice", "gerado: tools/cerebro_lint.py", f"atualizado: {date.today()}", "---",
              "# Saúde do cérebro", "", "| Medida | Valor |", "|---|---:|", f"| Notas | {r['notas']} |",
              f"| Links quebrados | {len(r['quebrados'])} |", f"| Links para memórias do Claude (`brain_recall`) | {r['para_memoria']} |",
              f"| Notas soltas (ligadas por [[MAPA-DAS-NOTAS]]) | {len(r['soltas'])} |",
              f"| Nomes repetidos em pastas diferentes | {len(r['repetidos'])} |", f"| Retomadas vivas (tem de ser 1) | {len(r['retomadas'])} |",
              "", "## Links quebrados", ""]
    return "\n".join(linhas + [f"- `{o}` → `{a}`" for o, a in r["quebrados"]] + [""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gravar", action="store_true")
    ap.add_argument("--maximo", type=int)
    a = ap.parse_args(argv)
    if not (VAULT / "00-INDEX.md").exists():
        print(f"cerebro_lint: vault ausente em {VAULT}", file=sys.stderr)
        return 2
    r = conferir()
    if a.gravar:
        (VAULT / "indices").mkdir(exist_ok=True)
        (VAULT / "indices" / "MAPA-DAS-NOTAS.md").write_text(mapa(r), encoding="utf-8")
        (VAULT / "indices" / "SAUDE-DO-CEREBRO.md").write_text(saude(r), encoding="utf-8")
    print("cerebro_lint: " + json.dumps({"verificado": True, "notas": r["notas"], "quebrados": len(r["quebrados"]),
                                         "para_memoria": r["para_memoria"], "soltas": len(r["soltas"]),
                                         "repetidos": len(r["repetidos"]), "retomadas": len(r["retomadas"])}))
    ruim = len(r["retomadas"]) != 1 or (a.maximo is not None and len(r["quebrados"]) > a.maximo)
    return 1 if ruim else 0


if __name__ == "__main__":
    raise SystemExit(main())
