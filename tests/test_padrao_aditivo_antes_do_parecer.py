# -*- coding: utf-8 -*-
"""aditivo_antes_do_parecer — INEA × RTC e FUNARJ; minuta da Vibra e termo dos Correios são os controles regulares."""
from datetime import datetime

from compliance_agent.padroes import aditivo_antes_do_parecer as M

ASS = "Documento assinado eletronicamente por Fulano de Tal, {}, em {}, às {}, conforme horário oficial de Brasília"
RTC = "SEGUNDO TERMO ADITIVO AO CONTRATO INEA 23/2022 CLÁUSULA PRIMEIRA " + ASS.format("Usuário Externo", "09/08/2024", "15:03") + " " + ASS.format("Diretor", "09/08/2024", "16:12")
PARECER_RTC = ("INSTITUTO ESTADUAL DO AMBIENTE PARECER Nº 207/2024/INEA/GERCON Segundo Termo Aditivo. Serviço Contínuo. Prorrogação de Prazo. Sr. Procurador Chefe em Exercício, "
               + ASS.format("Procurador", "22/08/2024", "10:50") + " " + ASS.format("Gerente", "22/08/2024", "11:24"))


def test_positivo_inea_rtc_treze_dias_antes():
    """SEI-070002/008296/2022, 80658361 × 81537222."""
    a, p = M.assinaturas(RTC), M.ler_parecer(PARECER_RTC)
    assert M.firmado(a) and p["ordinal"] == 2 and M.ordinais(RTC) == {2}
    r = M.julgar(a["ultima"], 2, [p])
    assert (r["grau"], r["dias"]) == ("forte", 13)


def test_positivo_medio_sem_ordinal():
    """SEI-180002/001293/2026 (FUNARJ), 145901102 × 147186788: termo de 06/11/2026, parecer de 24/11/2026 sem ordinal."""
    r = M.julgar(datetime(2026, 11, 6, 17, 39), None, [{"em": datetime(2026, 11, 24, 11, 55), "ordinal": None}])
    assert (r["grau"], r["dias"]) == ("medio", 18)


def test_negativo_minuta_e_termo_pre_assinado():
    vibra = M.assinaturas(ASS.format("Oficial Administrativo", "29/05/2024", "16:50"))
    assert not M.firmado(vibra), "SEI-270131/000550/2023, 75774446: só quem redigiu assinou, é a minuta"
    correios = M.assinaturas(ASS.format("Usuário Externo", "14/09/2022", "10:00") + " " + ASS.format("Gerente - G1", "19/09/2022", "17:24"))
    assert not M.firmado(correios), "SEI-270131/000157/2022, 42143791: os Correios pré-assinam; falta a autoridade do órgão"


def test_negativo_parecer_anterior_ou_de_outro_termo():
    termo = datetime(2024, 8, 9, 16, 12)
    antes, depois = {"em": datetime(2024, 8, 1), "ordinal": 2}, {"em": datetime(2024, 8, 22), "ordinal": 2}
    assert M.julgar(termo, 2, [antes, depois]) is None
    assert M.julgar(termo, 1, [depois]) is None, "o parecer é do termo seguinte"
    assert M.julgar(termo, None, [{"em": datetime(2025, 8, 9), "ordinal": 2}]) is None


def test_negativo_parecer_de_apostila_de_distrato_e_do_fiscal():
    a = ASS.format("Procurador", "14/08/2025", "12:06")
    assert M.ler_parecer("Assessoria Jurídica TERCEIRO TERMO DE APOSTILAMENTO AO CONTRATO N.º 09/2023; Segundo Termo Aditivo, Indexador nº 99013607 " + a) is None
    assert M.ler_parecer("Assessoria Jurídica ANÁLISE DE TERMO DE DISTRATO AO CONTRATO; Primeiro Termo Aditivo " + a) is None
    assert M.ler_parecer("Parecer 21: a equipe de fiscalização não sugere glosa; termo aditivo " + ASS.format("Assessora", "19/04/2024", "14:41")) is None


def test_negativo_data_de_assinatura_impossivel_nao_conta():
    assert M.assinaturas(ASS.format("Procurador", "22/08/2222", "10:50")) is None
