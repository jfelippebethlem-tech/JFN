# -*- coding: utf-8 -*-
"""item_medido_acima_do_contratado — Cidades × Valplat (71019790); vidro com R$ 6,25 de saldo negativo no MIS-FMIS é o controle regular."""
from compliance_agent.padroes import item_medido_acima_do_contratado as M

CONCRETO = ("4.10 11.003.0002-0 CONCRETO DOSADO RACIONALMENTE,FCK 15MPA M3 16,48 381,81 6.292,22 363,20 138.671,48 - - 363,20 138.671,48 "
            "(346,72) (132.379,26)")
PLACA = "2.3.1 02.030.0005-0 PLACA UN 160 69,26 11.081,60 180,00 12.466,80 20,00 1.385,20 200,00 13.852,00 (40,00) (2.770,40)"
VIDRO = ("14.35 14.004.0140-F VIDRO 6MM M2 82,13 1.602,95 R$ 131.650,28 R$ 24% 163.246,34 R$ 0,00 - 6,25 -R$ 7,75 -R$ 82,13 131.656,53 R$ "
         "163.254,09 R$ -")


def test_positivo_valplat_concreto_22_vezes_o_contratado():
    x, = M.itens_negativos(CONCRETO)
    assert (x["codigo"], x["contratado"], x["acumulado"], x["excesso"]) == ("11.003.0002-0", 16.48, 363.20, 132379.26)
    assert M.julgar([x]) == "forte"


def test_com_aditivo_nos_autos_para_em_medio():
    assert M.julgar(M.itens_negativos(CONCRETO), com_aditivo=True) == "medio"


def test_negativo_excesso_pequeno():
    its = M.itens_negativos(PLACA + " " + PLACA)
    assert len(its) == 1 and M.julgar(its) is None, "a linha repetida conta uma vez e R$ 2.770,40 fica abaixo do piso"
    assert M.itens_negativos(VIDRO) == []


def test_negativo_parenteses_que_nao_fecham_a_conta():
    assert M.itens_negativos(CONCRETO.replace("(132.379,26)", "(99.000,00)")) == []
    assert M.itens_negativos("M3 16,48 381,81 6.292,22 10,00 3.818,10 6,48 2.474,12") == []


def test_negativo_medicao_estornada():
    """SEI-330001/000433/2025 (98672641): o período é negativo; não há acumulado acima do contratado."""
    t = ("T 19% 3.782,97 0,91 3.442,50 R$ 4.096,58 R$ 1.170,04 1.064,72 5.861,84 - 5.334,27 -R$ 6.347,78 -R$ 4.691,80 - 4.269,55 -R$ 8.474,77")
    assert M.itens_negativos(t) == []
    t = ("t 19% 3.782,97 15,78 59.695,27 R$ 71.037,36 R$ 4.691,80 - 74.036,61 - 3.548,89 56.001,48 R$ 66.641,76 R$ 1.142,91 - 18.035,13 -R$ 4.925,88")
    assert M.itens_negativos(t) == [], "119637722: 4.691,80 é o estorno do período, sem R$ ao lado"
    t = ("T X KM 19% 9.792,00 0,59 5.777,28 R$ 6.874,97 R$ 27.731,25 16.361,44 17.939,25 - 10.584,16 -R$ 12.595,15 -R$ 9.792,00 5.777,28 R$")
    assert M.itens_negativos(t) == [], "98672641: o estorno do período devolve o acumulado ao contratado"


def test_positivo_novo_mundo_com_sinal_depois_do_numero():
    x, = M.itens_negativos("04.012.0077-1 T 126.192,09 2,70 R$ 2,96 3,07 341.128,05 R$ - R$ - R$ 203.298,95 549.566,70 R$ 77.106,85 - 208.438,65 -R$ ETAPA C")
    assert (x["contratado"], x["acumulado"], x["excesso"]) == (126192.09, 203298.95, 208438.65)


def test_negativo_glosa_do_periodo():
    """SEI-330001/000611/2026 (134818617): contratados 463,17 m3, medidos 384,15; o negativo é a devolução do período."""
    assert M.itens_negativos("M3 463,17 142,50 R$ 66.003,97 R$ #N/D 79,02 11.260,73 R$ - - R$ - - R$ 384,15 R$ 54.743,24 79,02 - 11.260,73 -R$ "
                             "384,15 54.743,24 R$ - - R$") == []
