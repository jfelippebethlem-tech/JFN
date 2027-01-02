# -*- coding: utf-8 -*-
"""parcela_paga_com_contas_em_atraso — parcela paga depois de o órgão escrever que faltam as contas anteriores. Entidades fictícias."""
from datetime import date

from compliance_agent import pericia_retorno as R
from compliance_agent.padroes import parcela_paga_com_contas_em_atraso as P

COBRANCA = ("Na qualidade de fiscal do Termo de Colaboração nº 001/2023, venho reiterar a solicitação de envio das prestações de contas e dos respectivos relatórios que "
            "permanecem pendentes. \nAté o presente momento, não foram encaminhadas as prestações de contas referentes aos seguintes períodos: 1º Trimestre de 2025")


def _ob(num, dia, valor=100.0):
    return {"numero_ob": num, "data_emissao": dia, "valor": valor}


def _falta(tipo="desta", em=date(2026, 7, 1), ordem=39):
    return {"tipo": tipo, "em": em, "ordem": ordem, "doc": "doc 39", "trecho": "x"}


def test_positivo_fiscal_cobra_as_contas_e_a_parcela_sai():
    f = P.falta("E-mail Solicitação de envio das prestações de contas (135458642)", COBRANCA)
    assert f["tipo"] == "desta"
    p = P.pagas_depois([_falta()], [], [_ob("2026OB00491", "17/03/2026"), _ob("2026OB01541", "25/08/2026", 4042360.56)])
    assert [o["numero_ob"] for o in p["obs"]] == ["2026OB01541"] and p["valor"] == 4042360.56


def test_parceria_anterior_sem_contas_e_grau_medio():
    f = P.falta("Despacho Devolução para instrução", "Cumpre registrar que o Termo de Fomento anterior com a instituição, sob o nº 768, encontra-se ainda com status em execução pendente da prestação de contas.")
    assert f["tipo"] == "anterior" and P._GRAU["anterior"] == "medio"


def test_negativo_parecer_modelo_que_conclui_pela_comprovacao_integral():
    assert P.falta("Despacho de Encaminhamento", "Ressalta-se que, por ocasião da apresentação da Prestação de Contas Trimestral, não foram apresentados os documentos comprobatórios das despesas realizadas") is None


def test_negativo_frase_condicional_modelo_ou_sem_pendencia():
    for titulo, texto in (
            ("Parecer 70", "Se ao término do prazo a convenente não apresentar a prestação de contas, registrará a inadimplência."),
            ("Parecer 5", "A parceria será rescindida nos casos de ausência de prestação de contas"),
            ("Parecer 8", "não foi constatada a existência de pendências de prestação de contas anteriores na SUDERJ"),
            ("Termo de Colaboração 02/2023", COBRANCA), ("Declaração da entidade", COBRANCA),
            ("Despacho", "impugno a comprovação do adiantamento, diante da ausência de prestação de contas pelo servidor")):
        assert P.falta(titulo, texto) is None, texto


def test_negativo_contas_aprovadas_ou_juntadas_antes_do_pagamento():
    assert P.traz_contas("Despacho de Encaminhamento", "Autorizo a 3ª parcela, após a aprovação da Prestação de Contas da 2ª parcela pelo Coordenador")
    assert P.traz_contas("Anexo Prestação de Contas 1º Trimestre (145098921)", "")
    assert not P.traz_contas("E-mail Solicitação de envio das prestações de contas", COBRANCA)
    assert P.pagas_depois([_falta()], [(42, date(2026, 8, 20))], [_ob("2026OB01541", "25/08/2026")]) is None
    # entregues só depois do pagamento: a parcela saiu sem elas
    assert P.pagas_depois([_falta()], [(95, date(2026, 10, 22))], [_ob("2026OB01541", "25/08/2026")])


def test_negativo_pagamento_anterior_ou_muito_depois_da_cobranca():
    assert P.pagas_depois([_falta()], [], [_ob("a", "30/06/2026"), _ob("b", "30/12/2027")]) is None


def test_data_do_email_vem_do_cabecalho():
    assert P._data("Assunto Re: Observações\nData 2025-08-06 16:16\nA 2025-07-15 14:53 escreveu", date(2025, 6, 1)) == date(2025, 8, 6)


def test_data_do_documento_sem_assinatura_sai_do_numero():
    d = P.datas_pelo_numero([(136_000_000, date(2026, 7, 5)), (137_200_000, date(2026, 7, 21)), (140_513_733, None), (141_000_000, date(2019, 1, 1)), (145_098_921, date(2026, 10, 22)), (146_000_000, None), (1, None)])
    assert date(2026, 8, 26) <= d[140_513_733] <= date(2026, 9, 2)
    assert d[141_000_000] > date(2026, 8, 30), "a data velha do anexo não entra na régua"
    assert d[146_000_000] == date(2026, 10, 22) and d[1] is None
    assert P.datas_pelo_numero([(5, None)]) == {5: None}


def test_a_pericia_conhece_a_regra():
    assert P.ID in R.ASSUNTO["X5"] and P.ID in R.ASSUNTO["J7"]
