"""Portão recusa commit com migração do fluxo sem registro no PG (15/12/2026: fluxo_006 parou 3 nós em laço)."""
from pathlib import Path

from tools import portao

RAIZ = Path(__file__).resolve().parents[1]


def test_aponta_a_migracao_que_falta_no_registro():
    sha = portao._git("rev-parse", "HEAD", repo=RAIZ)
    todas = {Path(n).stem for n in portao._git("ls-tree", "--name-only", sha, "deploy/vm2/postgres/", repo=RAIZ).split()
             if Path(n).name.startswith("fluxo_")}
    assert "fluxo_006" in todas
    assert portao.migracoes_sem_registro(RAIZ, sha, aplicadas=todas) == []
    assert portao.migracoes_sem_registro(RAIZ, sha, aplicadas=todas - {"fluxo_006"}) == ["fluxo_006"]


def test_pg_ilegivel_bloqueia(monkeypatch, capsys):
    monkeypatch.setattr(portao, "migracoes_sem_registro", lambda repo, sha: None)
    assert portao._migracoes_ok(RAIZ, "x") is False
    assert "não conferi" in capsys.readouterr().out
