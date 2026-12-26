"""prazo_edital_pncp — prazo do edital abaixo do art. 55 da Lei 14.133 (26/12/2026)."""
import sqlite3

from compliance_agent import prazo_edital_pncp as M

L14, L13 = "Lei 14.133/2021, Art. 28, I", "Lei 13.303/2016, Art. 32, IV"


def _con(*linhas, avisos=()):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE pncp_certame_datas(certame, estado, processo, modalidade_id, situacao, unidade, objeto, data_publicacao, "
                "data_abertura, data_encerramento, valor_estimado, amparo_legal)")
    for i, (obj, pub, ab, enc, lei) in enumerate(linhas):
        con.execute("INSERT INTO pncp_certame_datas VALUES (?,'ok','SEI-260007/000300/2025',6,'Divulgada no PNCP','HUPE',?,?,?,?,1000,?)",
                    (f"c{i}", obj, pub, ab, enc, lei))
    con.execute("CREATE TABLE publicacoes_doerj(id INTEGER PRIMARY KEY, data_publicacao, texto)")
    con.execute("CREATE VIRTUAL TABLE fts_doerj USING fts5(texto, content=publicacoes_doerj, content_rowid=id)")
    for d in avisos:
        con.execute("INSERT INTO publicacoes_doerj(data_publicacao, texto) VALUES (?, 'AVISO Processo SEI-260007/000300/2025')", (d,))
    con.execute("INSERT INTO fts_doerj(fts_doerj) VALUES ('rebuild')")
    return con


def test_controle_positivo_compra_com_sete_dias_uteis():
    """260006/020888/2024: PNCP e Diário em 07/03/2025, encerramento em 18/03/2025: sete dias úteis, o mínimo é oito."""
    r = M.apurar(_con(("Aquisição de reagentes", "2025-03-07T10:00", "2025-03-07T11:00", "2025-03-18T10:00", L14), avisos=["2025-03-07"]))
    assert [(a["dias_uteis"], a["minimo"], a["nivel"]) for a in r["achados"]] == [(7, 8, "forte")]


def test_controle_negativo_oito_dias_e_feriado():
    con = _con(("Aquisição de reagentes", "2025-03-07", "2025-03-07", "2025-03-19", L14))
    assert M.apurar(con)["achados"] == []
    # 21/04 e 23/04 não são úteis: 14/04 a 28/04 tem sete dias úteis (18/04 é Sexta-feira Santa)
    con = _con(("Aquisição de reagentes", "2025-04-14", "2025-04-14", "2025-04-28", L14))
    assert M.apurar(con)["achados"][0]["dias_uteis"] == 7


def test_aviso_no_diario_antes_do_pncp_fica_a_conferir():
    """260007/000300/2025: Diário em 07/03, PNCP em 11/03, encerramento em 19/03: oito dias do Diário, seis do PNCP."""
    a, = M.apurar(_con(("Aquisição de luvas", "2025-03-11", "2025-03-11", "2025-03-19", L14), avisos=["2025-03-07"]))["achados"]
    assert (a["dias_uteis"], a["dias_uteis_diario"], a["nivel"]) == (6, 8, "a_conferir")


def test_servico_pede_dez_dias_e_estatal_tem_prazo_proprio():
    nove = ("2025-03-07", "2025-03-07", "2025-03-20")
    assert M.apurar(_con(("Prestação de serviços de limpeza", *nove, L14)))["achados"][0]["minimo"] == 10
    assert M.apurar(_con(("Aquisição de papel", *nove, L14)))["achados"] == []
    cinco = ("2025-03-07", "2025-03-07", "2025-03-14")
    assert M.apurar(_con(("Aquisição de papel", *cinco, L13)))["achados"] == []
    assert M.apurar(_con(("Prestação de serviços de limpeza", *cinco, L13)))["achados"][0]["minimo"] == 15


def test_publicado_depois_da_abertura_e_tardia_e_data_provisoria_sai():
    a, = M.apurar(_con(("Aquisição de mobília", "2026-08-17", "2026-05-21", "2026-06-03", L14)))["achados"]
    assert a["nivel"] == "tardia"
    assert M.apurar(_con(("Aquisição de mobília", "2024-06-11", "2024-06-11", "2024-06-11", L14)))["achados"] == []
