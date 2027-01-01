# -*- coding: utf-8 -*-
"""acrescimo_colado_no_teto — Brasform (SEI-070002/006481/2024) 19,96% + 4,35%; Hydra doc 264 (extrato do PRODERJ)."""
from compliance_agent.padroes._aditivos_comum import declaracoes_de_acrescimo
from compliance_agent.padroes.acrescimo_colado_no_teto import avaliar

TA42 = ("CLÁUSULA PRIMEIRA: alteração do Contrato nº 26/2022.\nPARÁGRAFO SEGUNDO: A alteração pretendida refere-se ao "
        "acréscimo do objeto contratual de itens\nacrescidos no valor de R$ 3.526.040,20 (três milhões, quinhentos e "
        "vinte e seis mil, quarenta reais e vinte\nTermo Aditivo 79635048         SEI SEI-070002/008302/2022 / pg. 1\n\n"
        "centavos) corresponde ao percentual de 19,96% e a supressão de itens no valor de 569.395,20\n"
        "Documento assinado eletronicamente por Fulano, Diretor, em 25/07/2024, às 10:00")
TA43 = ("CLÁUSULA PRIMEIRA: Termo Aditivo ao Contrato nº 26/2022. resultará em acréscimo do objeto contratual, no "
        "percentual de 4,35% do valor inicial atualizado. Documento assinado eletronicamente por X, em 15/07/2025, às 9:00")


def test_rodape_no_meio_da_frase_nao_corta_a_leitura():
    d = declaracoes_de_acrescimo(TA42)
    assert d and d[0]["pct"] == 19.96


def test_positivo_brasform_soma_encostada():
    decl = declaracoes_de_acrescimo(TA42) + declaracoes_de_acrescimo(TA43)
    v = avaliar(decl)
    assert v["grau"] == "medio" and abs(v["soma_pct"] - 24.31) < 0.001


def test_positivo_acima_do_teto_pelo_bruto():
    v = avaliar([{"pct": 24.87, "pct_supressao": 2.5, "trecho": "acréscimo"}, {"pct": 3.0, "trecho": "acréscimo"}])
    assert v["grau"] == "forte" and "BRUTO" in v["motivo"]


def test_negativo_25_exatos_e_permitido_e_reforma_tem_50():
    assert avaliar([{"pct": 25.0, "trecho": "acréscimo"}])["grau"] == "medio"      # encostado, não estouro
    assert avaliar([{"pct": 30.0, "trecho": "acréscimo"}], "reforma de edifício escolar") is None


def test_negativo_soma_baixa_e_reajuste():
    assert avaliar([{"pct": 10.0, "trecho": "acréscimo"}, {"pct": 13.5, "trecho": "acréscimo"}]) is None
    assert avaliar([{"pct": 24.5, "trecho": "acréscimo decorrente do reajuste pelo IPCA"}]) is None


def test_negativo_extrato_de_outro_contrato_na_pagina_do_doerj():
    t = ("Termo Aditivo ao Contrato nº 11/2024 acréscimo no percentual de 24,87%.\nINSTITUTO ESTADUAL DO AMBIENTE\n"
         "EXTRATO DE TERMO ADITIVO\nINSTRUMENTO : Primeiro Termo Aditivo ao Contrato nº 20/2024\nOBJETO: prorrogação."
         " PARÁGRAFO PRIMEIRO: A\nalteração ora firmada resultará em acréscimo do objeto contratual, no\npercentual de 25%")
    assert [x["pct"] for x in declaracoes_de_acrescimo(t)] == [24.87]


def test_negativo_somatorio_nao_soma_de_novo():
    t = ("CLÁUSULA SEGUNDA: acréscimo de itens existentes no percentual de 5,62% e o acréscimo de itens novos no valor de "
         "R$ 5.384.052,87 correspondente ao percentual de 12,16%. O somatório do acréscimo de itens existentes e novos "
         "corresponde ao percentual de 17,78%")
    assert sorted(x["pct"] for x in declaracoes_de_acrescimo(t)) == [5.62, 12.16]


def test_mesmo_termo_com_e_sem_data_conta_uma_vez():
    from compliance_agent.padroes._aditivos_comum import declaracoes_do_processo
    com = "CLÁUSULA: Termo Aditivo ao Contrato nº 9/2023 acréscimo no percentual de 16,20%. assinado eletronicamente por X em 12/09/2024"
    sem = "CLÁUSULA: Termo Aditivo ao Contrato nº 9/2023 acréscimo no percentual de 16,20%."
    d = declaracoes_do_processo([({"i": 1, "titulo": "TA", "fonte": "x"}, sem), ({"i": 2, "titulo": "TA", "fonte": "x"}, com),
                                 ({"i": 3, "titulo": "TA", "fonte": "x"}, sem)])
    assert [x["pct"] for x in d["9/2023"]] == [16.2]


def test_reforma_possivel_rebaixa_para_medio():
    v = avaliar([{"pct": 47.18, "trecho": "acréscimo"}], "adequação e modernização dos complexos esportivos")
    assert v["grau"] == "medio" and "50%" in v["motivo"]


SECID = ("Termo Aditivo ao Contrato nº 36/2025, RECUPERAÇÃO DE PAVIMENTAÇÃO ASFÁLTICA. CLÁUSULA PRIMEIRA 1.1.1 Acréscimo qualitativo e quantitativo consistente em 38,068 % de "
         "itens novos equivalente a R$ 28.498.166,25 e 9,486% de itens acrescidos equivalente a R$ 7.101.266,69, perfazendo o valor de R$ 35.599.432,94 (trinta e cinco "
         "milhões) equivalente a 47,554 % do valor inicial atualizado do Contrato. 1.1.2 Supressão quantitativa consistente em -4,090% do valor inicial atualizado do Contrato")


def test_acrescimo_equivalente_a_x_do_valor_inicial():
    """510001/000907/2026, lido no original: R$ 35,6 milhões de acréscimo que a leitura por «percentual de» não via."""
    d = declaracoes_de_acrescimo(SECID)
    assert [x["pct"] for x in d] == [47.554]
    assert avaliar(d, SECID)["grau"] == "forte"


def test_decrescimo_e_total_ao_lado_das_parcelas_nao_somam():
    der = ("CLÁUSULA SEGUNDA: 1 - Alteração (Acréscimo + Novos) - totalizando R$16.947.177,60, correspondendo a 23,54% do valor original contratado R$ 71.995.092,81. "
           "2 - Alteração (Decréscimo + Exclusões) - totalizando R$ 7.788.201,14, correspondendo a 10,82% do valor original contratado")
    assert 10.82 not in [x["pct"] for x in declaracoes_de_acrescimo(der)]                     # 330002/028903/2025
    t = ("CLÁUSULA PRIMEIRA Acréscimo qualitativo equivalente a 1,88% do valor do contrato; e o Acréscimo quantitativo equivalente a 32,69% do valor do contrato, "
         "e o acréscimo no percentual de 34,57% do valor do contrato")
    from compliance_agent.padroes import _aditivos_comum as C
    (g,) = C.declaracoes_do_processo([({"i": 1, "titulo": "Termo Aditivo", "fonte": "arquivo"}, t)]).values()
    assert sorted(x["pct"] for x in g) == [1.88, 32.69]                                     # 170002/001894/2023
