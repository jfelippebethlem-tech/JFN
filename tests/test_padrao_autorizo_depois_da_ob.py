# -*- coding: utf-8 -*-
"""autorizo_depois_da_ob — FES (a NL liga o despacho à OB) e DER × Omega (sem NL no despacho)."""
from datetime import date

from compliance_agent.padroes import autorizo_depois_da_ob as M

ASS = "Documento assinado eletronicamente por Fulano de Tal, Subsecretário, em {}, às 09:29, conforme horário oficial de Brasília"
FES = "À Coordenação de Execução Financeira/ SES, Autorizo a execução da programação de desembolso referente à liquidação de despesa nº {}, no valor de R$ {}. "


def _ob(nl, dia, valor, numero="2024OB19013"):
    return {"numero": numero, "nl": nl, "dia": dia, "valor": valor}


def _d(texto, doc="doc"):
    return {**M.ler(texto), "doc": doc}


def test_positivo_fes_autoriza_39_dias_depois():
    """SEI-080001/014322/2024, 91764443 × 2024OB19013."""
    d = _d(FES.format("2024NL09917", "6.000.000,00") + ASS.format("27/01/2025"))
    assert d["nls"] == {"2024NL09917"}
    (r,) = M.julgar([d], [_ob("2024NL09917", date(2024, 12, 19), 6000000.0)])
    assert (r["grau"], r["dias"]) == ("forte", 25)


def test_positivo_medio_der_omega_sem_nl():
    """SEI-330002/049477/2025, 122670510: «AUTORIZO a liquidação da despesa, com o competente pagamento», 13/01/2026; OB de 26/12/2025."""
    d = _d("Mesmo diante das recomendações, AUTORIZO a liquidação da despesa, com o competente pagamento. " + ASS.format("13/01/2026"))
    (r,) = M.julgar([d], [_ob("2025NL09999", date(2025, 12, 26), 6827354.27)])
    assert (r["grau"], r["dias"]) == ("medio", 11)


def test_negativo_autorizo_antes_ou_no_dia():
    d = _d(FES.format("2024NL09917", "6.000.000,00") + ASS.format("19/12/2024"))
    assert M.julgar([d], [_ob("2024NL09917", date(2024, 12, 19), 6000000.0)]) == []


def test_negativo_fim_de_semana_e_um_ou_dois_dias():
    """OB na sexta e assinatura na segunda, SEI-080001/039545/2025: 19 e 22/12/2025."""
    d = _d(FES.format("2025NL10033", "9.000,00") + ASS.format("22/12/2025"))
    assert M.julgar([d], [_ob("2025NL10033", date(2025, 12, 19), 9000.0)]) == []
    assert M.julgar([d], [_ob("2025NL10033", date(2025, 12, 17), 9000.0)])[0]["grau"] == "medio"


def test_negativo_despacho_repetido_vale_o_primeiro():
    """SEI-080001/019314/2024: dois despachos para a 2024NL09830; o primeiro decide."""
    cedo, tarde = (_d(FES.format("2024NL09830", "3.500.000,00") + ASS.format(x)) for x in ("16/12/2024", "10/01/2025"))
    assert M.julgar([tarde, cedo], [_ob("2024NL09830", date(2024, 12, 16), 3500000.0)]) == []


def test_negativo_sem_nl_com_pagamentos_de_varios_meses_ou_outro_valor():
    d = _d("Autorizo o pagamento da despesa, no valor de R$ 1.558,98. " + ASS.format("24/07/2026"))
    assert M.julgar([d], [_ob("2026NL1", date(2026, 7, 20), 215400.5)]) == [], "SEI-270002/002024/2026: o autorizo é do imposto, a OB é da nota"
    d = _d("Autorizo a liquidação e o pagamento. " + ASS.format("24/07/2026"))
    assert M.julgar([d], [_ob("a", date(2026, 1, 20), 1.0), _ob("b", date(2026, 7, 10), 1.0)]) == [], "processo com pagamentos de vários meses"


def test_negativo_adiantamento_e_narrativa():
    assert M.ler("Senhor responsável pelo adiantamento, AUTORIZO o pagamento do valor de R$ 20,45 aos Correios. " + ASS.format("30/10/2024")) is None
    assert M.ler("Após Autorizo do Ordenador de despesa (147364216) para fins de pagamento de multa. " + ASS.format("27/11/2026")) is None
    assert M.ler("Autorizo o pagamento, sem assinatura eletrônica no texto.") is None


def test_negativo_cancelar_a_ob_e_autorizo_de_outro_documento():
    """SEI-330002/016847/2026, 140056913; SEI-050001/001591/2025, 122250845."""
    assert M.ler("A COOFIN autorizo o cancelamento das ordens bancárias 2026OB02613 e das programações de desembolso 2026PD02825. " + ASS.format("27/08/2026")) is None
    assert M.ler("Em atendimento ao autorizo contido no documento SEI nº 121907100, encaminho a programação de desembolso 2025PD02045. " + ASS.format("07/01/2026")) is None


def test_despacho_datado_antes_da_ob_baixa_um_degrau():
    """SEI-080001/012707/2026, 130659696: fecho 28/04, OB 04/05, assinatura 14/05/2026."""
    texto = FES.format("2026NL02710", "246.679,27") + "Rio de Janeiro, {} de 2026 " + ASS.format("14/05/2026")
    ob = [_ob("2026NL02710", date(2026, 5, 4), 196681.75)]
    d = _d(texto.format("28 abril"))
    assert d["fecho"] == date(2026, 4, 28) and M.julgar([d], ob)[0]["grau"] == "medio"
    assert M.julgar([_d(texto.format("12 de maio"))], ob)[0]["grau"] == "forte", "escrito depois da OB: não atenua"


def test_negativo_data_de_assinatura_impossivel_nao_conta():
    assert M.ler(FES.format("2024NL09917", "6.000.000,00") + ASS.format("27/01/2222")) is None
