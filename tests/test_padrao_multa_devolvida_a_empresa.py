# -*- coding: utf-8 -*-
"""multa_devolvida_a_empresa — o Estado multou a contratada e depois devolve, cancela ou troca a multa por outra obrigação."""
from compliance_agent.padroes import multa_devolvida_a_empresa as P

CRRC = ("solicitar o empenhamento da despesa no valor de R$ 17.243.255,56 (dezessete milhões), destinada ao cumprimento do Instrumento de Acordo. "
        "O ajuste decorre de duas sanções pecuniárias no valor de R$ 8.621.627,28 cada. Foi apresentada proposta de substituição das sanções pecuniárias por obrigações de fazer, revertidas em investimentos.")
DEVOLVE = "Solicitamos que seja procedida a restituição do valor da multa, no montante de R$ 1.422.638,81, à empresa conforme a PD de Cancelamento"


def test_le_a_substituicao_da_sancao_com_o_valor_do_papel():
    x = P.devolucoes(CRRC)
    assert len(x) == 1 and 17243255.56 in x[0]["valores"] and x[0]["forma"] == "substituição"


def test_le_a_restituicao_do_valor_da_multa():
    x = P.devolucoes(DEVOLVE)
    assert [(i["forma"], i["valores"]) for i in x] == [("devolução", [1422638.81])]


def test_clausula_parceria_folha_e_tributo_nao_sao_devolucao_de_multa():
    for t in ("a rescisão importará na devolução dos recursos não aplicados, acrescidos do pagamento de multa de 5% no valor de R$ 1.000.000,00",
              "ressarcimento de multas ou penalidades impostas à outra Parte, até R$ 500.000,00",
              "A CONTRATADA deverá promover a restituição do valor da multa de trânsito de R$ 20.000,00",
              "restituição do valor pago em duplicidade, acrescido de multa e juros, R$ 90.000,00",
              "A multa poderá ser devolvida se o recurso for provido. Garantia de R$ 50.000,00"):
        assert P.devolucoes(t) == [], t


def test_negada_ou_sem_valor_nao_conta():
    assert P.devolucoes("indefiro o pedido de restituição do valor da multa, de R$ 50.000,00") == []
    assert P.devolucoes("restituição do valor da multa à empresa") == []


def test_grau_forte_quando_a_ob_paga_o_valor():
    ds = [{"valores": [17243255.56], "forma": "substituição", "doc": "doc 12"}]
    assert P.julgar(ds, [17243255.56], False)["grau"] == "forte"
    assert P.julgar(ds, [100.0], False)["grau"] == "medio"
    assert P.julgar([{**ds[0], "valores": [3000.0]}], [3000.0], False) is None           # miúda


def test_parcelamento_da_multa_nao_e_perdao():
    ds = [{"valores": [1422638.81], "forma": "devolução", "doc": "doc 703"}]
    assert P.julgar(ds, [1280374.93], True) is None
    assert P.multa_parcelada("Autorizo o parcelamento da multa aplicada") and P.multa_parcelada("1ª/ 6 Parcelas da Multa de 5%") and not P.multa_parcelada("parcela única do contrato; multa de 5%")


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert P.ID in R.ASSUNTO["X7"]
