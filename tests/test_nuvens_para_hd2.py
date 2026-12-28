# -*- coding: utf-8 -*-
"""28/12/2026, dono: «quando o it campo voltar, tem que esvaziar o drive e jogar tudo do sistema no hd2 também automaticamente»."""
import os
import sqlite3
import time

import pytest

from compliance_agent import armazenamento as A
from compliance_agent import nuvens_para_hd2 as N
from tests.test_armazenamento_zelador import NuvemFalsa


class Nuvem(NuvemFalsa):
    def copiar_lote(self, origem, destino, itens):
        for rel, _ in itens:
            self.enviar(self._p(f"{origem}/{rel}"), f"{destino}/{rel}")
        return True, ""

    def apagar(self, remoto, extra=()):
        self._p(remoto).unlink()
        return True, ""


@pytest.fixture
def m(tmp_path, monkeypatch):
    """O it-campo e o índice de uma VM (`vm3`), que é quem guardou os arquivos na nuvem enquanto ele estava desligado."""
    (tmp_path / "tmp").mkdir()
    outros = tmp_path / "outros"
    outros.mkdir()
    eu = {"db": tmp_path / "itcampo.db"}
    monkeypatch.setattr(A, "_tmp_base", lambda: str(tmp_path / "tmp"))
    monkeypatch.setattr(A, "caminho_indice", lambda: eu["db"])
    monkeypatch.setattr(A, "dir_indices_outros", lambda: outros)
    monkeypatch.setattr(A, "caminho_consumo", lambda: tmp_path / "consumo.json")
    monkeypatch.setenv("JFN_MAQUINA", "itcampo")
    A.configurar()                           # outro teste do lote pode ter deixado a configuração de um nó sem o HD2
    rc = Nuvem(tmp_path / "nuvem")
    monkeypatch.setattr(N, "_disco", lambda rel: rc._p("hd2:" + rel))
    con, vm = A.conectar(), A.conectar(outros / "vm3.db")
    for v in ("vm1", "vm2"):
        A.conectar(outros / f"{v}.db").close()

    def guardar(nome, classe, destinos):
        p = tmp_path / nome
        p.write_bytes(os.urandom(3000))
        u = A.unidade_arquivo(p, classe, maq="vm3")
        assert A.copias_ok(A.enviar_unidade(vm, rc, u, "c", destinos=destinos)) == set(destinos)
        return u

    def indices_novos():
        for f in outros.glob("*.db"):
            os.utime(f, (time.time() + 60,) * 2)

    def na_vm():
        """`adotar` como roda na VM: o índice dela é o próprio, o do it-campo chega pela sincronização."""
        con.commit()
        copia = sqlite3.connect(outros / "itcampo.db")
        con.backup(copia)
        copia.close()
        eu["db"] = outros / "vm3.db"
        r = N.adotar(vm)
        eu["db"] = tmp_path / "itcampo.db"
        (outros / "itcampo.db").unlink()
        return r

    def status(u):
        return {r["destino"]: r["status"] for r in vm.execute("SELECT destino, status FROM copias WHERE chave=?", (u.chave,))}
    m = type("M", (), dict(rc=rc, con=con, vm=vm, guardar=staticmethod(guardar), indices_novos=staticmethod(indices_novos),
                           na_vm=staticmethod(na_vm), status=staticmethod(status)))
    yield m
    con.close()
    vm.close()
    monkeypatch.undo()
    A.configurar()


def _la(m, u, d):
    return m.rc._p(A.url(d, u.chave)).exists()


def test_so_sai_da_nuvem_depois_que_a_maquina_aponta_para_o_hd2(m):
    u, fim = m.guardar("a.pdf", "sei_pdf", ("gdrive",)), time.time() + 60
    assert N.copiar(m.con, m.rc, fim, "c")["copiados"] == 1 and _la(m, u, "hd2")
    m.indices_novos()
    assert N.apagar(m.con, m.rc, fim, "c")["esperam"] == 1 and _la(m, u, "gdrive")       # a VM ainda lê do Drive
    assert m.na_vm() == {"adotadas": 1, "movidas": 1}
    assert m.status(u) == {"gdrive": "movida", "hd2": "ok"}
    m.indices_novos()
    assert N.apagar(m.con, m.rc, fim, "c")["apagados"] == 1
    assert not _la(m, u, "gdrive") and _la(m, u, "hd2") and N.pendentes() == []


def test_indice_velho_ou_ausente_nao_apaga(m, tmp_path):
    u, fim = m.guardar("a.pdf", "sei_pdf", ("gdrive",)), time.time() + 60
    N.copiar(m.con, m.rc, fim, "c")
    m.na_vm()
    m.indices_novos()
    os.utime(tmp_path / "outros" / "vm2.db", (time.time() - 9999,) * 2)
    assert N.apagar(m.con, m.rc, fim, "c")["apagados"] == 0
    (tmp_path / "outros" / "vm2.db").unlink()
    assert N.apagar(m.con, m.rc, fim, "c")["apagados"] == 0 and _la(m, u, "gdrive")


def test_insubstituivel_guarda_uma_copia_fora_e_backup_nao_se_mexe(m):
    dois, um = m.guardar("dois.zip", "trabalho", ("gdrive", "b2")), m.guardar("um.zip", "trabalho", ("gdrive",))
    bkp = m.guardar("b.gz", "backup_db", ("gdrive", "b2"))
    N.copiar(m.con, m.rc, time.time() + 60, "c")
    m.na_vm()
    assert m.status(dois) == {"gdrive": "movida", "b2": "ok", "hd2": "ok"}
    assert m.status(um) == {"gdrive": "ok", "hd2": "ok"}
    assert m.status(bkp) == {"gdrive": "ok", "b2": "ok"} and not _la(m, bkp, "hd2")


def test_copia_estragada_nao_conta_e_o_hd2_estragado_segura_a_nuvem(m):
    u, fim = m.guardar("a.pdf", "sei_pdf", ("gdrive",)), time.time() + 60
    m.rc.corromper = {"hd2"}
    assert N.copiar(m.con, m.rc, fim, "c")["copiados"] == 0
    assert N.copiar(m.con, m.rc, fim, "c")["outro_no_lugar"] == 1                          # nunca grava por cima
    m.rc._p(A.url("hd2", u.chave)).unlink()
    m.rc.corromper = set()
    assert N.copiar(m.con, m.rc, fim, "c")["copiados"] == 1
    m.na_vm()
    m.indices_novos()
    m.rc._p(A.url("hd2", u.chave)).write_bytes(b"x")
    r = N.apagar(m.con, m.rc, fim, "c")
    assert r["apagados"] == 0 and r["falhas"] and _la(m, u, "gdrive")


def test_fora_do_itcampo_nao_roda(monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "vm1")
    assert N.main(["--aplicar"]) == 2
