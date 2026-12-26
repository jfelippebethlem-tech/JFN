# -*- coding: utf-8 -*-
"""obra_dentro_da_manutencao — Gomes & Pinho (HEER e Rio Imagem), CWR (HEGV), JESBAN (HECC), RC (HTO Baixada)."""
from compliance_agent.padroes import obra_dentro_da_manutencao as O

# planilha 140575053 (080002/024846/2026)
CWR = ("II - TOTAL GERAL Total Em R$ Total Mensal mão de obra R$ 414.574,78 100,00% Verba Variável R$ 1.218.882,49 BDI 25,00% Verba Variável "
       "+ BDI R$ 1.523.603,11 Total mensal R$ 1.938.177,89 CWR Engenharia MANUTENÇÃO PARCIAL NA SALA ????????? HEGV")
# planilha 130559288 (080002/010560/2026): a coluna «estimada» é da própria contratada, com o nome antigo
GOMES = ("R$ 164.048,00 100,00% R$ 164.048,00 100,00% R$ 1.612.628,06 22,02% TOTAL CONTRATADO MDO 164.048,00 R$ R$ 1.967.728,76 TOTAL ESTIMADO "
         "MDO 164.048,00 R$ R$ 2.131.776,76 VARIAÇÃO 0% PESQUISA DE SERVIÇOS GOMES E PINHO ENGEWALL - LOTE 2")
# carta 130123289 (080002/010578/2026)
CARTA = ("devido ao valor comprometer a verba mensal admissivel para execução dos serviços, o orçamento foi dividido em medições conforme os "
         "serviços forem executados")
# livro 136302950 (080002/015701/2026)
JESBAN = ("FOI COBRADO NA MEDIÇÃO DE MARÇO 45% DO VALOR TOTAL FOI COBRADO NA MEDIÇÃO DE ABRIL 45% DO VALOR TOTAL ESTÁ SENDO COBRADO NESTA MEDIÇÃO "
          "10% DO VALOR RESTANTE DO TOTAL MEMÓRIA DE CÁLCULO PINTURA")


def _tipos(texto, nomes=()):
    return {s["tipo"] for s in O.sinais(texto, nomes)}


def test_controle_positivo_verba_variavel_que_domina_a_nota():
    (s,) = [x for x in O.sinais(CWR) if x["tipo"] == "verba"]
    assert s["razao"] == 0.7861
    (s,) = [x for x in O.sinais(GOMES) if x["tipo"] == "verba"]
    assert s["razao"] == 0.923


def test_folha_sem_local():
    assert "sem_local" in _tipos(CWR)
    assert "sem_local" not in _tipos("O serviço foi feito na sala ? Sim. MANUTENÇÃO DO TELHADO DA SALA 12")


def test_servico_fatiado_em_medicoes():
    assert "dividido" in _tipos(CARTA)
    (s,) = [x for x in O.sinais(JESBAN) if x["tipo"] == "percentuais"]
    assert s["percentuais"] == [45, 45, 10] and s["fecha_100"]


def test_contratada_comparada_com_ela_mesma():
    nomes = ("ENGE-WALL CONSTRUÇÕES LTDA.", "GOMES & PINHO CONSTRUCOES LTDA")
    assert "consigo" in _tipos(GOMES, nomes)
    assert "consigo" not in _tipos(GOMES, ("GOMES & PINHO CONSTRUCOES LTDA",)), "um nome só não prova a comparação consigo"
    assert "consigo" not in _tipos("TOTAL CONTRATADO GOMES E PINHO TOTAL ESTIMADO OUTRA EMPRESA", nomes)


def test_grau_um_sinal_so_nao_vira_achado_salvo_verba_extrema():
    assert O.grau(O.sinais(GOMES + " " + CARTA)) == "forte"
    assert O.grau(O.sinais(CWR)) == "medio"
    assert O.grau(O.sinais(JESBAN)) == "medio"
    assert O.grau(O.sinais(CARTA)) == "medio"


def test_controle_negativo_contrato_regular_com_verba_de_56_por_cento():
    # contrato 390/2022: a verba já nascia em 56% da mensalidade; sozinha não prova obra
    t = "Total Mensal mão de obra R$ 168.304,60 Verba Variável + BDI R$ 210.703,90 Total mensal R$ 379.008,50"
    assert _tipos(t) == {"verba"} and O.grau(O.sinais(t)) is None


def test_negativo_manutencao_sem_obra():
    t = ("Total Mensal mão de obra R$ 300.000,00 Verba Variável + BDI R$ 60.000,00 Total mensal R$ 360.000,00. ESTÁ SENDO COBRADO O VALOR TOTAL. "
         "O contrato foi dividido em lotes; medição de 100% do serviço.")
    assert O.sinais(t) == []


def test_verba_nos_outros_formatos_reais():
    # RC, planilha 75255427 (080002/010498/2024): sem «total mensal» entre a verba e o total; a equipe confirma a conta
    rc = "TOTAL GERAL Em R$ R$ 39.762,60 100,00% Verba variavel R$ 179.554,96 BDI 25,32% Verba variavel + BDI R$ 225.018,27 R$ 264.780,87 Total"
    assert O.sinais(rc)[0]["razao"] == 0.8498
    # sem a equipe no texto a conta não fecha: o número seguinte pode ser qualquer coisa
    assert O.sinais("Verba variavel + BDI R$ 225.018,27 R$ 264.780,87 Total") == []
    # nota que lista a mão de obra fixa e o total da medição (080002/006610/2025 e 008964/2024)
    nf = ("VALOR FIXO DE MÃO DE OBRA: R$ 100.000,00 VERBA VARIÁVEL MATERIAL: R$ 300.000,00 BDI (24%): R$ 72.000,00 TOTAL MEDIÇÃO DO MÊS: "
          "R$ 472.000,00")
    assert O.sinais(nf)[0]["razao"] == 0.7881


def test_planilha_de_outro_processo_nao_e_verba_desta_nota():
    # 080002/017334/2025, doc 106404283: contrato de outra empresa, juntado como pesquisa de preço
    assert O.de_pesquisa("Pesquisa Processo SEI-080007/004827/2022 - Parte 1 (106404283)")
    assert O.de_pesquisa("Proposta SOLUTIONS - LOTE 1 (117645748)")
    assert not O.de_pesquisa("Planilha de Custos (106405956)")
