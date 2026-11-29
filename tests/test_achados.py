"""Achados por código: controle positivo e negativo de cada regra (base sintética)."""
import re
import sqlite3

import pytest

from compliance_agent import achados as A


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, ug_pagadora TEXT, data_emissao_iso TEXT,
        status TEXT, status_envio TEXT, tipo_regularizacao TEXT, credor TEXT, nome_credor TEXT, valor REAL, exercicio INT);
      CREATE TABLE ob_reemitida (ob TEXT, ug TEXT);
      CREATE TABLE orgao_esfera (cnpj TEXT, natureza TEXT);
      CREATE TABLE contratos_siga (cod_ug TEXT, unidade TEXT, ano_contratacao INT);
      CREATE TABLE siga_sancoes (doc TEXT, enquadramento TEXT, data_efetivacao TEXT);
      CREATE TABLE sancoes_federais (cadastro TEXT, cpf_cnpj TEXT, nome TEXT, categoria TEXT, data_inicio TEXT,
        data_fim TEXT, orgao TEXT, uf TEXT, processo TEXT, fundamentacao TEXT, abrangencia TEXT, esfera_sancionador TEXT);
    """)
    c.execute("INSERT INTO contratos_siga VALUES ('100','ORG - ÓRGÃO DE TESTE',2025)")
    n = [0]

    def ob(cnpj, nome, v, d, status="Contabilizado"):
        n[0] += 1
        c.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (f"OB{n[0]}", "100", "100", d, status, "", "", re.sub(r"\D", "", cnpj), nome, v, int(d[:4])))   # SIAFE: só dígitos
    ob("11.111.111/0001-11", "GRANDE LTDA", 600.0, "2025-03-10")
    ob("22.222.222/0001-22", "MEDIA LTDA", 300.0, "2025-04-10")
    ob("33.333.333/0001-33", "PEQUENA LTDA", 100.0, "2025-05-10")
    ob("33.333.333/0001-33", "PEQUENA LTDA", 9999.0, "2025-05-11", status="Cancelado")   # não é pagamento
    ob("44.444.444/0001-44", "MUNICIPIO DE X", 5000.0, "2025-06-10")                     # ente público fora
    c.execute("INSERT INTO orgao_esfera VALUES ('44444444000144','1244')")
    return c


def test_concentracao_controle_positivo(con):
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    a = r["achados"][0]
    assert a["regra"] == "concentracao" and a["k"] == 1 and a["n"] == 3 and a["valor"] == 1000.0
    assert "1 de 3 fornecedores receberam metade (60,0%)" in a["frase"] and "ORG" in a["frase"]
    assert r["sigla"] == "ORG" and a["estado"] == "VERIFICADO"


def test_concentracao_fora_da_cobertura_e_indisponivel_nunca_zero(con):
    r = A.achados(con, "orgao", "100", governo="pezao", casos={})
    a = r["achados"][0]
    assert a["estado"] == "PARCIAL" or a["estado"] == "INDISPONIVEL"
    r2 = A.achados(con, "orgao", "100", de="2014-04-04", ate="2015-12-31", casos={})
    assert r2["achados"][0]["estado"] == "INDISPONIVEL" and "Sem Ordem Bancária" in r2["achados"][0]["frase"]


def test_cruzamento_pesa_sancao_impeditiva_e_caso(con):
    con.execute("INSERT INTO siga_sancoes VALUES ('11.111.111/0001-11','Lei 8.666/93, art. 87, Inc. IV. (Inidoneidade)','2024-01-02')")
    con.execute("INSERT INTO siga_sancoes VALUES ('22.222.222/0001-22','Lei 8.666/93, art. 87, Inc. I. (Advertência)','2024-01-02')")
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={"33333333000133": "caso-x"})
    cz = {a["cnpj"]: a for a in r["achados"] if a["regra"] == "cruzamento"}
    assert cz["11111111000111"]["gravidade"] == 3 and cz["22222222000122"]["gravidade"] == 1
    assert cz["33333333000133"]["gravidade"] == 2 and "caso-x" in cz["33333333000133"]["frase"]
    assert all(a["natureza"] == "INDÍCIO" and "não acusação" in a["frase"] for a in cz.values())
    # impedida e ainda recebe: a OB de 10/03/2025 caiu dentro da sanção (desde 02/01/2024, sem fim)
    assert cz["11111111000111"]["pago_na_sancao"] == 600.0 and "enquanto a sanção valia" in cz["11111111000111"]["frase"]
    assert "Advertência (não impede contratar)" in cz["22222222000122"]["frase"]
    assert "pago_na_sancao" not in cz["22222222000122"]                 # advertência: não se soma "pago na sanção"


def test_sancao_depois_do_pagamento_nao_soma(con):
    con.execute("INSERT INTO siga_sancoes VALUES ('11.111.111/0001-11','Lei 8.666/93, art. 87, Inc. IV. (Inidoneidade)','2025-11-01')")
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    a = next(x for x in r["achados"] if x["regra"] == "cruzamento")
    assert a["pago_na_sancao"] == 0 and a["gravidade"] == 2 and "pagou a ela" not in a["frase"]
    assert "a base não tem Ordem Bancária" in a["frase"]          # o zero medido é dito, não calado


def test_cruzamento_controle_negativo_sem_registro(con):
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    assert not [a for a in r["achados"] if a["regra"] == "cruzamento"]


def test_dezembro_so_com_ano_completo_e_pico(con):
    for m in range(1, 13):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (f"D{m}", "100", "100", f"2024-{m:02d}-15", "Contabilizado", "", "", "55555555000155", "D LTDA",
                     10_000_000.0 if m == 12 else 1_000_000.0, 2024))
    r = A.achados(con, "orgao", "100", de="2024-01-01", ate="2024-12-31", casos={})
    dz = [a for a in r["achados"] if a["regra"] == "dezembro"]
    assert len(dz) == 1 and dz[0]["ano"] == 2024
    r2 = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})   # 2025 incompleto: nada
    assert not [a for a in r2["achados"] if a["regra"] == "dezembro"]


def test_governo_que_nao_comecou(con):
    assert A.achados(con, "orgao", "100", governo="douglas_ruas", casos={})["achados"] == []


def test_nao_fornecedor_por_cnpj_em_qualquer_grafia(con):
    """O mesmo CNPJ com dois nomes (associação de apoio à escola × nome curto): fica fora em QUALQUER recorte."""
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('A1','100','100','2025-07-01','Contabilizado','','','66666666000166',"
                "'ASSOCIACAO DE APOIO A ESCOLA DO CIEP 201',500.0,2025)")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('A2','100','100','2025-08-01','Contabilizado','','','66666666000166',"
                "'Gp 201 - Aarao Streinbruch',500.0,2025)")
    assert A.nao_fornecedores(con, ["66.666.666/0001-66", "11111111000111"]) == {"66666666000166"}
    so_agosto = A.pago_por_fornecedor(con, "100", "2025-08-01", "2025-08-31")      # só o nome curto aparece aqui
    assert all(f["cnpj"] != "66666666000166" for f in so_agosto)
