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


MAQ = "02.01 19.005.0012-2 H 254,80 DIAS X H/DIA X QNT X %  PRODUÇÃO X MÊS EPF QUANT. {0} X 8 X 1 X 65,00% X 1 = H 254,80 PBI QUANT. 0 X 8 X 1 X 65,00% X 1 = H - M QUANT. {0} x 8 X 2 X 35,00% X 1 = H - "
PERIODO = "oriunda do Contrato nº 011/2023, referente ao período de {} a {}, foram executados"


def test_positivo_maquina_medida_por_mais_dias_do_que_o_periodo():
    """SEI-020001/000518/2026: 124231987 mede 49 dias de 8 h por máquina; planilha, nota e atestado dizem 05/01 a 30/01/2026, 26 dias."""
    r = M.julgar_maquinas(MAQ.format(49), [PERIODO.format("05/01/2026", "30/01/2026")], [PERIODO.format("05/01/2026", "30/01/2026")])
    assert (r["dias"], r["medidos"], r["horas_a_mais"], r["grau"]) == (26, 49, 248.4, "forte")
    assert M.julgar_maquinas(MAQ.format(30), ["período de 04/05 a 031/05/2026"], [])["grau"] == "medio"          # só a planilha; 020001/001898/2026


def test_negativo_maquina_dentro_do_periodo():
    p = PERIODO.format("05/03/2026", "01/04/2026")
    assert M.julgar_maquinas(MAQ.format(27), [p], [p]) is None                                                      # 020001/000464/2026
    assert M.julgar_maquinas(MAQ.format(29), [p], [p]) is None                                                      # folga de um dia
    assert M.julgar_maquinas(MAQ.format(45), ["11/08/2025 à 09/09/2025 10/09/2025 à 20/10/2025"], [p]) is None      # 020001/000957/2025: duas medições juntas
    assert M.julgar_maquinas(MAQ.format(49), ["sem data"], []) is None
    assert M.julgar_maquinas("QUANT. 49 X 8 X 1 X 65,00% X 1", [p], [p]) is None                                    # sem o título «DIAS X H/DIA»
    assert M.julgar_maquinas(MAQ.format(49), ["Prazo 12/03/2024 a 12/03/2025", p], [p])["dias"] == 28               # o prazo do contrato não é a medição
