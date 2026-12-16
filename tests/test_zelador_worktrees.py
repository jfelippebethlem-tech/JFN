"""Zelador: worktree já incorporado ao main sai sozinho, só com todas as provas (dono 16/12/2026: «100% automatizado»).

Controle positivo: worktree limpo cujo commit já entrou no main (por cherry-pick, outro SHA) e só tem `.venv` fora
do git. Controles negativos: commit que não está no main, alteração não commitada, arquivo fora do git que não é
regenerável e worktree recente — todos ficam, com o motivo.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "zelador"))
import zelador as Z  # noqa: E402

VELHO = str(int(time.time()) - 5 * 86400)


def _g(repo: Path, *a: str, data: str | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    if data:
        env |= {"GIT_AUTHOR_DATE": f"{data} +0000", "GIT_COMMITTER_DATE": f"{data} +0000"}
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True, env=env).stdout


def _envelhecer(d: Path) -> None:
    os.utime(d, (int(VELHO), int(VELHO)))


def test_worktrees_incorporados(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _g(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n")
    _g(repo, "add", "a.txt")
    _g(repo, "commit", "-qm", "base", data=VELHO)

    def wt(nome: str, conteudo: str, data: str | None = VELHO) -> Path:
        d = tmp_path / nome
        _g(repo, "worktree", "add", "-q", "-b", nome, str(d), "main")
        (d / f"{nome}.txt").write_text(conteudo)
        _g(d, "add", f"{nome}.txt")
        _g(d, "commit", "-qm", nome, data=data)
        return d

    pronto = wt("pronto", "x\n")
    _g(repo, "cherry-pick", _g(pronto, "rev-parse", "HEAD").strip())   # entrou no main com outro SHA
    (pronto / ".venv").mkdir()
    unico = wt("unico", "y\n")
    sujo = wt("sujo", "z\n")
    _g(repo, "cherry-pick", _g(sujo, "rev-parse", "HEAD").strip())
    (sujo / "a.txt").write_text("mexido\n")
    alheio = wt("alheio", "w\n")
    _g(repo, "cherry-pick", _g(alheio, "rev-parse", "HEAD").strip())
    (alheio / "resultado.json").write_text("{}")
    novo = wt("novo", "n\n", data=None)                                # commit de agora
    _g(repo, "cherry-pick", _g(novo, "rev-parse", "HEAD").strip())
    for d in (pronto, unico, sujo, alheio):
        _envelhecer(d)

    r = {d.name: (ramo, fica) for d, ramo, fica in Z.worktrees_incorporados(repo)}
    assert r["pronto"] == ("pronto", None)
    assert r["unico"][1] == "commit que não está no main"
    assert "não commitada" in r["sujo"][1]
    assert "resultado.json" in r["alheio"][1]
    assert r["novo"][1].startswith("mexido há")

    class C:
        perfil = Z.Perfil("t", raizes=[], repos_git=[repo])
        acoes: list = []
        regenerado_bytes = 0
        id = "t"
        con = None
    monkeypatch.setattr(Z.A, "journal", lambda *a, **k: None)
    Z.limpar_worktrees(C, executar=True)
    assert not pronto.exists() and unico.exists() and sujo.exists() and alheio.exists() and novo.exists()
    assert "pronto" not in _g(repo, "branch", "--list", "pronto")
    assert any("worktree fica" in a and "unico" in a for a in C.acoes)
