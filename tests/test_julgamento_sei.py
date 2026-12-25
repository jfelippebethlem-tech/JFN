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


def test_ligar_grava_o_lido_e_retira_o_que_nao_se_confirma():
    con = _base()
    salvar_julgamento(con, "c9", {"licitantes": 75, "inabilitados": 14, "motivos": []}, processo_sei="SEI-260006/023436/2026")
    salvar_julgamento(con, "c8", {"licitantes": 3, "inabilitados": 1, "motivos": []})            # ata do PNCP, sem processo: fica
    _, r = J.julgar([("1", "tela", LOTE)])
    n = J.ligar(con, _PG([("080002/002430/2025", "c1", r), ("260006/023436/2026", "c9", None), ("080002/000009/2025", "c8", None)]))
    assert n == {"gravados": 1, "retirados": 1}
    assert dict(con.execute("SELECT certame, inabilitados FROM certame_julgamento")) == {"c1": 1, "c8": 1}
