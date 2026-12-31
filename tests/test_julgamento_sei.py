# -*- coding: utf-8 -*-
"""Julgamento tirado dos autos: a tela do SIGA manda, a certidão da empresa não vira licitante (25/12/2026)."""
import sqlite3

from compliance_agent.editais import julgamento_sei as J
from compliance_agent.editais.db import init_schema, salvar_julgamento
from tests.test_sessao_siga import LOTE, VENC

SEFAZ = "Inscrição Estadual Situação Habilitada 03.939.237/0001-20 AVN NILO PECANHA DUQUE DE CAXIAS RJ"
BANCO = ("Consulta de preços. Critério de Julgamento: Menor preço. Julgamento das propostas. Preço do Fornecedor Vencedor R$ 64,35 "
         "CNPJ: 18.385.088/0001-72")
ATA = "Ata de julgamento do pregão 7/2025.\n\nA empresa BETA, CNPJ 22.222.222/0001-22, foi inabilitada por ausência de balanço patrimonial."


def test_documento_da_empresa_e_banco_de_precos_nao_sao_julgamento():
    assert J.julgar([("1", "Documento de Habilitação ONYX (1)", SEFAZ), ("2", "Consulta Banco de Preços (2)", BANCO)]) == (None, None)


def test_ata_da_as_quedas_mas_nao_o_numero_de_licitantes():
    fonte, r = J.julgar([("1", "Ata de Reunião (1)", ATA)])
    assert fonte == "ata" and r["inabilitados"] == 1 and r["licitantes"] is None


def test_tela_do_siga_sem_vencedor_declarado_nao_conta_licitantes():
    fonte, r = J.julgar([("1", "Anexo tela (1)", LOTE), ("2", "Ata de Reunião (2)", ATA)])
    assert fonte == "siga" and r["inabilitados"] == 1 and r["licitantes"] is None
    assert r["motivos_det"][0]["cnpj"] == "22222222000122" and "INABILITADA" in r["motivos_det"][0]["motivo"]


def test_com_vencedor_declarado_conta():
    v = VENC.replace("PE 003/25", "PE 016/24").replace("25 - OUTRA LTDA", "1 - ALFA COMERCIO LTDA")
    _, r = J.julgar([("1", "tela", LOTE), ("2", "vencedores", v)])
    assert (r["licitantes"], r["inabilitados"], r["vencedor_cnpj"]) == (2, 1, "11111111000111")


def test_peca_que_so_cita_a_empresa_nao_grava_linha_vazia():
    assert J.julgar([("1", "Ata de Reunião (1)", "Ata de reunião da comissão.\n\nArrematante ALFA, CNPJ 11.111.111/0001-11.")]) == (None, None)


def _base():
    con = sqlite3.connect(":memory:")
    init_schema(con)
    con.execute("CREATE TABLE pncp_certame_datas (certame, processo)")
    con.executemany("INSERT INTO pncp_certame_datas VALUES (?,?)", [("c1", "SEI-080002/002430/2025"), ("c2", "SEI-080002/000001/2025"),
                                                                   ("c3", "SEI-080002/000001/2025"), ("c4", None)])
    return con


def test_processo_com_dois_certames_fica_fora():
    assert J.processo_para_certame(_base()) == {"080002/002430/2025": "c1"}


class _PG:
    def __init__(self, linhas):
        self.linhas = linhas

    def execute(self, *_a):
        return self

    def fetchall(self):
        return self.linhas


def test_ligar_grava_o_lido_e_retira_o_que_nao_se_confirma(monkeypatch):
    monkeypatch.setattr(J, "estado_dos_autos", lambda *_a: 0)          # lê mais três tabelas; tem o próprio teste
    con = _base()
    salvar_julgamento(con, "c9", {"licitantes": 75, "inabilitados": 14, "motivos": []}, processo_sei="SEI-260006/023436/2026")
    salvar_julgamento(con, "c8", {"licitantes": 3, "inabilitados": 1, "motivos": []})            # ata do PNCP, sem processo: fica
    _, r = J.julgar([("1", "tela", LOTE)])
    n = J.ligar(con, _PG([("080002/002430/2025", "c1", r), ("260006/023436/2026", "c9", None), ("080002/000009/2025", "c8", None)]))
    assert n == {"gravados": 1, "retirados": 1}
    assert dict(con.execute("SELECT certame, inabilitados FROM certame_julgamento")) == {"c1": 1, "c8": 1}


class _PGAutos:
    """Responde conforme a tabela pedida."""
    def __init__(self, **tabelas):
        self.t = tabelas

    def execute(self, sql, *_a):
        self.r = self.t[sql.split(" FROM ")[1].split()[0]]
        return self

    def fetchall(self):
        return self.r


