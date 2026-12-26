# -*- coding: utf-8 -*-
"""obra_iniciada_antes_do_empenho — LASC e ENEX (DER) e boletim da EMOP."""
from datetime import date

from compliance_agent.padroes.obra_iniciada_antes_do_empenho import inicio_declarado, julgar, primeiro_empenho

COBERTURA = {("044100", 2025, m): 50 for m in range(1, 13)}


def _ne(num, data, tipo="", credor="36295162000141", status="Contabilizado"):
    return {"numero": num, "ug": "044100", "data": data, "valor": 50000.0, "tipo": tipo, "credor": credor, "status": status}


def test_positivo_lasc_ordem_de_inicio_antes_do_empenho():
    """SEI-330002/043129/2025, doc 116585074; empenho 2025NE01660, de 16/09/2025."""
    i = inicio_declarado("Prazo: 12 (Doze) Meses\n\nContrato: 027/2025\n\nInício: 11/09/2025\n\nTérmino: 11/09/2026")
    assert i == date(2025, 9, 11)
    grau, ne = julgar(i, [_ne("2025NE01774", "01/10/2025"), _ne("2025NE01660", "16/09/2025")], date(2025, 9, 2), COBERTURA)
    assert (grau, ne["numero"]) == ("forte", "2025NE01660")


def test_negativo_empenho_no_dia_do_inicio():
    """DER, SEI-330002/027922/2024: início, contrato e empenho em 13/03/2025."""
    assert julgar(date(2025, 3, 13), [_ne("2025NE00288", "13/03/2025")], date(2025, 3, 13), COBERTURA)[0] == "empenho_previo"


def test_empenho_anulado_depois_ainda_conta_como_previo():
    linhas = [_ne("2025NE00100", "01/09/2025"), _ne("2025NE00900", "20/12/2025", "Anulação"), _ne("2025NE00800", "01/12/2025")]
    assert primeiro_empenho(linhas)["numero"] == "2025NE00100"
    assert julgar(date(2025, 9, 11), linhas, date(2025, 9, 2), COBERTURA)[0] == "empenho_previo"


def test_sem_cobertura_nao_vira_achado():
    """Início ou contrato em 2024, quando a unidade não tem empenho na base: INDISPONÍVEL."""
    linhas = [_ne("2025NE00294", "13/03/2025")]
    assert julgar(date(2024, 7, 3), linhas, date(2024, 6, 1), COBERTURA)[0] == "sem_cobertura"
    assert julgar(date(2025, 3, 3), linhas, date(2024, 11, 21), COBERTURA)[0] == "sem_cobertura"
    assert julgar(date(2025, 9, 11), [], date(2025, 9, 2), COBERTURA) == ("sem_empenho_na_base", None)


def test_rebaixa_poucos_dias_contrato_sem_data_e_janeiro():
    linhas = [_ne("2025NE01660", "16/09/2025")]
    assert julgar(date(2025, 9, 14), linhas, date(2025, 9, 2), COBERTURA)[0] == "medio"
    assert julgar(date(2025, 9, 1), linhas, None, COBERTURA)[0] == "medio"
    assert julgar(date(2025, 1, 6), linhas, date(2025, 1, 2), COBERTURA)[0] == "fraco"


def test_le_as_formas_da_emop_e_recusa_data_impossivel():
    assert inicio_declarado("DATA DE INICIO DATA DE TÉRMINO % VAR. CONTRATUAL 18/12/25 16/06/26") == date(2025, 12, 18)
    assert inicio_declarado("RELATÓRIO DE CONCLUSÃO DE OBRA Obra iniciada: 07/04/2025") == date(2025, 4, 7)
    assert inicio_declarado("INICIO....: 08/07/2025") == date(2025, 7, 8)
    assert inicio_declarado("DATA INÍCIO: 31/02/2025") is None
    assert inicio_declarado("Vigência do contrato: 01/01/2025 a 31/12/2025") is None
