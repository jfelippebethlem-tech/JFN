# -*- coding: utf-8 -*-
"""mesma_conta_bancaria — duas empresas pagas na mesma conta. Formato copiado da OB e da PD do SIAFE; CNPJ e contas fictícios."""
from compliance_agent.padroes import mesma_conta_bancaria as D

A, B, C3 = "11111111000191", "22222222000172", "33333333000153"


def _ob(doc, nome, conta, tipo="Ordem Bancária Orçamentária", num="2026OB00001"):
    return (f"Governo do Estado do Rio de Janeiro\n{tipo}\nTIPO 50\nIdentificação\nUG Emitente\n166100 - FUNDO\n{num}\n"
            f"Domicílio Bancário Origem\n237 - 6898 - 0000000426 - taxa\nFavorecido\nDomicílio Bancário Destino\n"
            f"{doc} - {nome}\n{conta}\nValor por Extenso\nValor\nMil reais\n1.000,00\n")


def _grupos(*textos, publico=lambda doc: False):
    return D.cruzar([{**p, "tag": f"t{i}", "doc": str(i)} for i, t in enumerate(textos) if (p := D.ler(t))], publico)


def test_positivo_duas_empresas_na_mesma_conta_com_zeros_e_rotulo_diferentes():
    (g,) = _grupos(_ob(A, "Alfa Serviços Ltda", "237 - 2013 - 0000203149"),
                   _ob(B, "Beta Comércio Ltda", "2 3 7 - 2 0 1 3 - 2 0 3 1 4 9 - principal"))
    assert g["conta"] == ("237", "2013", "203149") and sorted(g["empresas"]) == ["11111111", "22222222"]


def test_negativo_matriz_e_filial_sao_a_mesma_empresa():
    assert _grupos(_ob(A, "Alfa", "237 - 2013 - 203149"), _ob("11111111000272", "Alfa filial", "237 - 2013 - 203149")) == []


def test_negativo_conta_de_orgao_e_conta_coletora():
    c = "237 - 6898 - 0000000027"
    assert _grupos(_ob(A, "Alfa", c), _ob(B, "Município", c), publico=lambda d: d == B) == []
    # a conta única do Estado aparece como destino de unidade gestora (6 dígitos)
    assert _grupos(_ob("294200", "FS", c), _ob(A, "Alfa", c), _ob(B, "Beta", c)) == []
    # depósito judicial, instituição de pagamento, operadora: muita gente na mesma conta
    muitas = [_ob(f"{n}" * 8 + "000100", "X", c) for n in range(1, 6)]
    assert _grupos(*muitas) == []


def test_negativo_boleto_retencao_e_cpf_nao_sao_conta_de_fornecedor():
    assert D.ler(_ob(A, "Alfa", "237 - 6898 - CODBARRAS")) is None
    assert D.ler(_ob(A, "Alfa", "237 - 6898 - 203149", "Ordem Bancária de Retenção")) is None
    assert D.ler(_ob("12345678900", "Pessoa", "237 - 2013 - 203149")) is None
    assert D.ler(_ob(A, "Alfa", "237 - 2013 - 0000000000")) is None


def test_conta_sai_mascarada_no_achado():
    assert D.mascarar(("237", "2013", "203149")) == "banco 237, agência 2013, conta final 149"


def test_layout_de_2026_traz_o_credor_longe_da_conta():
    t = ("Ordem Bancária Orçamentária\n2026OB00002\nCredor\n{c}\nNatureza\n339039 - Outros\nDomicílio Bancário Origem\n"
         "237 - 6898 - 40924 - CONTA D\nDomicílio Bancário Destino\n237 - 2013 - 203149\nCompetência\n02/2026\n")
    p = D.ler(t.format(c=f"{A} - Alfa Serviços Ltda"))
    assert (p["documento"], p["nome"], p["conta"]) == (A, "Alfa Serviços Ltda", ("237", "2013", "203149"))
    assert D.ler(t.format(c=f"{A} - Alfa\nCredor\n{B} - Beta")) is None          # dois credores: não se sabe de quem é a conta


def _pd(doc, nome, conta, num="2026PD00001"):
    return (f"[Anexo {num} (100)] (tipo: tramitacao)\nProgramação de Desembolso Orçamentária\nIdentificação\nUG Liquidante\nDocumento\n"
            f"166100 - FUNDO\n{num}\n25/11/26\nFavorecido\nDomicílio Bancário \nDestino\n{doc} - {nome}\n{conta}\n")


