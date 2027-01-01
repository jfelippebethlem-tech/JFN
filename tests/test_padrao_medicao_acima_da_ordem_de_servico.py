# -*- coding: utf-8 -*-
"""medicao_acima_da_ordem_de_servico — perícia: SEI-270006/016375/2026 (133622808); VM-1: 270006/000828/2024 e 270042/000507/2023."""
from compliance_agent.padroes import medicao_acima_da_ordem_de_servico as R

T = "SUBTOTAL R$ 1,00 VALOR TOTAL DA ORDEM DE SERVIÇO COM BDI E DESCONTO (R$) "
ORIGEM = T + "R$ 1.602.875,60 R$ 425.241,29 R$ 2.016.141,91 ANS ANS 100% VALOR TOTAL A SER PAGO R$ 425.241,29 R$ 2.016.141,91 125,78% ADMINISTRAÇÃO LOCAL (%) 10,29% R$ 132.949,44"


def test_positivo_acumulado_passa_da_ordem_de_servico():
    r = R.ler(ORIGEM)
    assert (r["ordem"], r["acumulado"], r["pct"], r["excesso"]) == (1602875.60, 2016141.91, 125.78, 413266.31)
    r = R.ler(T + "R$ 955.967,61 R$ 1.060.794,23 R$ 95.034,96 9,94% R$ 1.261.530,12 118,92% R$ 95.034,96")                # ordem revista: o excesso conta do valor novo
    assert (r["ordem"], r["excesso"]) == (1060794.23, 200735.89)
    assert R.ler(T + "R$ 725.544,05 R$ 757.194,71 R$ 75.467,49 10,40% R$ 967.856,11 133,40%")["excesso"] == 210661.40


def test_negativo_dentro_da_ordem_ou_da_ordem_revista():
    assert R.ler(T + "R$ 671.737,37 R$ 670.508,82 R$ 54.587,89 8,13% R$ 294.317,79 43,81%") is None
    assert R.ler(T + "R$ 1.921.857,76 R$ 2.383.103,63 R$ 465.936,53 24,24% R$ 1.936.134,36 100,74%") is None             # 270006/001698/2024
    assert R.ler(T + "R$ 4.052.404,88 R$ 4.094.318,10 R$ 4.094.318,10 101,03%") is None                                   # 270006/001628/2026
    assert R.ler(T + "R$ 1.602.875,60 R$ 425.241,29 R$ 2.016.141,91 110,00%") is None                                     # o percentual impresso não confirma a conta
    assert R.ler("R$ 1.602.875,60 R$ 2.016.141,91 125,78%") is None


def test_grau():
    assert R.grau(413266.31, pago=True, aditivo=False) == "forte"
    assert R.grau(413266.31, pago=False, aditivo=False) == R.grau(413266.31, pago=True, aditivo=True) == "medio"
    assert R.grau(4253.78, pago=True, aditivo=False) == "fraco"
