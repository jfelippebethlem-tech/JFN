# -*- coding: utf-8 -*-
"""retificacao_altera_valor — Geo Ambiental (SEI-070002/005897/2024 doc 472) e Brasform (006481/2024)."""
from compliance_agent.padroes._aditivos_comum import divergencias_extenso, extenso_para_numero
from compliance_agent.padroes.retificacao_altera_valor import onde_le_leia_se

GEO = ("CLÁUSULA TERCEIRA: o contrato ora aditado foi reajustado através de Termo de Apostilamento, no valor de R$ "
       "1.815.002,86 (cinco milhões, setecentos e quinze mil, trezentos e setenta e nove reais e trinta e cinco "
       "centavos) referente ao 1° aniversário")


def test_extenso():
    assert extenso_para_numero("quarenta e cinco milhões, oitocentos e setenta e\ndois mil duzentos e dois reais e "
                               "sessenta e oito centavos") == 45872202.68
    assert extenso_para_numero("vinte e milhões, trezentos reais") is None            # malformado (Brasform 668)
    assert extenso_para_numero("dezesseis mil duzentos e trinta e nove mil reais") is None


def test_positivo_geo_numero_diferente_do_extenso():
    d = divergencias_extenso(GEO)
    assert d and d[0]["valor"] == 1815002.86 and d[0]["valor_extenso"] == 5715379.35


def test_negativo_numero_igual_ao_extenso_e_erro_de_uma_palavra():
    assert divergencias_extenso("R$ 45.872.202,68 (quarenta e cinco milhões, oitocentos e setenta e dois mil "
                                "duzentos e dois reais e sessenta e oito centavos)") == []
    assert divergencias_extenso("R$ 14.499,00 (quatorze mil, quatrocentos e quarenta e nove reais)") == []


def test_positivo_onde_se_le_leia_se_com_valor():
    t = ("CLÁUSULA PRIMEIRA: Onde se lê: totalizando o contrato o valor de R$ 17.661.325,44. Leia-se: totalizando o "
         "contrato o valor de R$ 20.617.970,44.")
    r = onde_le_leia_se(t)
    assert r and r[0]["onde"] == [17661325.44] and r[0]["leia"] == [20617970.44] and r[0]["aumenta"]


def test_negativo_retificacao_sem_valor():
    assert onde_le_leia_se("CLÁUSULA PRIMEIRA: Onde se lê: Rua A. Leia-se: Rua B.") == []


def test_negativo_extensos_malformados_e_garantia():
    assert extenso_para_numero("sessenta e seis milhões, oitocentos e noventa e seis, duzentos e sessenta reais") is None
    assert extenso_para_numero("um milhão, setecentos e setenta e um, cento e setenta e seis reais") is None
    assert extenso_para_numero("reais") is None
    assert divergencias_extenso("comprovante do reforço da garantia em R$ 200.970,89 (duzentos e quinze mil, setecentos "
                                "e cinquenta e quatro reais e treze centavos)") == []
    assert divergencias_extenso("totalizando o contrato o valor de R$ 71.443.87,35 (setenta e um milhões quatrocentos e "
                                "quarenta e três mil trezentos e trinta e sete reais e trinta e cinco centavos)") == []


def test_negativo_retificacao_de_valor_de_nf_em_atestado():
    t = ("Onde se lê: \"Valor das Notas Fiscais: R$ 371.829,46 e R$ 379.505,44\" Leia-se: \"Valor das Notas Fiscais: "
         "R$ 371.829,46 e R$ 380.505,44\"")
    assert onde_le_leia_se(t) == []


