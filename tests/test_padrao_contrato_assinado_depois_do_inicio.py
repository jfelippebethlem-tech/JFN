# -*- coding: utf-8 -*-
"""contrato_assinado_depois_do_inicio — o próprio extrato do Diário diz que o prazo começou antes da assinatura."""
from datetime import date

import pytest

from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import contrato_assinado_depois_do_inicio as P

UERJ = ("I N S T R U M E N TO : Contrato 133/2026. PA R T E S : UERJ e NOTORIO REPR. E SERV. EM GERAL LTDA. O B J E TO : Prestação de serviços de produção e distribuição de refeições para o CAp-UERJ. "
        "PRAZO: 1 ano, contado a partir de 07/04/2026, limitado ao período necessário à contratação regular. VA L O R : R$ 6.498.488,64. DATA DA A S S I N AT U R A : 05/08/2026. Processo nº SEI-260007/004424/2026.")
OB = {"numero": "2026OB1", "dia": date(2026, 6, 1), "valor": 500000.0}


def _ler(t):
    return P.ler(E.extratos(t)[0])


def test_positivo_prazo_comecou_120_dias_antes_da_assinatura():
    r = _ler(UERJ)
    assert (r["inicio"], r["dias"]) == (date(2026, 4, 7), 120)
    assert P.julgar(r, [OB]) == ("forte", [OB])                                       # pagou antes de haver contrato
    assert P.julgar(r, []) == ("medio", []) and P.julgar(r, [{**OB, "dia": date(2026, 9, 1)}]) == ("medio", [])
    assert P.julgar({**r, "dias": 12}, [])[0] == "fraco"


def test_positivo_retroagindo_efeitos_na_assinatura():
    t = ("INSTRUMENTO: Contrato nº 002/2024. PARTES: UENF e CEG RIO S/A. OBJETO: Fornecimento de gás natural canalizado. VALOR: R$ 132.791,33. PRAZO: 120 (cento e vinte) meses. DATA DA ASSINATURA: 19/08/2025, "
         "retroagindo seus efeitos a contar de 02/01/2024. FUNDAMENTO: Lei nº 14.133/2021. PROCESSO Nº SEI-260009/000225/2024.")
    r = _ler(t)
    assert r["inicio"] == date(2024, 1, 2) and P.julgar(r, [{**OB, "dia": date(2024, 5, 1)}])[0] == "medio"      # concessionária: contrato de adesão


@pytest.mark.parametrize("de,para", [
    ("1 ano, contado a partir de 07/04/2026", "1 ano, contado a partir de 07/04/2026, desde que posterior à data de publicação do extrato"),
    ("1 ano, contado a partir de 07/04/2026", "1 ano, contado da publicação, na forma da Lei nº 14.133, de 1º de abril de 2021"),
    ("1 ano, contado a partir de 07/04/2026", "1 ano, contado a partir de 05/08/2026"),
    ("1 ano, contado a partir de 07/04/2026", "1 ano, contado a partir de 01/08/2026"),          # menos de dez dias
    ("1 ano, contado a partir de 07/04/2026", "05/08/2025 a 05/08/2028"),                        # mesmo dia e mês, um ano antes: ano digitado errado
    ("1 ano, contado a partir de 07/04/2026", "1 ano, contado a partir de 07/04/2016"),          # dez anos: erro de digitação
    ("1 ano, contado a partir de 07/04/2026", "De 07/04/2026 a 06/04/2027, em continuidade ao Contrato nº 126/2024, com início da execução pela contratada em 06/08/2026"),
    ("1 ano, contado a partir de 07/04/2026", "180 dias contados a partir de 07/04/2026, iniciando-se o prazo de vigência contratual no dia 06/08/2026"),
    ("NOTORIO REPR. E SERV. EM GERAL LTDA", "FULANA DE TAL"),                                     # pessoa física: vaga de garagem, imóvel
    ("Contrato 133/2026", "2º Termo Aditivo ao Contrato 133/2026"),
    ("Contrato 133/2026", "Termo de Rerratificação ao Contrato 133/2026"),
    ("Contrato 133/2026", "Contrato de Estágio 133/2026"),
    ("Prestação de serviços de produção", "O presente Termo de Apostilamento tem por objetivo a alteração da prestação"),
])
def test_negativos(de, para):
    assert _ler(UERJ.replace(de, para)) is None


def test_assinatura_depois_da_publicacao_e_erro_do_extrato():
    """JUCERJA, 13/06/2024: o extrato saiu seis meses antes da data de assinatura que ele mesmo traz."""
    x = {**E.extratos(UERJ)[0], "publicado": date(2026, 6, 1)}
    assert P.ler(x) is None and P.ler({**x, "publicado": date(2026, 8, 14)}) and P.ler({**x, "publicado": date(2027, 8, 14)}) is None


def test_republicacao_corrigida_vale_no_lugar_da_primeira():
    a = {**E.extratos(UERJ)[0], "publicado": date(2026, 8, 14)}
    b = {**E.extratos(UERJ.replace("07/04/2026", "05/08/2026"))[0], "publicado": date(2026, 8, 20)}
    assert E.ultimos([b, a]) == [b]


def test_extrato_que_confessa_a_execucao_antes_da_assinatura_e_forte_mesmo_sem_ob():
    """CEDAE × CTIS, contrato 146/2022: «contados a partir do dia 20 de Agosto de 2022, antes da assinatura do contrato em virtude da situação de emergência»."""
    r = _ler(UERJ.replace("1 ano, contado a partir de 07/04/2026", "180 (cento e oitenta) dias contados a partir do dia 7 de abril de 2026, antes da assinatura do contrato em virtude da situação de emergência"))
    assert P.julgar(r, []) == ("forte", [])


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert all(P.ID in R.ASSUNTO[a] for a in ("C3", "O4"))
