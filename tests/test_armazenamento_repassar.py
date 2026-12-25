"""Drive pelo it-campo (25/12/2026): da VM o Google recusou o backup de 3 GB em 6 de 7 dias; de lá subiu de primeira."""
import subprocess

import pytest

from compliance_agent import armazenamento as A

CHAVE = "vm1/JFN/data/backups/compliance-20261225-065036.db.gz.age"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_ARMAZENAMENTO_DB", str(tmp_path / "i.db"))
    c = A.conectar(tmp_path / "i.db")
    c.execute("INSERT INTO unidades (chave, maquina, origem, tipo, classe, natureza, bytes, md5, sha1, criado_em) "
              "VALUES (?,'vm1','/x','arquivo','backup_db','insubstituivel',10,'aa','bb','2026')", (CHAVE,))
    return c


def _copia(c, destino, status):
    c.execute("INSERT OR REPLACE INTO copias (chave, destino, url, status, hash, bytes) VALUES (?,?,'u',?,'bb',10)", (CHAVE, destino, status))


def _roda(con, monkeypatch, md5="aa"):
    cmds = []
    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **k: cmds.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setitem(A.DESTINOS, "hd2", "hd2:frio")
    monkeypatch.setitem(A.DESTINOS, "gdrive", "gdrive:frio")
    monkeypatch.setattr(A.Rclone, "stat", lambda self, u: {"Size": 10, "Hashes": {"md5": md5}})
    return A.repassar(con, A.Rclone(binario="rclone", orcamento=None), CHAVE, "gdrive"), cmds


def test_repassa_do_hd_e_so_vale_com_o_md5(con, monkeypatch):
    _copia(con, "hd2", "ok"); _copia(con, "gdrive", "sumida")
    status, cmds = _roda(con, monkeypatch)
    assert status == "ok" and cmds[0][0] == "ssh" and cmds[0][-1].endswith(f"hd2:frio/{CHAVE} gdrive:frio/{CHAVE}")
    assert con.execute("SELECT status FROM copias WHERE destino='gdrive'").fetchone()[0] == "ok"
    _copia(con, "gdrive", "sumida")
    assert _roda(con, monkeypatch, md5="zz")[0] == "divergente"


def test_nao_envia_sem_copia_boa_no_hd_nem_repete(con, monkeypatch):
    _copia(con, "hd2", "sumida")
    assert _roda(con, monkeypatch) == ("sem_origem", [])
    _copia(con, "gdrive", "ok")
    assert _roda(con, monkeypatch) == ("ok", [])
