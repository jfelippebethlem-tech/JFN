# -*- coding: utf-8 -*-
"""mesma_pessoa_atesta_e_autoriza — quem declarou o serviço recebido é quem, sozinho, mandou pagar. Nomes inventados."""
from datetime import date

import pytest

from compliance_agent.padroes import mesma_pessoa_atesta_e_autoriza as P

AT = ("Atestamos que os serviços da 7ª medição, período de 01/04 a 30/04/2026, contrato nº 016/2023, foram executados de acordo com as especificações. Documento assinado eletronicamente por Fulana Alfa, Assistente, em 08/05/2026, "
      "às 10:00, conforme horário oficial. Documento assinado eletronicamente por Beltrano Beta, Secretário de Estado, em 09/05/2026, às 13:15, conforme horário oficial.")
AU = ("À COOFIN, AUTORIZO o pagamento da despesa e a emissão da Programação de Desembolso referente a Liquidação de Despesa. Documento assinado eletronicamente por Beltrano Beta, Secretário de Estado, em 11/05/2026, às 09:00, conforme horário oficial.")
OB = [{"numero": "2026OB1", "dia": date(2026, 5, 14), "valor": 725920.25}, {"numero": "2026OB0", "dia": date(2026, 2, 26), "valor": 512966.20}]


def _j(at=AT, au=AU, obs=OB):
    a, b = P.ler(at, "atesto"), P.ler(au, "autorizo")
    return P.julgar([{**a, "doc": "doc 60"}] if a else [], [{**b, "doc": "doc 70"}] if b else [], obs)


def test_positivo_secretario_assina_o_atesto_e_manda_pagar_dois_dias_depois():
    (r,) = _j()
    assert (r["grau"], r["dias"], r["cargo_autorizo"], r["outros_no_atesto"]) == ("medio", 2, "secretario de estado", 1)      # dois fiscais também atestaram
    assert [o["numero"] for o in r["obs"]] == ["2026OB1"]


def test_forte_quando_ninguem_mais_atestou():
    so_ele = "Atestamos" + AT.split("Atestamos")[1].replace("Documento assinado eletronicamente por Fulana Alfa, Assistente, em 08/05/2026, às 10:00, conforme horário oficial. ", "")
    assert _j(at=so_ele)[0]["grau"] == "forte"


@pytest.mark.parametrize("at,au", [
    (AT, AU.replace("Beltrano Beta", "Sicrano Gama")),                                                                     # pessoas diferentes
    (AT, AU + " Documento assinado eletronicamente por Sicrano Gama, Secretário de Estado, em 11/05/2026, às 10:00."),      # a autoridade também assinou: o outro só preparou
    (AT, AU.replace("11/05/2026", "05/05/2026")),                                                                          # atesto de depois: é de outra medição (SEI-020001/000459/2026)
    (AT, AU.replace("11/05/2026", "11/09/2026")),                                                                          # outro mês, outra nota
    (AT, AU.replace("AUTORIZO o pagamento", "restituo, após solicitação de reforço e autorizo (141140438), para pagamento")),   # narra o autorizo de outro
    (AT.replace("Atestamos que", "Encaminho o atesto de que"), AU),                                                        # não atesta
])
def test_negativos(at, au):
    assert _j(at, au) == []


def test_o_atesto_mais_recente_e_de_outra_nota_assinado_por_outros():
    """SEI-020001/001235/2025: a autorização de 25/03 é da NF 244649, atestada por outros; a autoridade só assinara o atesto da NF 244177."""
    outro = P.ler(AT.replace("Beltrano Beta", "Sicrano Gama").replace("08/05", "10/05").replace("09/05", "10/05"), "atesto")
    assert P.julgar([{**P.ler(AT, "atesto"), "doc": "a"}, {**outro, "doc": "b"}], [{**P.ler(AU, "autorizo"), "doc": "c"}], OB) == []


def test_sem_ob_depois_da_autorizacao_nao_acende():
    assert _j(obs=OB[1:]) == []


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert P.ID in R.ASSUNTO["X4"]
