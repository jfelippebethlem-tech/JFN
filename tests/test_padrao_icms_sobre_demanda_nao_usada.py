# -*- coding: utf-8 -*-
"""icms_sobre_demanda_nao_usada — perícia: SEI-080004/001101/2026 (141037140) e 080004/002028/2026; VM-1: SEI-020004/000084/2024 (82249233)."""
from compliance_agent.padroes import icms_sobre_demanda_nao_usada as R

VERDE = """Medidor Grandezas 33342323-LND-204 Energia Ativa-kWh PONTA 1.166.085,00 1.167.773,00 0.0630 106,34
33342323-LND-204 Demanda Faturada-kW FORA PONTA 13.514,00 13.545,00 0.2520 7,81
33342323-LND-204 Demanda Faturada-kW PONTA 8.187,00 8.201,00 0.2520 3,52
Itens de Fatura Unid Quant Demanda Ativa
kW
40,000
53,57000
2.142,80
94,93
2.142,80
24,00%
514,27
38,34000
VI - 2a Via Fatura"""
AZUL = """Demanda Faturada-kW FORA PONTA 6.488,00 6.555,00 0.8400 56,28 X Demanda Faturada-kW PONTA 5.877,00 5.931,00 0.8400 45,36 Itens de Fatura
Demanda Fora Ponta kW 60,000 44,69550 2.681,73 81,15 2.681,73 22,00% 589,98 31,0 Demanda Ponta kW 60,000 88,91100 5.334,66 161,44 5.334,66 22,00%1.173,62"""


def test_positivo_icms_sobre_a_demanda_inteira():
    (i,) = R.itens(VERDE)
    assert (i["faturada"], i["medida"], i["icms"], i["indevido"]) == (40.0, 7.81, 514.27, 413.86)


def test_tarifa_azul_compara_cada_posto_com_o_seu():
    a, b = R.itens(AZUL)
    assert (a["medida"], a["indevido"]) == (56.28, 36.58)
    assert (b["medida"], b["indevido"]) == (45.36, 286.36)


def test_fatura_agrupada_usa_o_medidor_da_propria_unidade():
    outra = VERDE.replace("7,81", "38,00").replace("3,52", "39,80").replace("33342323", "111")
    assert [i["medida"] for i in R.itens(VERDE + "\n" + outra)] == [7.81]                          # a segunda usou 39,80 de 40 kW: folga da perda de transformação


def test_fatura_agrupada_com_unidade_isenta_antes_da_tributada():
    """SEI-210098/000108/2023, 76306774: as unidades isentas trazem «0,00%»; o medidor delas não pode valer para a que paga ICMS."""
    isenta = ("Demanda Faturada-kW FORA PONTA 1,00 2,00 0.3360 105,16 X Demanda Faturada-kW PONTA 1,00 2,00 0.3360 102,14 Itens de Fatura Demanda Ativa kW 170,000 40,57141 6.897,14 379,34 "
              "0,00 0,00% 0,00 38,34000 ")
    assert [i["medida"] for i in R.itens(isenta + AZUL)] == [56.28, 45.36]


def test_negativo_orgao_isento_ultrapassagem_e_conta_sem_medidor():
    assert R.itens(VERDE.replace("2.142,80\n24,00%\n514,27", "0,00\n0,00%\n0,00")) == []           # SEEDUC, SEI-030001/004945/2026: sem ICMS
    assert R.itens(VERDE.replace("Demanda Ativa\n", "Demanda Ultrapassagem\n")) == []
    assert R.itens(VERDE.split("Itens de Fatura")[1]) == []                                        # sem a leitura não se sabe o que foi usado


def test_segunda_via_conta_uma_vez():
    assert len(R.juntar([("doc 1", VERDE), ("doc 2", VERDE)])) == 1
