# -*- coding: utf-8 -*-
"""28/12/2026: cada máquina lia uma cópia velha do índice das outras, e documento guardado «não existia»."""
import sqlite3
from contextlib import nullcontext

import pytest

from compliance_agent import armazenamento as A
from compliance_agent import indice_central as I
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura

P, CHAVE = "070002/021988/2025", "vm3/lote.tar"


def _indice(p, maquina="vm3", n=2):
    con = A.conectar(p)
    con.execute("INSERT INTO unidades(chave, maquina, tipo, natureza, processo, bytes, md5, criado_em) "
                "VALUES (?,?,'pacote','reobtivel',?,10,'aa','2026-12-28')", (CHAVE, maquina, P))
    con.executemany("INSERT INTO membros VALUES(?,?,?,?,?,?,?,NULL,NULL)",
                    [(maquina, f"/x/integra_070002_021988_2025/{i:03d}.pdf", CHAVE, f"{i:03d}.pdf", 5, f"m{i}", P) for i in range(n)])
    con.execute("INSERT INTO copias(chave, destino, url, status) VALUES (?, 'hd2', 'hd2:frio/lote.tar', 'ok')", (CHAVE,))
    con.commit()
    return con


def _anotadas(con):
    return {r[0] for r in con.execute("SELECT chave FROM a_publicar")}


def test_gatilhos_anotam_so_o_que_muda_para_as_outras(tmp_path):
    con = _indice(tmp_path / "i.db")
    I.preparar(con)
    assert _anotadas(con) == {CHAVE}                                              # primeira carga: tudo
    con.execute("DELETE FROM a_publicar")
    I.preparar(con)
    assert not _anotadas(con)                                                     # só uma vez
    con.execute("UPDATE copias SET conferido_em = 'hoje'")
    con.execute("UPDATE membros SET local_apagado_em = 'hoje'")
    assert not _anotadas(con)
    con.execute("UPDATE copias SET status = 'sumida'")
    assert _anotadas(con) == {CHAVE}


class _PGFalso:
    """Só o que `publicar` usa; `cai` simula o banco caindo no meio do envio."""
    def __init__(self, cai=False):
        self.cai, self.sql = cai, []

    def transaction(self):
        return nullcontext()

    def execute(self, sql, par=()):
        if self.cai:
            raise OSError("banco caiu")
        self.sql.append(sql)

    def cursor(self):
        return nullcontext(self)

    def copy(self, sql):
        return nullcontext(self)

    def write_row(self, r):
        self.sql.append(r)


def test_queda_do_banco_nao_perde_a_anotacao(tmp_path):
    con = _indice(tmp_path / "i.db")
    with pytest.raises(OSError):
        I.publicar(con, "vm3", pg=_PGFalso(cai=True))
    assert _anotadas(con) == {CHAVE} and not con.in_transaction
    assert I.publicar(con, "vm3", pg=_PGFalso()) == {"publicadas": 1, "faltam": 0}


def test_lote_para_no_limite_de_membros(tmp_path, monkeypatch):
    con = _indice(tmp_path / "i.db")
    monkeypatch.setattr(I, "MEMBROS_POR_LOTE", 3)
    con.execute("INSERT INTO membros SELECT maquina, caminho, 'k2', nome, bytes, md5, processo, cnpj, NULL FROM membros")
    assert I._que_cabem(con, [CHAVE, "k2"]) == [CHAVE] and I._que_cabem(con, ["k2"]) == ["k2"]


def test_sem_banco_valem_as_copias_e_a_limpeza_segue(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_INDICE_CENTRAL", "1")
    monkeypatch.setattr(I, "_pg", lambda: (_ for _ in ()).throw(RuntimeError("sem DSN")))
    assert I.recorte("itcampo", [P]) is None
    I.publicar_ja(_indice(tmp_path / "i.db"), "vm3", CHAVE)                       # não levanta
    monkeypatch.delenv("JFN_INDICE_CENTRAL")
    assert A.indices_para([P]) == A.bancos()


@precisa_pg
def test_o_que_uma_maquina_guarda_a_outra_acha_na_hora(pg, tmp_path):  # noqa: F811
    con, _ = pg
    vm3 = _indice(tmp_path / "vm3.db")
    assert I.publicar(vm3, "vm3", pg=con)["publicadas"] == 1
    assert I.recorte("itcampo", [P], pg=con) is None                              # faltam máquinas: valem as cópias
    for m in ("vm1", "vm2", "itcampo"):
        con.execute("INSERT INTO guardado_unidades VALUES (%s, %s, '{}', '[]')", (m, I.COMPLETO))
    for pedido in ({"processos": [P]}, {"chaves": [CHAVE]}, {"md5s": ["m0"]}):
        c = sqlite3.connect(I.recorte("itcampo", pg=con, **pedido))
        assert c.execute("SELECT u.md5, k.url, m.nome FROM membros m JOIN unidades u USING(chave) JOIN copias k USING(chave) "
                         "ORDER BY m.nome").fetchone() == ("aa", "hd2:frio/lote.tar", "000.pdf")
    vazio = sqlite3.connect(I.recorte("vm3", [P], pg=con))
    assert vazio.execute("SELECT count(*) FROM membros").fetchone() == (0,)        # o próprio já está no índice local
    vm3.execute("DELETE FROM membros WHERE nome = '001.pdf'")
    I.publicar(vm3, "vm3", pg=con)
    assert con.execute("SELECT count(*) FROM guardado_membros").fetchone()[0] == 1



@precisa_pg
def test_o_recorte_descartavel_nao_espera_o_disco(pg, tmp_path, monkeypatch):  # noqa: F811
    """1º/01/2027, it-campo: cada CREATE confirmava no disco, de 0,07 a 5,1 s por recorte e três recortes por documento."""
    con, dito, abrir = pg[0] if isinstance(pg, tuple) else pg, [], sqlite3.connect

    def rastreado(*a, **k):
        c = abrir(*a, **k)
        c.set_trace_callback(dito.append)
        return c
    for m in set(I.MAQUINAS) - {"itcampo"}:
        con.execute("INSERT INTO guardado_unidades(maquina, chave, unidade, copias) VALUES (%s, %s, '{}', '[]')", (m, I.COMPLETO))
    monkeypatch.setattr(I.sqlite3, "connect", rastreado)
    assert I.recorte("itcampo", [P], pg=con)
    assert dito[0] == "PRAGMA synchronous = OFF" and any("CREATE" in x.upper() for x in dito)
