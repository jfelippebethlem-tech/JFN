# -*- coding: utf-8 -*-
"""aditivo_absorve_outro_lote — SEAP × Seleta (SEI-210108/000153/2023, doc 873) e Cassarotti (000169/2023, doc 1985)."""
from compliance_agent.padroes import aditivo_absorve_outro_lote as P
from compliance_agent.padroes.aditivo_absorve_outro_lote import analisar_texto, grau

SELETA = ("CLÁUSULA PRIMEIRA (Do Objeto): Constitui objeto do presente instrumento a alteração\nquantitativa do Contrato nº "
          "23/2023, relativo à prestação de serviços contínuos de nutrição, com\nfundamento no inciso I, alínea b do art. 65, "
          "c/c art. 58, inciso I, da Lei nº 8.666/93.\n \nPARÁGRAFO PRIMEIRO: Ressalta-se que o presente Termo Aditivo ao "
          "Contrato nº 23/2023\ndecorre da absorção parcial do Contrato nº 14/2020, referente ao lote 12 (Penitenciária\n"
          "Industrial Esmeraldino Bandeira - EB) de modo a permitir que as\nempresas atualmente contratadas pela SEAP possam "
          "assumir a prestação dos serviços nas\nunidades prisionais abrangidas.\nPARÁGRAFO SEGUNDO: A alteração ora firmada "
          "resultará em acréscimo do objeto contratual, no\npercentual de 14,59% no quantitativo do valor inicial atualizado")


def test_positivo_seleta_absorve_lote_12():
    oc = analisar_texto(SELETA, "Contrato 23/2023 - : 5º Termo Aditivo (118932960)")
    assert oc and oc[0]["contratos_absorvidos"] == ["14/2020"] and oc[0]["lotes"] == ["12"]
    assert oc[0]["pct_declarado"] == 14.59 and grau(oc[0]) == "forte"


def test_positivo_compilacao_com_varios_contratos_absorvidos():
    t = ("CLÁUSULA PRIMEIRA: alteração quantitativa. PARÁGRAFO PRIMEIRO: Ressalta-se que o presente Termo Aditivo ao "
         "Contrato nº 25/2023 decorre da absorção parcial dos Contratos nº 07/2020, 14/2019 e 07/2019, referentes aos "
         "lotes 19, 09 e 13. acréscimo do objeto contratual, no percentual de 25%")
    oc = analisar_texto(t, "Contrato N° 18/2023 - ATÉ O 3° TERMO ADITIVO")
    assert set(oc[0]["contratos_absorvidos"]) == {"7/2020", "14/2019", "7/2019"} and grau(oc[0]) == "forte"


def test_negativo_absorcao_do_proprio_contrato():
    t = ("CLÁUSULA PRIMEIRA: alteração quantitativa do Contrato nº 23/2023, decorre da absorção parcial do Contrato nº "
         "23/2023, acréscimo no percentual de 10%")
    assert analisar_texto(t, "Contrato 23/2023 - 2º Termo Aditivo") == []


def test_negativo_acrescimo_sem_absorcao():
    t = "CLÁUSULA PRIMEIRA: alteração quantitativa do Contrato nº 23/2023, acréscimo do objeto no percentual de 25%."
    assert analisar_texto(t, "Termo Aditivo") == []


def test_negativo_absorcao_em_extrato_do_doerj():
    t = ("Termo Aditivo ao Contrato nº 23/2023 ... assinado.\nDIÁRIO OFICIAL DO ESTADO DO RIO DE JANEIRO\nEXTRATO DE "
         "TERMO ADITIVO\nINSTRUMENTO: 1º TA ao Contrato nº 9/2024. OBJETO: absorção parcial do Contrato nº 3/2021, "
         "referente ao lote 4")
    assert analisar_texto(t, "Termo Aditivo") == []


# ---- o valor do termo cobre o prazo que faltava? (Cassarotti 000169/2023 e Seleta 000153/2023) ----
_SELETA = """, referente ao lote 12. TOTAL DE REFEIÇÕES DESCRIÇÃO TOTAL DIÁRIO (DIAS ÚTEIS) TOTAL DIÁRIO (SAB/DOM/FERIADO) TOTAL MENSAL
DESJEJUM 1969 1921 60655 ALMOÇO 2037 1820 61411 JANTAR 1891 1872 58469 CEIA INTERNO 1684 1684 52204 CEIA SERVIDOR 189 189 5859 KIT LANCHE 162 180 5166 TOTAL 7932 7666 243764
quantitativo total: 243.764 refeições mensais. Refeições Preço Unitário Desjejum 2,18 Almoço 4,52 Jantar 4,52 Ceia 1,35 Ceia Servidor 1,35 Kit Lanche 2,21"""
_CASSAROTTI = """573.596 refeições mensais. Desjejum 139133,28 1,73 240.700,57 Almoço 139133,28 5,01 697.057,73 Jantar 132397,2 5,01 663.309,97
Ceia 130150,8 1,41 183.512,63 Ceia Servidor 2277,6 1,41 3.211,42 Kit Lanche 1372,8 7,74 10.625,47 Total 1.798.417,80"""


def test_seleta_custo_mensal_pela_tabela_do_termo_e_meses_cobertos():
    c = P.quantidade_e_custo(_SELETA, 1791364.07)
    assert c == {"refeicoes_mes": 243764.0, "custo_mensal": 763887.41}
    r = P.meses_cobertos(1791364.07, "2025-10-02", "2026-01-31", c)
    assert (r["meses_cobertos"], r["meses_restantes"], r["nao_cobre_o_prazo"]) == (2.3, 4.0, True)


def test_quantidade_do_termo_inteiro_dividida_pela_mensal():
    c = P.quantidade_e_custo(_CASSAROTTI, 1798417.80)
    assert round(1798417.80 / c["custo_mensal"], 2) == 0.95


def test_tabela_que_nao_bate_com_o_total_escrito_e_indisponivel():
    assert P.quantidade_e_custo(_SELETA.replace("243.764 ref", "800.163 ref"), 1791364.07) is None
    assert P.quantidade_e_custo("acréscimo de 10 postos de trabalho", 100000.0) is None
    assert P.meses_cobertos(100000.0, "2025-10-02", None, {"custo_mensal": 1.0}) is None


def test_fim_da_vigencia_pela_ultima_prorrogacao():
    t = ("fica prorrogado o prazo de vigência do contrato por 12 (doze) meses, de 01/02/2024 a 31/01/2025. "
         "fica prorrogado o prazo de vigência do contrato por 12 (doze) meses, de 01/02/2025 a 31/01/2026. ")
    assert P.fim_da_vigencia(t, "2025-10-02") == "2026-01-31"
    assert P.fim_da_vigencia(t, "2026-03-01") is None


def _medido(proc, cobre, lotes):
    return {"processo": proc, "meses_cobertos": cobre, "meses_restantes": 4.0, "nao_cobre_o_prazo": cobre < 3, "lotes_citados": lotes, "valor_do_termo": 1.0,
            "custo_mensal_novo": 1.0, "fim_da_vigencia": "2026-01-31", "prova": "", "porque": ""}


def test_lote_repartido_entre_dois_termos_soma_os_meses():
    a, b, c = _medido("A", 2.3, [8]), _medido("B", 2.8, [8]), _medido("C", 2.3, [12])
    P.repartir([a, b, c])
    assert (a["nao_cobre_o_prazo"], b["nao_cobre_o_prazo"], c["nao_cobre_o_prazo"]) == (False, False, True)
    assert "somados cobrem 5,1 meses" in a["prova"] and "não paga as unidades novas" in c["porque"]
