# -*- coding: utf-8 -*-
"""Testes do detector de remuneração acima do teto (CF 37 XI) — classificação honesta, sem rede."""
from __future__ import annotations

from compliance_agent import acima_do_teto as T

TETO = 50000.0  # teto fixo p/ o teste


def test_dentro_do_teto():
    assert T.classificar(40000, teto=TETO)["acima"] is False


def test_rra_retroativo_provavel():
    c = T.classificar(200000, componentes=None, teto=TETO)  # 4× teto, sem detalhe
    assert c["status"] == "RRA_RETROATIVO_PROVAVEL"


def test_verificar_sem_composicao():
    c = T.classificar(60000, componentes=None, teto=TETO)   # 1,2× teto, sem detalhe
    assert c["status"] == "VERIFICAR"


def test_indicio_supersalario_mesmo_sem_indenizatorias():
    comp = {"Vencimento": 55000, "Auxílio-alimentação (indeniz)": 8000}
    c = T.classificar(63000, componentes=comp, teto=TETO)
    assert c["status"] == "INDICIO_SUPERSALARIO"
    assert c["base_teto"] == 55000  # 63000 - 8000 indenizatório
    assert c["excesso_sobre_teto"] == 5000


def test_dentro_apos_excluir_indenizatorias():
    comp = {"Vencimento": 45000, "Férias indenizadas": 20000}
    c = T.classificar(65000, componentes=comp, teto=TETO)
    assert c["status"] == "DENTRO_APOS_EXCLUSAO"   # base 45k < teto


def test_analisar_agrega_e_e_honesto():
    regs = [
        {"nome": "A", "remuneracao_bruta": 200000},                                   # RRA
        {"nome": "B", "remuneracao_bruta": 60000},                                    # verificar
        {"nome": "C", "remuneracao_bruta": 63000, "componentes": {"Venc": 55000, "diaria indeniz": 8000}},  # indício
        {"nome": "D", "remuneracao_bruta": 30000},                                    # dentro
    ]
    r = T.analisar(regs, teto=TETO)
    assert r["n_acima_bruto"] == 3 and r["n_indicio"] == 1
    assert "não é ilegal" in r["leitura"].lower()


def test_relatorio_traz_o_porque():
    reg = {"nome": "C", "orgao": "X", "cargo": "Y", "vinculo": "EFETIVO", "competencia": "2025-01",
           "remuneracao_bruta": 63000, "componentes": {"Vencimento": 55000, "Diária (indeniz)": 8000}}
    md = T.relatorio(reg, teto=TETO)
    assert "Vencimento" in md and "não conta p/ teto" in md and "INDICIO_SUPERSALARIO" in md


def test_teto_por_competencia_segue_o_ato_de_cada_periodo():
    # 24/12/2026: a régua era só a de 2025 (46.366,19) para qualquer mês. Valores: atos citados em SUBSIDIO_STF.
    casos = {"2015-01": 33763.00, "2018-12": 33763.00, "2019-01": 39293.32, "2023-03": 39293.32, "2023-04": 41650.92,
             "2024-01": 41650.92, "2024-02": 44008.52, "2025-01": 44008.52, "2025-02": 46366.19, "2026-11": 46366.19}
    assert {c: T.teto_da_competencia(c) for c in casos} == casos
    # sem ato conferido, ou sem mês (a folha tem linha só com o ano): INDISPONÍVEL, nunca o valor de hoje
    assert [T.teto_da_competencia(c) for c in ("2014-12", "2023", "", None, "2023-13")] == [None] * 5


def test_excesso_de_2023_aparece_e_mes_sem_teto_fica_indisponivel():
    regs = [{"nome": "A", "competencia": "2023-05", "remuneracao_bruta": 43000},     # > 41.650,92 e < 46.366,19
            {"nome": "B", "competencia": "2025-05", "remuneracao_bruta": 43000},     # controle negativo: teto maior
            {"nome": "C", "competencia": "2010-05", "remuneracao_bruta": 90000}]
    r = T.analisar(regs)
    assert [(a["nome"], a["teto"]) for a in r["achados"]] == [("A", 41650.92)]
    assert r["n_teto_indisponivel"] == 1 and "INDISPONÍVEL" in r["leitura"]
    assert "41.650,92" in T.relatorio(regs[0]) and "dentro do teto" in T.relatorio(regs[1])
    assert "INDISPONÍVEL" in T.relatorio(regs[2])


def test_parametro_do_nucleo_le_a_mesma_regua():
    from compliance_agent.nucleo import parametros as P
    import inspect
    assert P.valor("teto_remuneratorio_rj") == T.TETO_CF_37_XI == 46366.19
    assert "46_366" not in inspect.getsource(P)      # uma só escrita do número
