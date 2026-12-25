# -*- coding: utf-8 -*-
"""P3 da varredura de certames: o preço se compara pela régua do comparador, em todos os itens do certame."""
from __future__ import annotations

import sqlite3

import pytest

from compliance_agent.detectores import REGISTRO
from compliance_agent.varredura_certames_ctx import montar_contexto

CIMENTO = "TIPO: CIMENTO PORTLAND CP II, FORNECIMENTO: SACO 50 KG"


def _base(precos, descricao=CIMENTO, unidade="UN"):
    """Um certame por preço (c0, c1, ...), cada um de um órgão e de um fornecedor; o item comparado é o 2º do certame."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE pncp_resultado (certame TEXT, item INTEGER, item_descricao TEXT, unidade_medida TEXT,
        valor_unitario REAL, quantidade REAL, valor_homologado REAL, orgao_cnpj TEXT, orgao_nome TEXT, unidade_nome TEXT,
        fornecedor_nome TEXT, fornecedor_cnpj TEXT, ordem_classificacao INTEGER, data_pub TEXT, uf TEXT, municipio TEXT,
        porte_fornecedor TEXT, modalidade INTEGER, objeto TEXT)""")
    for i, p in enumerate(precos):
        for item, (d, v) in enumerate([(f"Servico avulso numero {i}", 9.0), (descricao, p)], 1):
            con.execute("INSERT INTO pncp_resultado VALUES (?,?,?,?,?,10,?,?,?,?,?,?,1,'2026-01-10','RJ','Rio','',6,'compra')",
                        (f"c{i}", item, d, unidade, v, v * 10, f"{i:014d}", f"ORGAO {i}", f"ORGAO {i}", f"FORN {i}", f"{i + 50:014d}"))
    return con


def _p3(con, certame):
    return REGISTRO["P3"].avaliar(montar_contexto(con, certame))


PRECOS = [30.0, 31.0, 32.0, 33.0, 34.0, 90.0]


def test_certame_caro_pontua_e_diz_o_item():
    r = _p3(_base(PRECOS), "c5")
    assert r.status == "confirmado" and "CIMENTO" in r.valores["item"]
    assert r.valores["max"] == 90.0 and r.valores["sobrepreco_pct_vs_mediana"] == pytest.approx(176.9)


def test_certame_barato_do_mesmo_grupo_nao_leva_o_preco_do_vizinho():
    assert _p3(_base(PRECOS), "c0").status == "descartado"


def test_grupo_sem_dispersao_e_descartado():
    assert _p3(_base([30.0, 31.0, 32.0, 33.0, 34.0, 35.0]), "c5").status == "descartado"


@pytest.mark.parametrize("descricao,unidade", [("Verdura In Natura", "UN"), ("Seringa", "Unidade")])
def test_nome_de_classe_nao_serve_de_referencia(descricao, unidade):
    assert _p3(_base(PRECOS, descricao, unidade), "c5").status == "nao_avaliavel"


def test_remedio_sem_concentracao_nao_pontua():
    assert _p3(_base(PRECOS, "Aminofilina", "Ampola 10 ML"), "c5").status != "confirmado"


def test_orgao_publico_como_fornecedor_nao_pontua():
    con = _base(PRECOS)
    con.execute("UPDATE pncp_resultado SET fornecedor_nome = 'PRODERJ - CENTRO DE TECNOLOGIA DE INFORMACAO E COMUNICACAO DO "
                "ESTADO DO RIO DE JANEIRO' WHERE certame = 'c5'")
    assert _p3(con, "c5").status == "descartado"


def test_base_sem_a_tabela_segue_nao_avaliavel():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    assert _p3(con, "c5").status == "nao_avaliavel"
