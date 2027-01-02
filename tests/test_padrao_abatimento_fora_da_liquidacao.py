# -*- coding: utf-8 -*-
"""abatimento_fora_da_liquidacao — a glosa do fiscal ou o desconto da nota está escrito, e a Nota de Liquidação saiu pelo valor cheio."""
from compliance_agent.padroes import abatimento_fora_da_liquidacao as P

GLOSA = "VALOR TOTAL R$ 45.380,11\nVALOR GLOSA \t R$ 2.221,21 (Conforme SEI n° 138449138)\nVALOR A PAGAR\t R$ 43.158,90\n"
NOTA = ("TAXA DE DESCONTO/ADMINISTRACAO, CONFORME CONTRATO, IGUAL A - 3,00%\nValor dos serviços = R$ 1.240.850,00 / Valor líquido da nota = R$ 1.203.624,50")


def _nota(t, n="67366"):
    return [{**x, "numeros": {n}} for x in P.abatimentos(t)]


def _nl(bruto, liquido=None, extra="", numero="2025NL02117"):
    return f"Nota de Liquidação\nDocumento\n{numero}\n09/12/25\nValor Bruto\nValor Líquido\n{bruto}\n{liquido or bruto}\nTipo de Alteração\n{extra}\nObservação\nDOCUMENTO (S) 67366 CONFORME PROCESSO"


def test_le_a_glosa_so_quando_a_conta_fecha():
    assert [(x["cheio"], x["abatido"], x["devido"]) for x in P.abatimentos(GLOSA)] == [(45380.11, 2221.21, 43158.90)]
    assert P.abatimentos("GLOSA R$ 2.221,21 sobre a fatura de R$ 45.380,11") == []          # sem o valor devido não há o que comparar
    assert P.abatimentos("Glosa R$ 0,00\nValor total R$ 500,00\nValor final R$ 500,00") == []


def test_le_o_desconto_percentual_e_o_desconto_em_reais_da_nota():
    assert [(x["cheio"], x["abatido"], x["devido"]) for x in P.abatimentos(NOTA)] == [(1240850.0, 37225.5, 1203624.5)]
    t = "foi concedido desconto incondicional no valor de R$ 11.540,98, referente às horas negativas\nValor do serviço R$ 111.540,98 Valor líquido R$ 100.000,00"
    assert [x["abatido"] for x in P.abatimentos(t)] == [11540.98]


def test_imposto_retido_nao_e_desconto():
    assert P.abatimentos("Desconto Incondicionado -\nValor do Serviço R$ 1.000,00 ISS R$ 50,00 Valor líquido R$ 950,00") == []


def test_deducao_de_material_da_base_do_iss_nao_e_desconto():
    t = "Total Deduções/Reduções Desconto Incondicionado R$ 839.704,25\nValor do Serviço R$ 2.099.260,63\nBase de cálculo R$ 1.259.556,38\nValor Líquido da NFS-e R$ 1.900.000,00"
    assert P.abatimentos(t) == []


def test_le_o_valor_bruto_da_nl():
    assert P.bruto_da_nl(_nl("1.240.850,00", "1.225.959,80")) == 1240850.0
    assert P.bruto_da_nl("Despacho sem quadro") is None


def test_positivo_nl_pelo_valor_cheio():
    j = P.julgar(_nota(NOTA), [("doc 10", _nl("1.240.850,00", "1.225.959,80", "1.240.850,00"))])
    assert [(x["abatido"], x["nl"]) for x in j] == [(37225.5, "doc 10")]


def test_negativo_nl_pelo_devido_ou_glosa_retida_na_nl():
    a = _nota(GLOSA)
    assert P.julgar(a, [("doc 5", _nl("43.158,90"))]) == []
    assert P.julgar(a, [("doc 5", _nl("45.380,11", "43.158,90", "Retenção glosa 2.221,21"))]) == []
    assert P.julgar(a, [("doc 5", _nl("45.380,11")), ("doc 9", _nl("2.221,21", extra="Estorno"))]) == []      # estornada em outra NL


def test_negativo_sem_nl_do_valor_cheio():
    assert P.julgar(_nota(GLOSA), [("doc 5", _nl("99.000,00"))]) == []
    assert P.julgar(_nota(GLOSA), []) == []


def test_numero_da_nota_liga_o_papel_a_nl():
    nl = _nl("248.505,68").split("\nObserva")[0] + "\nDocumentos Fiscais\nValor\nNota Fiscal\n5864\nPD DO (S) DOCUMENTO (S)  5864 CONFORME PROCESSO"
    assert P.notas_da_nl(nl) == {"5864"}
    a = [{"cheio": 248505.68, "abatido": 7682.33, "devido": 240823.35, "numeros": {"5814"}}]
    assert P.julgar(a, [("doc 36", nl)]) == []                                     # a glosa é da nota de outro mês, com o mesmo valor mensal
    assert len(P.julgar([{**a[0], "numeros": {"5864"}}], [("doc 36", nl)])) == 1


def test_negativo_valor_devido_repartido_em_duas_nls_da_mesma_nota():
    def nl(v, n):
        return _nl(v).replace("67366", n)
    a = [{"cheio": 1006092.37, "abatido": 189.5, "devido": 1005902.87, "numeros": {"16149", "16150"}}]
    assert P.julgar(a, [("doc 5", nl("121.245,24", "16149")), ("doc 6", nl("884.657,63", "16149")), ("doc 7", nl("1.006.092,37", "16150"))]) == []


def test_glosa_na_e_soma_de_dois_servicos_nao_sao_glosa():
    t = "APOIO ADMINISTRATIVO APOIO OPERACIONAL TOTAL GLOSA VALOR FINAL HEGV R$ 1.000.284,85 R$ 395.915,25 R$ 1.396.200,10 N/A R$ 1.396.200,10"
    assert P.abatimentos(t) == []


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert P.ID in R.ASSUNTO["X7"] and P.ID in R.ASSUNTO["O6"]