def test_apostila_que_fixa_novo_valor_sem_onde_se_le():
    """Seeduc × Disliv (SEI-030029/000558/2024): apostila do dia seguinte ao contrato, +R$ 6.612.455,00, sem dizer o
    valor anterior; e a forma dos contratos 98 a 101/2022 (SEI-270042/000539/2021)."""
    from compliance_agent.padroes.retificacao_altera_valor import fixa_novo_valor
    disliv = ("APOSTILA Nº 33/2023 CONTRATO SEEDUC nº 29/2023, e EDITORA GLOBO, inscrita no CNPJ/MF sob o nº "
              "04.067.191/0001-60, fica retificado o valor no que se refere à empresa DISLIV DISTRIBUIDORA DE LIVROS "
              "EIRELI-ME em R$ 36.368.502,50 (trinta e seis milhões...)")
    assert [x["valor"] for x in fixa_novo_valor(disliv)] == [36368502.50]
    cbmerj = "Este Termo de Apostilamento visa alterar o valor do contrato nº 101/2022 para R$ 2.001.273,36."
    assert [x["valor"] for x in fixa_novo_valor(cbmerj)] == [2001273.36]
    for nao in ("Por este termo não haverá alteração no valor global do contrato n° 58/2021, que permanece de R$ 3.921.600,00",
                "O valor permanece inalterado em R$ 1.792.250,00",
                "Retificação do valor da nota fiscal presente na cláusula primeira, que passa a ser: R$ 377.576,44"):
        assert not fixa_novo_valor(nao), nao


def test_negativo_retificacao_que_mantem_o_valor_e_so_o_detalha():
    """01/01/2027, lido no original: IVB × NTSEC (SEI-080004/002339/2026, 143839236) e GSI × CS Brasil (430002/002573/2026, 146327895)."""
    assert onde_le_leia_se("Onde se lê: o CONTRATANTE deverá pagar o montante anual atualizado do contrato de R$ 316.379,61. Leia-se: o valor total do "
                           "Contrato passará para R$ 316.379,61, devendo pagar o montante anual de R$ 41.949,72.") == []
    assert onde_le_leia_se("Termo de Apostilamento. Onde se Lê: o valor mensal do Contrato nº 020/2023 passa para R$ 135.499,00. Leia-se: passando o valor "
                           "mensal de R$ 130.368,00 para R$ 135.499,00. Totalizando o reajuste em R$ 61.572,00.") == []
    r = onde_le_leia_se("Onde se lê: valor total do contrato R$ 29.344,44. Leia-se: valor total do contrato R$ 95.898,84, com parcela de R$ 29.344,44.")
    assert r and r[0]["aumenta"]                                                   # valor maior aparece: continua achado


def test_negativo_numero_mal_digitado_que_so_ganha_o_algarismo():
    """INEA (070002/017278/2026, 137017613): «R$ 71.443.87,35» → «R$ 71.443.387,35»; SEIOP (330001/000562/2024, 82474100): «R$ 1.00.358,32»."""
    assert onde_le_leia_se("Onde lê-se: Dá-se ao termo aditivo o valor de R$ 18.207.938,16, totalizando o contrato o valor de R$ 71.443.87,35. Leia-se: Dá-se "
                           "ao termo aditivo o valor de R$ 18.207.938,16, totalizando o contrato o valor de R$ 71.443.387,35.") == []
    assert onde_le_leia_se("Onde lê-se: 19ª medição do Contrato nº 060/2022, valor de R$ 1.00.358,32. Leia-se: 19ª medição, valor de R$ 1.000.358,32.") == []


def test_negativo_errata_de_edital_na_pagina_do_diario():
    """IVB × Brasvip (080004/002452/2026, 145047739): a página do Diário Oficial traz, ao lado do aditivo, a errata do edital dos Bombeiros."""
    edital = ("FICA ALTERADO O ANEXO II (Minuta contratual) DO EDITAL ONDE SE LÊ: 5.1 O preço total do Contrato é de R$ 3.432.030,00. LEIA-SE: 5.1 O preço "
              "total do Contrato é de R$ 3.876.469,21.")
    assert onde_le_leia_se(edital) == []
    assert onde_le_leia_se(edital.replace("DO EDITAL", "DO CONTRATO"))
