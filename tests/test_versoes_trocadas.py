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


def test_documento_feito_no_sei_nao_divide_arquivo_nem_com_titulo_igual():
    t = "Despacho de Encaminhamento de Processo"
    linhas = [(P, "a", "sei:121723678", f"{t} 121723678", "2026-12-18"), (P, "a", "sei:121046379", f"{t} 121046379", "2026-12-23")]
    assert VT.trocadas(linhas) == [(P, "sei:121046379", "a", "sei:121723678")]


def test_o_mesmo_documento_com_numero_cortado_no_cadastro_nao_e_troca():
    t = "Ordem Bancária - OB Orçamentária - 2026OB01426 - R$ 80.310,93 - "
    for d, tit in (("sei:1488942", f"{t}3º Trimestre (JUL, AGO E SET) 2026 - 11 PARCELA (1488942"), ("pos:4", f"{t}3º Trimestre")):
        assert VT.trocadas([(P, "a", d, tit, "2026-12-20"), (P, "a", "sei:148894282", f"{t}(148894282)", "2026-12-25")]) == []
    # número que começa igual, papel diferente: continua sendo troca
    assert VT.trocadas([(P, "a", "sei:1488942", "Nota Fiscal (1488942)", "2026-12-20"),
                        (P, "a", "sei:148894282", "Ofício (148894282)", "2026-12-25")])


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
    alvo = VT.trocadas(con.execute(VT._SQL, (VT._RETOMADA_CONSERTADA,)).fetchall())
    assert {(d, dono) for _, d, _, dono in alvo} == {("sei:2222222", "sei:1111111"), ("sei:3333333", "sei:1111111")}
    assert VT.separar(con, alvo) == [P]                                   # só o 2222222 ficou sem versão
    assert con.execute("SELECT doc_id, sha256 FROM versoes ORDER BY 1").fetchall() == [("sei:1111111", "a"),
                                                                                       ("sei:3333333", "c")]
    assert con.execute("SELECT linha->>'titulo' FROM versoes_trocadas ORDER BY doc_id").fetchall() == [
        ("Ordem Bancária (2222222)",), ("Nota (3333333)",)]
    _versao(con, "sei:2222222", "a", "Ordem Bancária (2222222)", "2026-12-25 10:00:00", "e3:3")   # baixado de novo: é dele
    assert VT.trocadas(con.execute(VT._SQL, (VT._RETOMADA_CONSERTADA,)).fetchall()) == []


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
    VT.separar(con, VT.trocadas(con.execute(VT._SQL, (VT._RETOMADA_CONSERTADA,)).fetchall()))
    assert con.execute("SELECT doc_id FROM recaptura_pedida").fetchall() == [("sei:2222222",)]
    assert VT.separar_textos(con) == 1 and VT.separar_textos(con) == 0
    assert con.execute("SELECT doc_id, sha256 FROM versoes ORDER BY 1, 2").fetchall() == [("sei:1111111", "a"), ("sei:1111111", "ta")]
    assert con.execute("SELECT count(*) FROM versoes_trocadas").fetchone()[0] == 2


@precisa_pg
def test_o_que_a_retomada_devolveu_antes_do_conserto_sai_de_novo(pg):  # noqa: F811
    con, _ = pg
    for a in ("e3:1", "e3:2"):
        con.execute("INSERT INTO aquisicao(id, fonte, no) VALUES (%s, 'sei:e3', 'vm3')", (a,))
    _versao(con, "sei:1111111", "a", "Checklist 1111111", "2026-12-18 10:00:00", "e3:1")
    _versao(con, "sei:2222222", "a", "Ordem Bancária (2222222)", "2026-12-21 10:00:00", "e3:2")
    ler = lambda: VT.trocadas(con.execute(VT._SQL, (VT._RETOMADA_CONSERTADA,)).fetchall())  # noqa: E731
    VT.separar(con, ler())
    _versao(con, "sei:2222222", "a", "Ordem Bancária (2222222)", "2026-12-23 22:01:00", "e3:2")   # o arquivo velho voltou
    assert VT.separar(con, ler()) == [P] and ler() == []
