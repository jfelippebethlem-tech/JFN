# -*- coding: utf-8 -*-
"""31/12/2026: pacote guardado que nenhum índice conhece vira pacote do índice, e o conteúdo dele volta a ser achado. Nada sai do lugar."""
import io
import os
import sqlite3
import tarfile
import time

import pytest

from compliance_agent import adotar_soltos as S
from compliance_agent import armazenamento as A
from compliance_agent import nuvens_para_hd2 as N
from tests.test_nuvens_para_hd2 import m  # noqa: F401  (o it-campo de teste, com os índices das VMs)

LOTE = "frio/itcampo/JFN-worker/data/sei_cache__lote_aa11__0123456789ab.tar"
QUAR = "frio/vm2/arquivo_frio/vm2_quarentena/integras-20261118__0123456789ab.tar"
PROC = "070002/019482/2026"


def _tar(p, nome="integra_070002_019482_2026/000.pdf", dado=b"conteudo", velho=True):
    p.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(p, "w") as t:
        i = tarfile.TarInfo(nome)
        i.size = len(dado)
        t.addfile(i, io.BytesIO(dado))
    if velho:
        os.utime(p, (time.time() - 9 * 86400,) * 2)
    return p


@pytest.fixture
def solto(m, monkeypatch):  # noqa: F811
    monkeypatch.setattr(A, "_no_disco_local", lambda u: p if u.startswith("hd2:") and (p := m.rc._p(u)).is_file() else None)
    vm1 = sqlite3.connect(A.dir_indices_outros() / "vm1.db")

    def marcar(remoto, rel, md5=None, nbytes=0):
        vm1.execute("INSERT INTO externos VALUES(?,?,?,?,?,?,?,?)",
                    (f"orfao:{remoto}", rel, f"{remoto}:{rel}", "md5" if md5 else None, md5, nbytes, "", "orfao"))
        vm1.commit()
    m.marcar = marcar
    yield m
    vm1.close()


def _fim():
    return time.time() + 60


def test_pacote_solto_do_hd2_entra_no_indice_com_o_conteudo(solto):
    p = _tar(solto.rc._p("hd2:" + LOTE))
    antes = p.read_bytes()
    solto.marcar("hd2", LOTE, nbytes=len(antes))
    assert S.adotar(solto.con, _fim(), "c")["adotados"] == 1
    r = solto.con.execute("SELECT * FROM membros WHERE processo=?", (PROC,)).fetchone()
    assert r["caminho"] == "/home/iterj/JFN-worker/data/sei_cache/integra_070002_019482_2026/000.pdf"
    u = solto.con.execute("SELECT * FROM unidades").fetchone()
    assert (u["chave"], u["tipo"], u["classe"]) == (LOTE.removeprefix("frio/"), "pacote", "sei_pdf")
    assert u["md5"] == A.hashes(p)[0] and u["criado_em"][:10] == time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime))
    assert solto.con.execute("SELECT destino, status FROM copias").fetchall()[0][:] == ("hd2", "ok")
    assert p.read_bytes() == antes                                      # nada muda no disco
    assert S.adotar(solto.con, _fim(), "c")["adotados"] == 0            # e a segunda passada não repete
    assert [x.read_bytes() for x in A.guardados_do_processo(PROC, rc=solto.rc)] == [b"conteudo"]


def test_solto_da_nuvem_vai_ao_hd2_pela_rotina_e_so_entao_e_lido(solto):
    p = _tar(solto.rc._p("gdrive:" + QUAR))
    solto.marcar("gdrive", QUAR, A.hashes(p)[0], p.stat().st_size)
    assert S.adotar(solto.con, _fim(), "c") == {"adotados": 0, "a_trazer": 1, "ficam": {}}
    assert [x["url"] for x in N.pendentes()] == ["gdrive:" + QUAR]
    N.copiar(solto.con, solto.rc, _fim(), "c")
    N.adotar(solto.con, "c")
    assert S.adotar(solto.con, _fim(), "c")["adotados"] == 1
    assert solto.con.execute("SELECT count(*) FROM membros WHERE processo=?", (PROC,)).fetchone()[0] == 1
    assert p.exists()                                                   # tirar da nuvem continua com quem tem a prova


def test_o_que_pode_ser_do_dono_o_recente_e_o_estragado_ficam(solto):
    alheio = _tar(solto.rc._p("hd2:minhas_coisas/a.tar"))
    novo = _tar(solto.rc._p("hd2:" + LOTE), velho=False)
    ruim = solto.rc._p("hd2:" + QUAR)
    ruim.parent.mkdir(parents=True)
    ruim.write_bytes(b"nao sou tar" * 200)
    os.utime(ruim, (1, 1))
    for rel in ("minhas_coisas/a.tar", LOTE, QUAR):
        solto.marcar("hd2", rel)
    r = S.adotar(solto.con, _fim(), "c")
    assert r["adotados"] == 0 and r["ficam"] == {"fora de frio/": 1, "recente": 1, "ilegivel": 1}
    assert solto.con.execute("SELECT count(*) FROM unidades").fetchone()[0] == 0
    assert alheio.exists() and novo.exists() and ruim.exists()


def test_avulso_entra_como_arquivo(solto):
    rel = "frio/vm2/JFN-worker/data/sei_cache/integra_510001_000850_2025/258.pdf"
    p = solto.rc._p("hd2:" + rel)
    p.parent.mkdir(parents=True)
    p.write_bytes(b"%PDF pagina")
    os.utime(p, (1, 1))
    solto.marcar("hd2", rel)
    assert S.adotar(solto.con, _fim(), "c")["adotados"] == 1
    r = solto.con.execute("SELECT * FROM membros").fetchone()
    assert (r["processo"], r["nome"], r["caminho"]) == ("510001/000850/2025", "", "/home/ubuntu/" + rel.split("/", 2)[2])


def test_backup_e_envio_pela_metade_ficam_como_estao(solto):
    rels = ("frio/vm1/JFN/data/backups/compliance-20261221-050307.db.gz.age", LOTE + ".b518f4a1.partial")
    for rel in rels:
        _tar(solto.rc._p("hd2:" + rel))
        solto.marcar("hd2", rel)
    assert S.adotar(solto.con, _fim(), "c") == {"adotados": 0, "a_trazer": 0, "ficam": {"nao e captura do SEI": 2}}