def _confirmados(situacao, *textos):
    return D.confirmar([{**p, "tag": f"t{i}", "doc": str(i)} for i, t in enumerate(textos) if (p := D.ler(t))], situacao)


def test_programacao_de_desembolso_so_conta_quando_a_ordem_bancaria_dela_foi_paga():
    """Ensaio de 01/01/2027: PD emitida com o credor errado, anulada no mesmo dia e refeita com o credor certo."""
    c = "237 - 0799 - 0000000335517"
    errada, certa = _pd(A, "Entidade errada", c), _pd(B, "Entidade certa", c, "2026PD00002")
    so_a_certa = {("2026PD00002", "166100"): [(B, "2026OB00009", True)]}
    assert [p["numero"] for p in _confirmados(so_a_certa, errada, certa)] == ["2026OB00009"]
    as_duas = {**so_a_certa, ("2026PD00001", "166100"): [(A, "2026OB00008", True)]}
    (g,) = D.cruzar(_confirmados(as_duas, errada, certa), lambda d: False)
    assert sorted(g["empresas"]) == ["11111111", "22222222"]
    # mesmo número em outra unidade, ou OB da PD a outro credor: não é este pagamento
    assert _confirmados({("2026PD00001", "294200"): [(A, "2026OB00008", True)]}, errada) == []
    assert _confirmados({("2026PD00001", "166100"): [(B, "2026OB00008", True)]}, errada) == []


def test_conta_na_linha_de_baixo_e_varias_ordens_no_mesmo_arquivo():
    assert D.ler(_pd(A, "Alfa", "2 3 7 - 1 0 4 7 - \n0000000012866"))["conta"] == ("237", "1047", "12866")
    assert D.ler(_pd(A, "Alfa Construcoes 237 - 3086 - 04828291", "Valor por Extenso"))["conta"] == ("237", "3086", "4828291")
    juntas = _ob(A, "Alfa", "237 - 2013 - 203149") + _ob(B, "Beta", "237 - 2014 - 303149", num="2026OB00002")
    assert [(p["documento"], p["numero"]) for p in D.ler_todas(juntas)] == [(A, "2026OB00001"), (B, "2026OB00002")]
    assert len(D.ler_todas(_ob(A, "Alfa", "237 - 2013 - 203149"))) == 1


def test_negativo_ordem_bancaria_devolvida_ou_anulada_nao_e_pagamento():
    """Conta digitada errada: o banco devolve e o SIAFE marca «Erro no Pagamento»."""
    ob = _ob(A, "Alfa", "237 - 2013 - 203149")
    assert _confirmados({("2026OB00001", "166100"): [(A, "2026OB00001", False)]}, ob) == []
    assert len(_confirmados({("2026OB00001", "166100"): [(A, "2026OB00001", True)]}, ob)) == 1
    assert _confirmados({}, ob)[0]["na_base"] is False      # fora da base: vale o papel, e a cobertura diz


def test_a_propria_ordem_bancaria_diz_que_a_conta_e_de_outro_cnpj():
    """SEI-150001/004088/2025: a OB paga traz um credor e, entre parênteses ao lado da conta, o CNPJ do titular: outro."""
    t = ("Ordem Bancária Orçamentária\nCredor\n{c} - Alfa\nNatureza\nDomicílio Bancário Destino\n237 - 0799 - 0000000335517 ({t})\n"
         "Competência\n")
    p = {**D.ler(t.format(c=A, t=B)), "tag": "t", "doc": "1"}
    assert p["titular"] == B and D.conta_de_outro([p], lambda d: False) == [p]
    assert D.conta_de_outro([p], lambda d: d == B) == []                                         # titular é órgão público
    filial = {**D.ler(t.format(c=A, t="11111111000272")), "tag": "t", "doc": "1"}
    assert D.conta_de_outro([filial], lambda d: False) == []
    assert D.ler(_ob(A, "Alfa", "237 - 2013 - 203149"))["titular"] is None


def test_negativo_cessao_de_credito_declarada_na_ordem():
    """O histórico diz que o dinheiro é do cessionário: conta de outra empresa é o esperado."""
    ob = _ob(A, "Alfa", "237 - 2013 - 203149")
    assert D.ler(ob) is not None
    assert D.ler(ob + "\nObservação\nPAGAMENTO CONFORME TERMO DE CESSÃO DE CRÉDITO\n") is None
