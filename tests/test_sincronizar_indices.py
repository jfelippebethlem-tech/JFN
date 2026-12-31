# -*- coding: utf-8 -*-
"""O índice alheio vem do provedor principal, e cópia interrompida não fica ocupando disco (25/12/2026)."""
import os
import sqlite3
import time

from compliance_agent import armazenamento as A

_SINCRONIZAR = A.sincronizar_indices          # o conftest troca o atributo por um dublê em cada teste


def _indice(p, n):
    con = sqlite3.connect(p)
    con.executescript(A.ESQUEMA)
    con.executemany("INSERT INTO membros(maquina, caminho, chave, md5, bytes) VALUES('x', ?, 'k', ?, 1)",
                    [(f"/a/{i}" * 9, f"m{i}") for i in range(n)])
    con.commit()
    con.close()


class _RC:
    def __init__(self, tem):
        self.tem, self.pedidos = tem, []

    def baixar(self, remoto, local, *_a, **_k):
        self.pedidos.append(remoto)
        ok = any(remoto.startswith(t) for t in self.tem)
        if ok and not local.exists():
            _indice(local, 1)
        return ok, ""


def test_principal_primeiro_e_partial_velho_sai(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path)
    monkeypatch.setattr(A, "maquina", lambda: "vm2")
    velho, novo, bom = (tmp_path / n for n in ("itcampo.db.aa.partial", "itcampo.db.bb.partial", "itcampo.db"))
    for f in (velho, novo, bom):
        f.write_text("x")
    os.utime(velho, (time.time() - 86400,) * 2)
    os.utime(bom, (time.time() - 86400,) * 2)
    rc = _RC(("gdrive:", "hd2:"))
    out = _SINCRONIZAR(rc)
    assert set(out.values()) == {A.INDICE_REMOTO["gdrive"]} and all(p.startswith("gdrive:") for p in rc.pedidos)
    assert not velho.exists() and novo.exists() and bom.exists()


def test_sem_o_principal_usa_a_segunda_copia(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path)
    monkeypatch.setattr(A, "maquina", lambda: "vm2")
    segunda = next(n for n in (*A.DISCOS_DO_INDICE, *A.PREFERENCIA_DOWNLOAD) if n in A.INDICE_REMOTO and n != A.NUVENS["principal"])     # muda por máquina
    assert set(_SINCRONIZAR(_RC((f"{segunda}:",))).values()) == {A.INDICE_REMOTO[segunda]}


def test_copia_de_outra_maquina_abre_so_para_leitura_e_sem_diario(monkeypatch, tmp_path):
    """29/12/2026: aberta para escrita, a cópia ganhava `-wal`; a troca do arquivo a deixava «malformed»."""
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path)
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "proprio" / "indice.db")
    p = tmp_path / "vm1.db"
    _indice(p, 5)
    antes = p.read_bytes()
    con = A.conectar(p)
    assert con.execute("SELECT count(*) n FROM membros").fetchone()["n"] == 5
    try:
        con.execute("DELETE FROM membros")
        raise AssertionError("aceitou escrita")
    except sqlite3.OperationalError:
        pass
    novo = tmp_path / "novo"
    _indice(novo, 3000)
    os.replace(novo, p)                       # a sincronização troca o arquivo com o leitor aberto
    assert con.execute("SELECT count(*) FROM membros").fetchone()[0] == 5
    con.close()
    assert A.conectar(p).execute("PRAGMA quick_check").fetchone()[0] == "ok"
    assert p.read_bytes() != antes and not list(tmp_path.glob("*-wal")) and not list(tmp_path.glob("*-shm"))
    proprio = A.conectar()                    # o índice desta máquina segue com escrita
    proprio.execute("DELETE FROM membros")
    proprio.close()


def test_copia_estragada_cede_a_vez_a_segunda_e_nao_para_o_zelador(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path)
    monkeypatch.setattr(A, "maquina", lambda: "vm2")

    class RC(_RC):
        def baixar(self, remoto, local, *_a, **_k):
            self.pedidos.append(remoto)
            local.unlink(missing_ok=True)
            _indice(local, 3000)
            if remoto.startswith("gdrive:"):
                b = bytearray(local.read_bytes())
                b[4096 * 9:4096 * 40] = b"\xff" * (4096 * 31)
                local.write_bytes(b)
            return True, ""

    (tmp_path / "vm1.db-wal").write_text("resto")
    out = _SINCRONIZAR(RC(()))
    assert out and not any(v.startswith("gdrive:") or v == "não encontrado" for v in out.values())
    assert not (tmp_path / "vm1.db-wal").exists()
    ruim = tmp_path / "vm1.db"
    b = bytearray(ruim.read_bytes())
    b[4096:] = b"\xff" * (len(b) - 4096)
    ruim.write_bytes(b)
    proprio = sqlite3.connect(":memory:")
    proprio.row_factory = sqlite3.Row
    proprio.executescript(A.ESQUEMA)
    assert A.conteudo_guardado(proprio, "m1", 1, "reobtivel", [A.conectar(ruim)]) is None
