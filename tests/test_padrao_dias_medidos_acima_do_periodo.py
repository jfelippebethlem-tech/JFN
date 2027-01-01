# -*- coding: utf-8 -*-
"""dias_medidos_acima_do_periodo — SEI-330003/000737/2026: período de 12 dias e administração da obra medida com 17 dias úteis, mês cheio."""
from compliance_agent.padroes import dias_medidos_acima_do_periodo as M

PLAN = ("PERÍODO CONSIDERADO PARA MEDIÇÃO INICIO DO PERÍODO FINAL DO PERÍODO DIAS PERIODO {} {} {} DIAS UTEIS MEDIDOS / DIAS UTEIS MÊS = % {} / {} = {}% "
        "1.1.1 05.105.0132-A MES 1,00 ITEM QTD X DIAS/MÊS = TOTAL")


def test_positivo_dezessete_dias_em_periodo_de_doze():
    (r,) = M.ler(PLAN.format("17/02/2026", "28/02/2026", 12, 17, 17, "100,00"))
    assert (r["dias"], r["medidos"]) == (12, 17)
    assert M.grau(r, M.periodos("ATESTADO Período de Execução 21/02/2026 a 28/02/2026")) == "forte"
    assert M.grau(r, M.periodos("período de execução: 21/02/2026 A 28/02/2026, emitida em 03/03/2026")) == "forte"
    assert M.grau(r, []) == "medio", "só a planilha diz que o período é curto"
    assert M.grau(r, M.periodos("Período de execução de 01/02/2026 a 28/02/2026")) == "medio", "o atestado cobre o mês todo"


def test_negativo_mes_inteiro_rateio_e_data_impossivel():
    assert M.ler(PLAN.format("01/06/2025", "30/06/2025", 30, 21, 21, "100,00")) == []
    assert M.ler(PLAN.format("01/01/2026", "31/01/2026", 31, 31, 31, "100,00")) == []
    assert M.ler(PLAN.format("01/02/2025", "20/02/2025", 20, 6, 20, "30,00")) == []
    assert M.ler(PLAN.format("01/06/2025", "29/06/2025", 29, 30, 30, "100,00")) == [], "mês comercial de 30 dias"
    assert M.ler(PLAN.format("01/06/2025", "31/06/2025", 31, 40, 40, "100,00")) == []
    assert M.ler(PLAN.format("28/02/2026", "17/02/2026", 12, 17, 17, "100,00")) == []
