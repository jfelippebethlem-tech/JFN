# -*- coding: utf-8 -*-
"""28/12/2026, dono: «quando o it campo voltar, tem que esvaziar o drive e jogar tudo do sistema no hd2 também automaticamente»."""
import os
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from compliance_agent import armazenamento as A
from compliance_agent import nuvens_para_hd2 as N
from tests.test_armazenamento_zelador import NuvemFalsa


class Nuvem(NuvemFalsa):
    lotes, estragar, sem = (), False, ()      # o que foi baixado; se a descida estraga; nuvens que a máquina não tem

    def _run(self, args, timeout=None):
        if args[0] == "listremotes":
            return subprocess.CompletedProcess(args, 0, "".join(f"{n}:\n" for n in A.DESTINOS if n not in self.sem), "")
        return super()._run(args, timeout)

    def copiar_lote(self, origem, destino, itens, extra=()):
        self.lotes = [*self.lotes, *((origem, rel) for rel, _ in itens)]
        for rel, _ in itens:
            p = self._p(f"{destino}/{rel}")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(self._p(f"{origem}/{rel}").read_bytes() + (b"X" if self.estragar else b""))
        return True, ""

    def apagar_lote(self, base, rels, extra=()):
        self.apagou = [*getattr(self, "apagou", []), list(rels)]
        for rel in rels:
            self._p(f"{base}/{rel}").unlink(missing_ok=True)
        return True, ""


def _copia_inteira(db):
    """A cópia do índice de outra máquina chega sem diário ao lado, e é lida assim (`A._abrir_copia`)."""
    c = A.conectar(db)
    c.execute("PRAGMA journal_mode=DELETE")
    return c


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
    con, vm = A.conectar(), _copia_inteira(outros / "vm3.db")
    for v in ("vm1", "vm2"):
        _copia_inteira(outros / f"{v}.db").close()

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
        vm.execute("PRAGMA journal_mode=DELETE")     # quem abre o próprio índice religa o diário; a cópia que viaja vai sem ele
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
    m.rc.estragar = True
    r = N.copiar(m.con, m.rc, fim, "c")
    assert r["copiados"] == 0 and r["recusas"] and not _la(m, u, "hd2")
    m.rc.estragar = False
    no_hd2 = m.rc._p(A.url("hd2", u.chave))
    no_hd2.parent.mkdir(parents=True, exist_ok=True)
    no_hd2.write_bytes(b"outro")
    assert N.copiar(m.con, m.rc, fim, "c")["outro_no_lugar"] == 1 and no_hd2.read_bytes() == b"outro"      # nunca grava por cima
    no_hd2.unlink()
    assert N.copiar(m.con, m.rc, fim, "c")["copiados"] == 1
    assert [p.name for p in no_hd2.parent.iterdir()] == [no_hd2.name]                       # nenhum pedaço fica
    m.na_vm()
    m.indices_novos()
    no_hd2.write_bytes(b"x")
    r = N.apagar(m.con, m.rc, fim, "c")
    assert r["apagados"] == 0 and r["falhas"] and _la(m, u, "gdrive")


def test_gravacao_estragada_no_hd2_nao_conta(m, monkeypatch):
    u, fim = m.guardar("a.pdf", "sei_pdf", ("gdrive",)), time.time() + 60
    monkeypatch.setattr(N.shutil, "copyfileobj", lambda de, para, n: para.write(b"x" * 3000))
    assert N.copiar(m.con, m.rc, fim, "c")["copiados"] == 0 and not _la(m, u, "hd2") and _la(m, u, "gdrive")


def test_o_grande_e_lido_uma_vez_so_no_hd2_e_o_md5_em_paralelo_e_o_mesmo(m, tmp_path, monkeypatch):
    """28/12/2026: cada arquivo era lido 2 vezes no HD2 (rclone e nós), um pedido por vez: 3,5 GB em 48 min."""
    monkeypatch.setattr(N, "PEQUENO", 1000)
    monkeypatch.setattr(N, "BLOCO", 700)
    for n in (0, 999, 1001, 5600, 5601, 12345):
        p = tmp_path / "x.bin"
        p.write_bytes(os.urandom(n))
        assert N._md5(p) == A.hashes(p)[0]
    lidos, de_verdade = [], N._md5
    monkeypatch.setattr(N, "_md5", lambda p: lidos.append(p) or de_verdade(p))
    m.guardar("a.pdf", "sei_pdf", ("gdrive",))
    assert N.copiar(m.con, m.rc, time.time() + 60, "c")["copiados"] == 1
    assert len([p for p in lidos if "/hd2/" in str(p)]) == 1


def test_o_mesmo_arquivo_em_duas_nuvens_desce_uma_vez_e_nuvem_que_a_maquina_nao_tem_fica(m):
    u, v = m.guardar("a.pdf", "sei_pdf", ("gdrive", "b2")), m.guardar("b.pdf", "sei_pdf", ("gdrive", "mega"))
    m.rc.sem = ("mega",)
    assert N.copiar(m.con, m.rc, time.time() + 60, "c")["copiados"] == 2
    assert sorted(m.rc.lotes) == sorted(("gdrive:frio", x.chave) for x in (u, v))
    m.na_vm()
    assert m.status(u) == {"gdrive": "movida", "b2": "movida", "hd2": "ok"}
    assert m.status(v) == {"gdrive": "movida", "mega": "ok", "hd2": "ok"}


