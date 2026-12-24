"""Portão recusa commit com migração do fluxo sem registro no PG (15/12/2026: fluxo_006 parou 3 nós em laço)."""
from pathlib import Path

import pytest

from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import portao

RAIZ = Path(__file__).resolve().parents[1]


def test_aponta_a_migracao_que_falta_no_registro():
    sha = portao._git("rev-parse", "HEAD", repo=RAIZ)
    todas = {Path(n).stem for n in portao._git("ls-tree", "--name-only", sha, "deploy/vm2/postgres/", repo=RAIZ).split()
             if Path(n).name.startswith(("fluxo_", "captura_", "texto_ocr_"))}
    assert "fluxo_006" in todas
    assert portao.migracoes_sem_registro(RAIZ, sha, aplicadas=todas) == []
    assert portao.migracoes_sem_registro(RAIZ, sha, aplicadas=todas - {"fluxo_006"}) == ["fluxo_006"]
    assert portao.migracoes_sem_registro(RAIZ, sha, aplicadas=todas - {"captura_013", "texto_ocr_003"}) == ["captura_013", "texto_ocr_003"]


def test_pg_ilegivel_bloqueia(monkeypatch, capsys):
    monkeypatch.setattr(portao, "migracoes_sem_registro", lambda repo, sha: None)
    assert portao._migracoes_ok(RAIZ, "x") is False
    assert "não conferi" in capsys.readouterr().out


def test_a_do_acervo_entra_sozinha_so_quando_vai_para_o_main(monkeypatch, capsys):
    """24/12/2026: captura_* não era cobrada nem aplicada por ninguém."""
    feitas = []
    monkeypatch.setattr(portao, "migracoes_sem_registro", lambda repo, sha: ["captura_013"])
    monkeypatch.setattr(portao, "_aplicar_do_acervo", lambda repo, sha, vs: feitas.append(vs), raising=False)
    assert portao._migracoes_ok(RAIZ, "x") is True and feitas == []
    assert "captura_013" in capsys.readouterr().out
    assert portao._migracoes_ok(RAIZ, "x", publicando=True) is True and feitas == [["captura_013"]]

    def cai(*_):
        raise ValueError("não só acrescenta")
    monkeypatch.setattr(portao, "_aplicar_do_acervo", cai)
    assert portao._migracoes_ok(RAIZ, "x", publicando=True) is False


@precisa_pg
def test_aplica_a_que_falta_e_recusa_a_que_apaga(con, esquema_tmp):  # noqa: F811
    from compliance_agent.fluxo import schema
    ins = "INSERT INTO migracoes(versao) VALUES ('{0}'); COMMIT;"
    cria = 'BEGIN; SET LOCAL search_path TO :"esquema"; CREATE TABLE nova_t(a int); ' + ins.format("captura_900")
    assert schema.aplicar_publicas(con, {"captura_900": cria}, esquema_tmp) == ["captura_900"]
    assert schema.aplicar_publicas(con, {"captura_900": cria}, esquema_tmp) == []
    with pytest.raises(ValueError):
        schema.aplicar_publicas(con, {"captura_901": "BEGIN; DROP TABLE nova_t; COMMIT;"}, esquema_tmp)
    assert con.execute("SELECT to_regclass('nova_t')").fetchone()[0]
    assert con.execute("SHOW lock_timeout").fetchone()[0] == "0"
