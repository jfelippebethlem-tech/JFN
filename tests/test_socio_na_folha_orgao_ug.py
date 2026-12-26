"""26/12/2026: 60 órgãos da folha estavam sem UG no mapa; neles «empresa paga pelo próprio órgão» nunca disparava."""
import json
import sqlite3
from pathlib import Path

import pytest

from compliance_agent.socio_na_folha import ORGAO_UG, _ob_siafe, ugs_do_vinculo

_NOMES = json.loads((Path(__file__).resolve().parent.parent / "config" / "ug_nomes.json").read_text())


@pytest.mark.parametrize("orgao,ug", [
    ("FUNDAÇÃO DEPARTAMENTO DE ESTRADAS DE RODAGEM", "044100"),
    ("EMPRESA DE OBRAS PÚBLICAS DO EST DO RJ", "045200"),
    ("SEC DE ESTADO DE INFRAESTRUTURA E OBRAS PÚBLICAS", "530100"),
    ("SECRETARIA DE ESTADO DA CASA CIVIL", "140100"),
    ("DEPARTAMENTO DE TRANSPORTES RODOVIARIOS DO EST RJ", "313300"),
    ("DEPARTAMENTO DE TRÂNSITO DO ESTADO DO RJ", "263100"),
    ("SECRETARIA DE ESTADO DE SEGURANÇA PÚBLICA", "260200"),
    ("SECRETARIA DE ESTADO DE POLICIA CIVIL", "260400"),
    ("COMPANHIA DE TURISMO DO ESTADO DO RIO DE JANEIRO", "437100"),
    ("SECRETARIA DE ESTADO DE TURISMO", "430100"),
])
def test_orgao_da_folha_leva_a_sua_ug(orgao, ug):
    assert ug in ugs_do_vinculo(orgao, "gesperj")


@pytest.mark.parametrize("orgao", ["RIOPREVIDENCIA PENSÕES", "ENCARGOS GERAIS DO ESTADO",
                                   "CAIXA PREV DOS F DO S.BANERJ PREVI BANERJ-LIQ", "Câmara Municipal do Rio de Janeiro"])
def test_quem_nao_e_do_quadro_do_orgao_fica_sem_ug(orgao):
    assert ugs_do_vinculo(orgao, "gesperj") == []


def test_ug_do_mapa_existe_no_catalogo():
    sem_ob = {"226300", "520100", "404300", "404320"}      # códigos antigos, sem nome no catálogo e sem OB no SIAFE
    assert {u for _, ugs in ORGAO_UG for u in ugs} - set(_NOMES) <= sem_ob


def _banco():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE ob_orcamentaria_siafe(credor, ug_emitente, valor, status, data_emissao)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES('1','044100',?,'Contabilizado',?)",
                    [(100.0, "09/08/2021"), (40.0, "08/05/2025"), (7.0, "01/12/2025")])
    return con


@pytest.mark.parametrize("entrada,esperado", [("08/05/2025", 47.0), ("02/12/2025", 0.0), ("", 147.0), ("21/01/1992", 147.0)])
def test_so_conta_o_pago_depois_da_entrada_na_sociedade(entrada, esperado):
    """26/12/2026: engenheiro do DER saía com R$ 12,1 milhões pagos antes de ele entrar na empresa."""
    ob = _ob_siafe(_banco(), "1", "status='Contabilizado'", {}, entrada)
    assert (ob["total"], ob["ugs"][0]["valor_socio"]) == (147.0, esperado)
