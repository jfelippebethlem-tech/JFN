# -*- coding: utf-8 -*-
from compliance_agent.padroes import item_acima_de_todas_as_cotacoes as P

RODAPE = " COEFICIENTE DE VARIAÇÃO 26% TOTAL DA NOTA 855.787,39 R$ TOTAL ESTIMADO 1.624.671,46 R$ VARIAÇÃO -47%"


def test_positivo_formula_infantil_nutrivita():
    # SEI-080002/027205/2026, planilha 142413446
    t = "Leite em pó modificado Litro 12,72 405,00 R$ 5.151,60 R$ 150,00 R$ 1.908,00 R$ 29,04 R$ 369,39 R$ 60,00 R$ 763,20 R$ FIM" + RODAPE
    r = P.itens_acima(t)
    assert len(r["acima"]) == 1 and r["excesso"] == round(12.72 * 255, 2) and P.graduar(r) == "medio"


def test_forte_pede_valor_e_razao():
    assert P.graduar({"excesso": 12_000.0, "acima": [(10, 405.0, 150.0)]}) == "forte"
    assert P.graduar({"excesso": 12_000.0, "acima": [(10, 160.0, 150.0)]}) == "medio"
    assert P.graduar({"excesso": 900.0, "acima": [(10, 405.0, 150.0)]}) is None


def test_negativo_cotacao_multiplicada_pelo_total():
    # SEI-080002/024594/2026, planilha 143670383: cobrado 61,31 × 150; as cotações foram multiplicadas por 9.196,50
    t = ("SACO PLÁSTICO COMUM - 200L 150 61,31 R$ 9.196,50 R$ 74,92 R$ 689.001,78 R$ 60,00 R$ 551.790,00 R$ 29,97 R$ 275.619,11 R$ FIM"
         + RODAPE)
    r = P.itens_acima(t)
    assert r is None or not r["acima"]


def test_negativo_percentual_nao_e_quantidade():
    # SEI-080002/030280/2026, planilha 147747944: «25% R$ 43.926,48 R$ 527.117,76» é taxa e total de 12 meses
    t = "CUSTOS INDIRETOS 25% R$ 43.926,48 R$ 527.117,76 20% R$ 28.741,85 R$ 344.902,22 2,42% R$ 4.090,98 R$ 49.091,76 FIM" + RODAPE
    assert P.itens_acima(t) is None


def test_linha_sem_o_cobrado_sai():
    boa = "ITEM NORMAL 2 10,50 R$ 21,00 R$ 11,50 R$ 23,00 R$ 12,50 R$ 25,00 R$ 13,50 R$ 27,00 R$ "
    falha = "ITEM VAZIO 2 90,50 R$ 181,00 R$ 12,50 R$ 25,00 R$ 13,50 R$ 27,00 R$ "
    r = P.itens_acima(boa * 3 + falha + "FIM" + RODAPE)
    assert r["itens"] == 3 and not r["acima"]


def test_sem_planilha_comparativa_devolve_none():
    assert P.itens_acima("ITEM 2 10,50 R$ 21,00 R$ 11,50 R$ 23,00") is None


def test_negativo_tabela_so_de_cotacoes():
    # SEI-080007/001362/2024, tabela 78492981: 1ª coluna é a tabela do SUS corrigida, não preço cobrado
    t = "BIOMETRIA 400 R$ 61,47 R$ 24.588,00 R$ 50,00 R$ 20.000,00 R$ 24,24 R$ 9.696,00 FIM COEFICIENTE DE VARIAÇÃO 20% TOTAL ESTIMADO 1.000,00"
    assert P.itens_acima(t) is None


def test_negativo_pacote_de_propostas():
    t = "ITEM 2 90,50 R$ 181,00 R$ 11,50 R$ 23,00 R$ 12,50 R$ 25,00 R$ FIM" + RODAPE
    assert P.itens_acima(t)["acima"] and P.itens_acima(t + " x" * P.MAX_CHARS) is None
