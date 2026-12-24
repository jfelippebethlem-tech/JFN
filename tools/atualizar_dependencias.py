"""Atualização SEMANAL das bibliotecas Python do JFN, sem pedir a ninguém (E17; dono 24/12/2026: «sempre temos que buscar
atualizações de tudo que usamos e fazer automaticamente»). Roda na VM-1.

  1. numa árvore separada, a partir do `main`, refaz as travas com o que já tem 7 dias de publicado (`lock_dependencias`);
  2. nada mudou = em dia; mudou = commit e `git push` ao `main`, que passa pelo portão: a suíte roda nas VMs JÁ com as versões
     da trava nova (`portao_no.sh`). Reprovou = nada entra, e o motivo sai na linha de resultado;
  3. passou = a árvore da VM-1 anda (ff-only) e cada máquina se alinha pela rotina `sincronizar_venv_*`.
Os pacotes presos em versão exata no `requirements.txt` (`==`) não andam aqui: saem em `presos`, com a versão nova ao lado.

    python -m tools.atualizar_dependencias [--simular]      → última linha: `atualizar_dependencias: {json}`
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ARVORE = Path.home() / "wt-dependencias"
TRAVAS = ("requirements-sei.lock", "requirements-dev.lock", "requirements.lock")
DIAS = 7
ASSINA = "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"


def _git(arvore: Path, *args: str, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(arvore), *args], capture_output=True, text=True, errors="replace", timeout=timeout)


def _exigir(p: subprocess.CompletedProcess) -> str:
    if p.returncode:
        raise RuntimeError(f"{' '.join(p.args[:5])}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout.strip()


def versoes(texto: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for n, v in re.findall(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", texto, re.M):
        out.setdefault(n.lower(), set()).add(v)
    return out


def mudancas(antes: str, depois: str) -> dict[str, str]:
    a, d = versoes(antes), versoes(depois)
    def f(x):
        return "/".join(sorted(x)) if x else "-"
    return {p: f"{f(a.get(p))}→{f(d.get(p))}" for p in sorted(a.keys() | d.keys()) if a.get(p) != d.get(p)}


def presos(requisitos: str, ultima) -> dict[str, str]:
    """{pacote: «em uso→mais nova»} dos presos por `==` que ficaram para trás."""
    out = {}
    for n, v in re.findall(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([0-9][^\s#;]*)", requisitos, re.M):
        nova = ultima(n)
        if nova and nova != v:
            out[n] = f"{v}→{nova}"
    return out


def _ultima_no_pypi(nome: str) -> str | None:
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{nome}/json", timeout=30) as r:
            return json.loads(r.read().decode())["info"]["version"]
    except (OSError, ValueError, KeyError):
        return None


def _preparar_arvore() -> str:
    _exigir(_git(RAIZ, "fetch", "-q", "origin"))
    if not ARVORE.is_dir():
        _exigir(_git(RAIZ, "worktree", "add", "-q", "--detach", str(ARVORE), "origin/main"))
    if sujo := _exigir(_git(ARVORE, "status", "--porcelain", "--untracked-files=no", "--", ".", ":(exclude)data",
                            *(f":(exclude){t}" for t in TRAVAS))):
        raise RuntimeError(f"{ARVORE} tem mudança que não é da rotina: {sujo.splitlines()[:3]}")
    _exigir(_git(ARVORE, "checkout", "-q", "--", *TRAVAS))          # trava de uma rodada interrompida
    _exigir(_git(ARVORE, "checkout", "-q", "--detach", "origin/main"))
    return _exigir(_git(ARVORE, "rev-parse", "HEAD"))


def atualizar(simular: bool) -> dict:
    base = _preparar_arvore()
    antes = {t: (ARVORE / t).read_text(encoding="utf-8") for t in TRAVAS}
    p = subprocess.run([str(RAIZ / ".venv/bin/python"), "tools/lock_dependencias.py", "--upgrade", "--dias", str(DIAS)],
                       cwd=ARVORE, capture_output=True, text=True, errors="replace", timeout=3600)
    _exigir(p)
    mudou = mudancas("\n".join(antes.values()), "\n".join((ARVORE / t).read_text(encoding="utf-8") for t in TRAVAS))
    r = {"base": base[:10], "mudou": len(mudou), "pacotes": mudou,
         "presos": presos((ARVORE / "requirements.txt").read_text(encoding="utf-8"), _ultima_no_pypi)}
    if not mudou:
        return r | {"resultado": "em_dia"}
    if simular:
        _exigir(_git(ARVORE, "checkout", "-q", "--", *TRAVAS))
        return r | {"resultado": "simulada"}
    _exigir(_git(ARVORE, "add", *TRAVAS))
    _exigir(_git(ARVORE, "commit", "-q", "-m", f"chore(deps): {len(mudou)} bibliotecas atualizadas (rotina semanal)\n\n{ASSINA}"))
    sha = _exigir(_git(ARVORE, "rev-parse", "HEAD"))
    push = _git(ARVORE, "push", "origin", f"{sha}:refs/heads/main", timeout=10800)      # o portão roda aqui dentro
    if push.returncode or "-> main" not in push.stderr + push.stdout:
        return r | {"resultado": "reprovada", "commit": sha[:10], "motivo": (push.stderr + push.stdout).strip()[-700:]}
    junta = _git(RAIZ, "merge", "--ff-only", sha)
    return r | {"resultado": "publicada", "commit": sha[:10], "vm1": "em dia" if junta.returncode == 0 else
                f"a árvore da VM-1 não andou: {junta.stderr.strip()[-200:]}"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--simular", action="store_true", help="refaz as travas e mostra, sem commit nem push")
    try:
        r = atualizar(ap.parse_args(argv).simular)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        r = {"resultado": "erro", "motivo": str(e)[:500]}
    print("atualizar_dependencias: " + json.dumps(r, ensure_ascii=False))
    return 0 if r["resultado"] in ("em_dia", "simulada", "publicada") else 1


if __name__ == "__main__":
    raise SystemExit(main())
