# -*- coding: utf-8 -*-
"""prorrogacao_assinada_depois_do_fim — pelo extrato do Diário, a prorrogação foi assinada com o novo período já correndo."""
from datetime import date

import pytest

from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import prorrogacao_assinada_depois_do_fim as P

T = ("INSTRUMENTO: 2º Termo Aditivo ao Contrato nº 028/2022. PARTES: Secretaria X e a Empresa Alfa Vigilância Ltda. OBJETO: Prorrogação do prazo de vigência do Contrato nº 028/2022, de vigilância, "
     "por 12 (doze) meses, a contar de 01/03/2025. VALOR: R$ 1.000.000,00. DATA DA ASSINATURA: 15/04/2025. FUNDAMENTO: art. 57, II, da Lei nº 8.666/93. PROCESSO Nº SEI-120001/000001/2022.")


def _ler(t):
    return P.ler(E.extratos(t)[0])


def test_positivo_quarenta_e_cinco_dias_depois():
    r = _ler(T)
    assert (r["inicio"], r["dias"], P.julgar(r)) == (date(2025, 3, 1), 45, "forte")
    assert P.julgar({**r, "dias": 20}) == "medio" and P.julgar({**r, "dias": 4}) == "fraco"


@pytest.mark.parametrize("de,para", [
    ("01/03/2025", "15/04/2025"), ("01/03/2025", "01/03/2022"),                                             # no dia; início do contrato original
    ("Prorrogação do prazo de vigência", "Reajuste"), ("2º Termo Aditivo", "Apostilamento"),
    ("de vigilância", "de execução de obra de contenção"),                                                   # escopo: art. 111
    ("a contar de 01/03/2025", "a contar de 01/03/2025, desde que posterior à publicação"),
    ("por 12 (doze) meses, a contar de 01/03/2025", "por 12 meses e reajuste de 5,32% pelo IPCA, com efeitos a partir de 01/03/2025"),
    ("por 12 (doze) meses, a contar de 01/03/2025", "por 24 meses e reajustar negativamente em - 7,720620%, referente ao IGP-M acumulado do período de agosto de 2022 a julho de 2023, conforme a cláusula décima do "
     "contrato e a manifestação da área técnica da autarquia, com efeitos a partir de 01/03/2025"),
    ("Prorrogação do prazo de vigência", "Prorrogação do prazo de execução"),
    ("OBJETO: Prorrogação do prazo de vigência do Contrato nº 028/2022, de vigilância, por 12 (doze) meses, a contar de 01/03/2025.",
     "OBJETO: Prorrogação do prazo de execução do Contrato. PRAZO: 120 dias corridos, a partir de 01/03/2025."),
    ("de vigilância", "de locação de imóvel"), ("art. 57, II, da Lei nº 8.666/93", "art. 3º da Lei nº 8.245/1991"),
    ("a contar de 01/03/2025", "a contar de 01/03/2025, data da publicação do extrato"),
])
def test_negativos(de, para):
    assert _ler(T.replace(de, para)) is None


def test_construtora_sem_objeto_de_obra_escrito_nao_passa_de_medio():
    """UERJ × Fênix Construtora: o extrato não diz o objeto; se for obra, a vigência se estende até a conclusão (art. 111)."""
    assert P.julgar(_ler(T.replace("Alfa Vigilância", "Alfa Construtora"))) == "medio"


def test_reajuste_longe_da_data_nao_apaga_a_prorrogacao():
    assert _ler(T.replace("a contar de 01/03/2025.", "a contar de 01/03/2025, e concessão de reajuste pelo IPCA."))["dias"] == 45


def test_o_mesmo_termo_assinado_antes_cobre_o_intervalo():
    """CBMERJ, contrato 49/2022: o 3º termo saiu em 26/05/2025, assinado no último dia do contrato, e de novo em 15/09/2025 com outro valor."""
    r = _ler(T)
    antes = E.extratos(T.replace("15/04/2025", "28/02/2025"))[0]
    assert P.coberto(r, [antes, r]) and not P.coberto(r, [r]) and not P.coberto(r, [{**antes, "contrato": "99/2022"}])
    assert not P.coberto(r, [E.extratos(T.replace("15/04/2025", "28/02/2024").replace("2º Termo", "1º Termo").replace("01/03/2025", "01/03/2024"))[0]])


