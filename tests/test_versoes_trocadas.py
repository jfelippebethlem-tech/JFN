# -*- coding: utf-8 -*-
"""Arquivo de um documento gravado como conteúdo de outro (23/12/2026: 2.636 ligações em 106 processos)."""
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura
from tools import versoes_trocadas as VT

P = "070002/005877/2024"


def test_dono_e_quem_teve_o_arquivo_primeiro():
    linhas = [(P, "a", "sei:144769912", "Despacho de Autorização (144769912)", "2026-12-18 12:55"),
              (P, "a", "sei:140896464", "Ordem Bancária (140896464)", "2026-12-21 06:13")]
    assert VT.trocadas(linhas) == [(P, "sei:140896464", "a", "sei:144769912")]


def test_mesmo_papel_juntado_duas_vezes_fica():
    linhas = [(P, "a", "sei:142677613", "Declaração (142677613)", "2026-12-18"),
              (P, "a", "sei:149337375", "Declaração (149337375)", "2026-12-19")]
    assert VT.trocadas(linhas) == []
    assert VT.trocadas([(P, "a", "sei:1", "Nota 1234567", "2026-12-18"), (P, "a", "sei:2", "Ofício", "2026-12-18")]) == []


def _versao(con, doc, sha, titulo, vista, aq):
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, titulo, aquisicao_id) "
                "VALUES (%s,%s,%s,0,'sei:e3',%s,'binario',%s,%s)", (P, doc, sha, vista, titulo, aq))


@precisa_pg
def test_separa_sem_apagar_e_nao_refaz_o_que_voltou(pg):  # noqa: F811
    con, _ = pg
    for a in ("e3:1", "e3:2", "e3:3"):
        con.execute("INSERT INTO aquisicao(id, fonte, no) VALUES (%s, 'sei:e3', 'vm3')", (a,))
    _versao(con, "sei:1111111", "a", "Checklist 1111111", "2026-12-18 10:00:00", "e3:1")
    _versao(con, "sei:2222222", "a", "Ordem Bancária (2222222)", "2026-12-21 10:00:00", "e3:2")   # sem versão própria
    _versao(con, "sei:3333333", "c", "Nota (3333333)", "2026-12-18 10:00:00", "e3:1")
    _versao(con, "sei:3333333", "a", "Nota (3333333)", "2026-12-21 10:00:00", "e3:2")             # tem a sua, certa
    alvo = VT.trocadas(con.execute(VT._SQL).fetchall())
    assert {(d, dono) for _, d, _, dono in alvo} == {("sei:2222222", "sei:1111111"), ("sei:3333333", "sei:1111111")}
    assert VT.separar(con, alvo) == [P]                                   # só o 2222222 ficou sem versão
    assert con.execute("SELECT doc_id, sha256 FROM versoes ORDER BY 1").fetchall() == [("sei:1111111", "a"),
                                                                                       ("sei:3333333", "c")]
    assert con.execute("SELECT linha->>'titulo' FROM versoes_trocadas ORDER BY doc_id").fetchall() == [
        ("Ordem Bancária (2222222)",), ("Nota (3333333)",)]
    _versao(con, "sei:2222222", "a", "Ordem Bancária (2222222)", "2026-12-23 10:00:00", "e3:3")   # baixado de novo: é dele
    assert VT.trocadas(con.execute(VT._SQL).fetchall()) == []


@precisa_pg
def test_texto_do_arquivo_errado_sai_e_o_documento_sem_arquivo_pede_recaptura(pg):  # noqa: F811
    con, _ = pg
    for a in ("e3:1", "e3:2"):
        con.execute("INSERT INTO aquisicao(id, fonte, no) VALUES (%s, 'sei:e3', 'vm3')", (a,))
    _versao(con, "sei:1111111", "a", "Checklist 1111111", "2026-12-18 10:00:00", "e3:1")
    _versao(con, "sei:2222222", "a", "Ordem Bancária (2222222)", "2026-12-21 10:00:00", "e3:2")
    for d, ent, sai in (("sei:1111111", "a", "ta"), ("sei:2222222", "a", "ta")):
        con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, motor, versao_motor, parametros) "
                    "VALUES (%s,%s,'texto_nativo',%s,%s,'m','1','{}')", (P, d, ent, sai))
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) "
                    "VALUES (%s,%s,%s,9,'sei:e4','2026-12-21 11:00:00','texto')", (P, d, sai))
    VT.separar(con, VT.trocadas(con.execute(VT._SQL).fetchall()))
    assert con.execute("SELECT doc_id FROM recaptura_pedida").fetchall() == [("sei:2222222",)]
    assert VT.separar_textos(con) == 1 and VT.separar_textos(con) == 0
    assert con.execute("SELECT doc_id, sha256 FROM versoes ORDER BY 1, 2").fetchall() == [("sei:1111111", "a"), ("sei:1111111", "ta")]
    assert con.execute("SELECT count(*) FROM versoes_trocadas").fetchone()[0] == 2