def test_estado_dos_autos_diz_onde_o_certame_parou():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE pncp_certame_datas (certame, processo, estado)")
    con.execute("CREATE TABLE certame_julgamento (certame, processo_sei)")
    p = "SEI-080002/00000{}/2025"
    con.executemany("INSERT INTO pncp_certame_datas VALUES (?,?,'ok')", [
        ("sem", None), ("fora", p.format(1)), ("cru", p.format(2)), ("lido", p.format(3)), ("d1", p.format(4)), ("d2", p.format(4)), ("nulo", p.format(5))])
    k = "080002/00000{}/2025"
    pg = _PGAutos(documentos=[(k.format(2), 10), (k.format(3), 5), (k.format(4), 7), (k.format(5), 0)], transformacao=[(k.format(3), 5)],
                  julgamento_sei=[(k.format(3), J.VERSAO, False)])
    J.estado_dos_autos(con, pg)
    assert dict(con.execute("SELECT certame, estado FROM certame_autos")) == {
        "sem": "sem_processo", "fora": "fora_do_acervo", "cru": "sem_texto", "lido": "lido_sem_julgamento",
        "d1": "processo_de_varios_certames", "d2": "processo_de_varios_certames", "nulo": "sem_peca_publica"}


def test_numero_com_letra_ou_barra_dupla_tambem_acha_o_certame():
    con = _base()
    con.executemany("INSERT INTO pncp_certame_datas VALUES (?,?)", [
        ("c5", "SEI-080001/005854-B/2025"), ("c6", "SEI-080004/001894//2024"),
        ("c7", "SEI-080001/000009/2025"), ("c8", "SEI-080001/000009-A/2025")])      # irmão com letra: dois certames nos mesmos autos
    assert J.processo_para_certame(con) == {"080002/002430/2025": "c1", "080001/005854/2025": "c5", "080004/001894/2024": "c6"}


def test_peca_de_recurso_nao_diz_quem_venceu_nem_quem_caiu():
    recurso = ("Ata de julgamento.\n\nO INSTITUTO BETA, CNPJ 22.222.222/0001-22, recorre da decisão que declarou vencedor o GAMA, "
               "CNPJ 33.333.333/0001-33, que deveria ser inabilitado.")
    assert J.julgar([("1", "Anexo Recurso Razões empresa BETA (1)", recurso)]) == (None, None)
    _, r = J.julgar([("1", "Anexo Recurso Razões empresa BETA (1)", recurso), ("2", "Ata de Reunião (2)", ATA + " Vencedor: ALFA.")])
    assert r["inabilitados"] == 1 and r["vencedor_cnpj"] is None


def test_dispensa_diz_fornecedores_e_nao_licitantes():
    fonte, r = J.julgar([("1", "Documento PED (1)", LOTE.replace("LICITANTES DESCLASSIFICADOS / INABILITADOS", "FORNECEDORES INABILITADOS")
                          .replace("Desclassificado para o Lote 1", "avisado"))])
    assert (fonte, r["inabilitados"]) == ("siga", 1)


def test_silencio_em_massa_conta_so_a_leva_seguida_de_quem_nao_respondeu():
    from datetime import datetime

    from compliance_agent.editais import sessao_siga as SS
    aviso = "Procederemos à desclassificação de todos os licitantes que não se manifestarem, conforme o item 4.8 do Edital."
    q = [{"em": datetime(2025, 8, 22, 15, 31 + i), "motivo": SS.motivo(aviso)} for i in range(5)]
    outro = {"em": datetime(2025, 7, 30, 14, 0), "motivo": SS.motivo("atestado de capacidade técnica insuficiente")}
    antes = {"em": datetime(2025, 8, 22, 15, 10), "motivo": SS.motivo("diligência não respondida: a empresa não respondeu")}
    assert SS.silencio_em_massa([antes] + q + [outro]) == {"n": 5, "dia": "22/08/2025", "de": "15:31", "ate": "15:35"}
    assert SS.silencio_em_massa(q[:4] + [outro] * 9) is None
    assert SS.motivo("desclassificando as propostas que não foram renovadas") == SS.CALOU
    assert SS.motivo("As empresas que não confirmarem a anuência serão desclassificadas") == SS.CALOU
    # 070001/001240/2024: 18 quedas em 7 min por garantia de proposta (pré-habilitação), não por silêncio
    g = SS.motivo("as empresas que não anexaram suas garantias de propostas terão suas propostas desclassificadas")
    assert g == "garantia de proposta não anexada"
    assert SS.silencio_em_massa([{**x, "motivo": g} for x in q]) is None
    assert SS.motivo("a empresa não apresentou a proposta readequada no prazo") == SS.CALOU