def test_outro_extrato_do_contrato_diz_que_e_obra():
    r = _ler(T)
    obra = E.extratos(T.replace("2º Termo Aditivo ao Contrato", "Contrato").replace("de vigilância", "de instalação de equipamentos"))[0]
    assert P.julgar(r, [obra]) == "medio" and P.julgar(r, [{**obra, "contrato": "99/2022"}]) == "forte"


def test_instalado_no_predio_nao_e_obra():
    r = _ler(T)
    assert P.julgar(r, [E.extratos(T.replace("2º Termo Aditivo ao Contrato", "Contrato").replace("de vigilância", "de manutenção de elevadores instalados no campus"))[0]]) == "forte"


def test_conta_da_vigencia_e_nao_do_prazo_de_execucao():
    """UERJ, contrato 21/2023: execução desde 18/05/2024, vigência desde 04/07/2024, termo assinado em 18/07/2024: são 14 dias, não 61."""
    r = _ler(T.replace("Prorrogação do prazo de vigência do Contrato nº 028/2022, de vigilância, por 12 (doze) meses, a contar de 01/03/2025", "Fica prorrogado por mais 120 dias o prazo de execução contratual, sendo o novo "
                       "período contado de 01/02/2025 a 31/05/2025, e por mais 120 dias o prazo de vigência contratual, sendo o novo período contado de 01/04/2025 a 29/07/2025"))
    assert (r["inicio"], r["dias"]) == (date(2025, 4, 1), 14)


def test_republicacao_que_move_o_inicio_para_a_assinatura():
    """CBMERJ, contrato 77/2023: publicado com início em 01/07/2024 e corrigido, dias depois, para 14/07/2024, o dia da assinatura."""
    r = {**_ler(T), "publicado": date(2025, 4, 20)}
    novo = {**E.extratos(T.replace("01/03/2025", "15/04/2025"))[0], "publicado": date(2025, 5, 2)}
    assert P.coberto(r, [novo]) and not P.coberto(r, [{**novo, "publicado": date(2025, 4, 18)}])


def test_termo_anterior_ainda_cobria_o_dia_da_assinatura():
    """CBMERJ × Claro, contrato 169/2022: todos os períodos começam em 28/12; o 3º termo, de 16/12/2025, saiu «a contar de 28/11/2025»."""
    r = _ler(T)
    anterior = E.extratos(T.replace("2º Termo", "1º Termo").replace("15/04/2025", "20/04/2024").replace("01/03/2025", "20/04/2024"))[0]
    assert P.coberto(r, [anterior])
    sem_duracao = E.extratos(T.replace("2º Termo", "1º Termo").replace("15/04/2025", "20/04/2024").replace("por 12 (doze) meses, a contar de 01/03/2025", "a contar de 20/04/2024"))[0]
    assert P.coberto(r, [sem_duracao])                                                 # sem duração escrita, conta-se um ano
    assert not P.coberto(r, [E.extratos(T.replace("2º Termo", "1º Termo").replace("15/04/2025", "01/03/2024").replace("01/03/2025", "01/03/2024"))[0]])


def test_extrato_com_cabecalho_de_contrato_e_objeto_de_prorrogacao():
    """DEGASE, 30/01/2026: «INSTRUMENTO: Contrato nº 004/2023 … objeto a prorrogação do prazo de vigência»."""
    assert _ler(T.replace("2º Termo Aditivo ao Contrato", "Contrato"))["dias"] == 45


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert all(P.ID in R.ASSUNTO[a] for a in ("J5", "O4"))


def test_construtora_com_o_nome_partido_pela_linha_do_jornal():
    """UERJ 65/2021: «ECOLD CLIMATIZAÇÃO E SERVIÇOS DE ENGE- NHARIA LTDA»."""
    r = _ler(T)
    assert P.julgar({**r, "dias": 60, "partes": "UERJ e ECOLD CLIMATIZAÇÃO E SERVIÇOS DE ENGE- NHARIA LTDA"}) == "medio"
