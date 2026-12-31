# -*- coding: utf-8 -*-
"""medicao_acima_do_ritmo — SEHIS × Velloso, EMOP × FB Chaves, SEIOP (MIS, Lytorânea) e a Ponte do Pilar como controle regular."""
from datetime import date

from compliance_agent.padroes import medicao_acima_do_ritmo as M

VELLOSO = ("1 16/06/2026 Á 30/06/2026 034/26 Prazo: dias % Saldo Antes Medido Saldo Atual Acumul Medido Saldo Acumulado Medido "
           "8.048.652,11 6.500.021,75 1.548.630,31 6.500.021,75 80,76% Geral")
EMOP = ("CRONOGRAMA DE DESEMBOLSO PRAZO DIAS: 240 MES % PREVISAO 08/2025 11,77 292.863,84 0,00 1.996.798,95 80,25 "
        "09/2025 10,36 257.779,90 0,00 0,00 0,00 10/2025 13,78 342.877,12 0,00 0,00 0,00")
MIS = ("Prazo: 467 (quatrocentos e sessenta e sete) dias corridos. Valor do contrato: R$ 74.609.626,59 Relatório de medições: "
       "14ª MEDIÇÃO 21/09/2025 à 20/10/2025 R$ 4.527.612,82 15ª MEDIÇÃO 21/11/2025 à 17/12/2025 R$18.272.472,28")
NOTA = ("Total medido R$ {} correspondente a {}% do contrato e, de acordo com o cronograma, a obra deveria ter um acumulado de R$ {} "
        "(por extenso) correspondente a {}% do contrato.")


def test_positivo_boletim_da_sehis_com_prazo_da_ordem_de_inicio():
    r = M.ler(VELLOSO)
    assert r["valor"] == 8048652.06 and r["prazo"] is None
    assert M.ler("EMPRESA CONTRATADA X PRAZO 12 MESES VIGÊNCIA")["prazo"] == 360
    a = M.julgar(r["medicoes"], r["valor"], 360)
    assert a["grau"] == "forte" and a["dias"] == 15 and round(a["fatia"], 4) == 0.8076


def test_positivo_cronograma_da_emop():
    e = M.julgar_emop(M.ler(EMOP)["emop"])
    assert (e["grau"], e["mes"], e["executado"], e["previsto"]) == ("forte", "08/2025", 80.25, 11.77)


def test_positivo_medio_com_valor_e_prazo_do_proprio_documento():
    r = M.ler(MIS)
    k = (date(2025, 11, 21), date(2025, 12, 17))
    a = M.julgar(r["medicoes"], 80e6, 300, {k: (r["valor"], r["prazo"])})
    assert a["grau"] == "medio" and a["prazo"] == 467 and a["medido"] == 18272472.28


def test_positivo_quitandinha_metade_da_obra_em_sete_dias():
    """SEI-330001/002080/2025, 121784427: o valor vem antes do período e o total do contrato, com uma casa decimal."""
    r = M.ler("Total do contrato: R$ 27.434.724,0 Prazo da obra: 240 dias corridos (121004829) Relatório de medições: Medição 01 Medição 01: "
              "R$ 13.791.452,86 1ª Medição R$ 13.791.452,86 15/12/2025 a 21/12/2025 O total medido é de R$ 13.791.452,86")
    a = M.julgar(r["medicoes"], r["valor"], r["prazo"])
    assert (a["grau"], a["dias"], a["prazo"], round(a["fatia"], 4)) == ("forte", 7, 240, 0.5027)


def test_negativo_valor_depois_do_periodo_nao_vira_o_da_medicao_seguinte():
    r = M.ler("14ª MEDIÇÃO R$ 100,00 21/09/2025 à 20/10/2025 R$ 4.527.612,82")
    assert list(r["medicoes"].values()) == [4527612.82]


def test_positivo_a_fiscalizacao_escreve_o_previsto_e_o_executado():
    """SEI-330001/000577/2025, 98789830."""
    r = M.ler(NOTA.format("58.832.417,05", "63,10", "6.471.741,27", "6,94"))
    assert M.julgar_declarado(r["declarado"])["grau"] == "forte"


def test_negativo_ponte_do_pilar_abaixo_do_cronograma():
    """SEI-330001/001005/2024, 78630277: 33,09% medidos contra 34,95% previstos."""
    r = M.ler(NOTA.format("11.836.401,26", "33,09", "12.501.217,00", "34,95"))
    assert r["declarado"] == [(33.09, 34.95)] and M.julgar_declarado(r["declarado"]) is None


def test_negativo_medicao_no_ritmo_e_serie_mal_lida():
    k = (date(2025, 1, 1), date(2025, 1, 31))
    assert M.julgar({k: 250000.0}, 1e6, 120) is None, "25% em 31 dos 120 dias é o ritmo do contrato"
    assert M.julgar({k: 900000.0, (date(2025, 2, 1), date(2025, 2, 28)): 900000.0}, 1e6, 360) is None, "soma maior que o contrato"
    assert M.julgar({k: 500000.0}, 1e6, None) is None, "sem prazo e sem histórico não se julga"


def test_negativo_quadro_resumo_poe_o_acumulado_ao_lado_do_periodo():
    """31/12/2026, SEI-510001/001210/2026, doc 23 (146498734): a 8ª medição foi de R$ 5.386,23; os R$ 4,8 milhões são o acumulado."""
    t = "CONTRATO: 014/2026 01/10/2026 a 31/10/2026 R$ 4.872.984,20 Total do Saldo R$ 3.010.025,96 Sendo o valor devido à empresa"
    assert M.ler(t)["medicoes"] == {}
    t = "2ª Medição: Período 01/12/2025 à 15/12/2025, no valor de R$ 14.638.302,21 (Quatorze milhões"
    assert list(M.ler(t)["medicoes"].values()) == [14638302.21]