def test_o_que_ja_estava_nos_dois_lugares_tambem_sai_da_nuvem_sem_baixar(m):
    u = m.guardar("a.pdf", "sei_pdf", ("gdrive", "hd2"))
    assert N.copiar(m.con, m.rc, time.time() + 60, "c")["copiados"] == 1 and not m.rc.lotes
    assert m.na_vm()["movidas"] == 1 and m.status(u) == {"gdrive": "movida", "hd2": "ok"}


def test_apaga_em_lote(m):
    us, fim = [m.guardar(f"{i}.pdf", "sei_pdf", ("gdrive",)) for i in range(5)], time.time() + 60
    N.copiar(m.con, m.rc, fim, "c")
    m.na_vm()
    m.indices_novos()
    assert N.apagar(m.con, m.rc, fim, "c")["apagados"] == 5
    assert len(m.rc.apagou) == 1 and not any(_la(m, u, "gdrive") for u in us)


def test_a_vm_adota_pelo_arquivo_pequeno_sem_esperar_o_indice_inteiro(m, tmp_path, monkeypatch):
    """O índice do it-campo (2,6 GB) só era buscado de 6 em 6 h; a lista do que mudou vai à parte, a cada rodada."""
    u, fim = m.guardar("a.pdf", "sei_pdf", ("gdrive",)), time.time() + 60
    N.copiar(m.con, m.rc, fim, "c")
    assert N.publicar_mudancas(m.con, m.rc) == "ok"
    N._arquivo_mudancas().unlink()
    assert not N.buscar_mudancas(m.rc)                                                      # no it-campo não há o que buscar
    monkeypatch.setenv("JFN_MAQUINA", "vm3")
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "outros" / "vm3.db")
    assert N.buscar_mudancas(m.rc)
    assert N.adotar(m.vm) == {"adotadas": 1, "movidas": 1}
    N.marcar_visto()
    monkeypatch.setattr(m.rc, "baixar", lambda *a, **k: (True, ""))                         # a lista não mudou
    assert not N.buscar_mudancas(m.rc)
    assert m.status(u) == {"gdrive": "movida", "hd2": "ok"}


@pytest.mark.skipif(not Path(A._binario_rclone()).exists(), reason="sem rclone")
def test_apagar_lote_do_rclone_de_verdade_so_tira_os_da_lista(tmp_path, monkeypatch):
    base = tmp_path / "nuvem" / "frio"
    (base / "vm1").mkdir(parents=True)
    nomes = ["vm1/a [1].pdf", "vm1/b*.pdf", "vm1/bc.pdf", "vm1/# c.pdf"]
    for n in nomes:
        (base / n).write_text(n)
    monkeypatch.setenv("RCLONE_CONFIG_GDRIVE_TYPE", "alias")
    monkeypatch.setenv("RCLONE_CONFIG_GDRIVE_REMOTE", str(tmp_path / "nuvem"))
    monkeypatch.setenv("RCLONE_CONFIG", str(tmp_path / "vazio.conf"))
    monkeypatch.setattr(A, "_tmp_base", lambda: str(tmp_path))
    rc = A.Rclone(orcamento=None)
    assert not rc.apagar_lote("gdrive:frio", [])[0] and len(list((base / "vm1").iterdir())) == 4
    ok, err = rc.apagar_lote("gdrive:frio", ["vm1/a [1].pdf", "vm1/b*.pdf", "vm1/# c.pdf", "vm1/nao-existe.pdf"], N.RITMO)
    assert ok, err
    assert [p.name for p in (base / "vm1").iterdir()] == ["bc.pdf"]


def test_a_rotina_volta_logo_que_termina():
    """28/12/2026: de hora em hora, o horário que caía com a rodada viva era pulado, e ela trabalhava 45 min a cada 2 h."""
    r = yaml.safe_load((Path(A.__file__).parents[1] / "config" / "fluxo.yaml").read_text())["rotinas"]["nuvens_para_hd2"]
    assert r["agenda"] == [{"cron": "*/10 * * * *"}] and r["prioridade"] < 60


def test_fora_do_itcampo_nao_roda(monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "vm1")
    assert N.main(["--aplicar"]) == 2


def test_vm_com_disco_folgado_exporta_o_indice_uma_vez_quando_o_itcampo_espera(m, tmp_path, monkeypatch):
    """Sem isto a VM que não tem o que adotar não manda índice novo, e o it-campo não apaga nem o que é dele."""
    from tools.zelador import zelador as Z
    m.con.execute("INSERT INTO externos VALUES(?,?,?,?,?,?,?,?)", (N.ORIGEM, "gdrive:frio/itcampo/z.pdf", "hd2:frio/itcampo/z.pdf",
                                                                 "md5", "0" * 32, 1, A.agora(), "copiado"))
    N.publicar_mudancas(m.con, m.rc)
    lista = N._arquivo_mudancas()
    monkeypatch.setattr(m.rc, "baixar", lambda *a, **k: (lista.exists(), ""))
    exportou = []
    for alvo, nome, v in ((Z, "disco_pct", lambda _: 10.0), (Z, "refrescar_indice", lambda: "ok"), (A, "indices_velhos", lambda *a: False),
                          (A, "Rclone", lambda: m.rc), (A, "maquina", lambda: "vm3"),
                          (A, "exportar_indice", lambda *a: exportou.append(1) or {"gdrive": "ok"})):
        monkeypatch.setattr(alvo, nome, v)
    for _ in range(2):
        assert Z.main(["--perfil", "vm3", "--aplicar", "--se-precisar", "60"]) == 0
    assert exportou == [1]
