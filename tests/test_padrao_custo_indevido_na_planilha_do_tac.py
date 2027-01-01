# -*- coding: utf-8 -*-
"""custo_indevido_na_planilha_do_tac: custo impossível na composição do posto, só quando o preço do posto é o da medição e a folha é de quem recebeu."""
from compliance_agent.padroes import _planilha_custos as P
from compliance_agent.padroes import custo_indevido_na_planilha_do_tac as R

CNPJ, EMPRESA = "11222333000144", "INSTITUTO EXEMPLO DE SAUDE"


def _posto(nome="ENFERMEIRO GERAL", escala="1 PL 24H", salario="2.546,80", insal="264,00", noturno="297,11", reduzida="254,58", rt="-", indiretos="5,00% 300,00", provisao="165,28", preco="7.776,52"):
    return (f"{nome} 1 1 Salário Normativo da Categoria Profissional {salario} 2 Classificação Brasileira de Ocupações (CBO) - 3 Posto de Trabalho {escala} 4 Auxílio alimentação 22,50 "
            f"1 Composição da Remuneração Valor (R$) A Salário-Base {salario} B Adicional de Periculosidade - C Adicional de Insalubridade - 20% (médio) {insal} D Adicional Noturno {noturno} "
            f"E Adicional de Hora Noturna Reduzida {reduzida} G Outros - 15% de R$ 6.442,08 (Salário Médico) {rt} 3.362,49 2.1 13º (décimo terceiro) Salário 8,33% 283,39 "
            f"A Custos Indiretos {indiretos} B Lucro 5,00% 310,00 C Módulo 3 - Provisão para Rescisão {provisao} Valor Total por Empregado {preco} ")


def _medicao(unitario="7.776,52", n=40):
    return " ".join(f"1{i:010d} 24H X 120H {unitario}" for i in range(n))


def _julgar(folha, medicao=None, titulo="Planilha de Custos", credor=(CNPJ, EMPRESA), pagamento=()):
    return R.julgar([("doc 1", titulo, f"{EMPRESA} {folha}")], [("doc 2", "Planilha de Medição", medicao or _medicao())], [credor], pagamento)


def _tipos(r):
    return {i["tipo"] for i in r["itens"]} if r else set()


def test_positivo_plantao_de_24h_com_hora_noturna_acima_do_que_cabe():
    r = _julgar(_posto())
    i = next(i for i in r["itens"] if i["tipo"] == "noturno_24h")
    # 9h de relógio = 10,2857h; 10,2857 × 20% × 7/6 + 1,2857 = 3,6857h em cada 24 de (2.546,80 + 264,00) = 431,66
    assert i["valor"] == round(551.69 - 431.66, 2) and i["quantidade"] == 40 and r["valor_mensal"] == round(120.03 * 40, 2)
    assert r["grau"] == _julgar(_posto(), _medicao(n=100))["grau"] == "fraco"          # sem a folha de pagamento não passa de fraco


def _senior(noturno="191,40", horas="40,00", insal="324,20", n=3):
    return " ".join(f"Colaborador: 00010{i} Estr.: 2.546,80 Salário Base: Cargo: Dias Normais INSS 200 01 2000 03 30,00 12,00 2.546,80 256,07 Adicional Noturno INSS 1950 01 2000 03 {horas} 12,00 {noturno} "
                    f"256,07 Insalubridade FGTS 1951 01 2500 04 30,00 8,00 {insal} 244,99" for i in range(n))


def test_positivo_a_folha_de_pagamento_prova_que_se_paga_menos():
    i = next(i for i in _julgar(_posto(), pagamento=[_senior()])["itens"] if i["tipo"] == "noturno_folha")
    assert i["valor"] == round(551.69 + 264 - 191.40 - 324.20, 2)
    assert _julgar(_posto(), _medicao(n=100), pagamento=[_senior()])["grau"] == "forte"


def test_negativo_insalubridade_maior_na_folha_compensa_o_noturno():
    """SEI-080002/013072/2024: a empresa paga R$ 564,80 de insalubridade e cobra R$ 260,40."""
    nasajon = " ".join("2.546,80 Desconto de Vale Alimentação 11,25 Salário Base 564,80 INSS 291,77 12 Insalubridade a maior 210,00 40:00 Imposto de Renda 33,80 7,5 Adicional Noturno 42,00 20 DSR 3.363,60 336,82 "
                       "Rendimentos Valor Referência Descontos Atividade Normal Sal.Contr.: 2.546,80 Adm: 01/01/2023" for _ in range(3))
    assert P.noturno_pago(nasajon)[2546.80][0] == {"horas": 40.0, "noturno": 252.0, "insalubre": 564.80}
    assert not _tipos(_julgar(_posto(), pagamento=[nasajon])) & {"noturno_folha", "noturno_24h"}


def test_hora_extra_normal_da_folha_conta_a_favor_da_empresa():
    b = ("2.546,80 Desconto de Vale Alimentação 11,25 Salário Base 260,00 INSS 291,77 12 Insalubridade 210,00 40:00 Imposto de Renda 33,80 7,5 Adicional Noturno 690,00 35:00 Hora Extra Normal 42,00 20 DSR "
         "Rendimentos Valor Sal.Contr.: 2.546,80")
    assert P.noturno_pago(b)[2546.80][0]["noturno"] == 942.0          # e a extra alta não tira o empregado da comparação


def test_folha_com_poucos_empregados_ou_dobra_nao_serve_de_prova():
    assert "noturno_24h" in _tipos(_julgar(_posto(), pagamento=[_senior(n=2)]))
    assert "noturno_24h" in _tipos(_julgar(_posto(), pagamento=[_senior(noturno="382,80", horas="80,00")]))


def test_negativo_planilha_de_pesquisa_de_outra_empresa():
    assert _julgar(_posto(), credor=("99888777000166", "OUTRA EMPRESA CONTRATADA LTDA"), titulo="Pesquisa de Preços") is None


def test_negativo_preco_da_folha_nao_esta_na_medicao():
    assert _julgar(_posto(), _medicao("7.500,00")) is None


def test_noturno_dentro_do_que_cabe_e_plantao_noturno_calam():
    assert "noturno_24h" not in _tipos(_julgar(_posto(noturno="250,00", reduzida="150,00")))
    assert "noturno_24h" not in _tipos(_julgar(_posto(escala="PL SN 12X36H")))


def test_noturno_em_diarista():
    assert "noturno_de_dia" in _tipos(_julgar(_posto(nome="ENFERMEIRO RT 40H", escala="DIARISTA")))
    assert "noturno_de_dia" not in _tipos(_julgar(_posto(nome="ENFERMEIRO RT 40H", escala="DIARISTA", noturno="-", reduzida="-")))


def test_insalubridade_em_posto_administrativo():
    k = dict(escala="DIARISTA", noturno="-", reduzida="-")
    assert "insalubridade_adm" in _tipos(_julgar(_posto(nome="APOIO ADM NÍVEL MÉDIO I", **k)))
    assert "insalubridade_adm" not in _tipos(_julgar(_posto(nome="APOIO ADM NÍVEL MÉDIO I", insal="-", **k)))
    assert "insalubridade_adm" not in _tipos(_julgar(_posto(nome="APOIO ADM - AUXILIAR FARMÁCIA", **k)))


def test_campo_em_branco_nao_vira_o_total_do_modulo():
    assert "rt_medico" not in _tipos(_julgar(_posto()))          # «(Salário Médico) - 3.362,49»: o 3.362,49 é o total


def test_gratificacao_de_rt_pelo_salario_de_medico_e_mostrada_e_nao_soma():
    r = _julgar(_posto(rt="966,31"))
    i = next(i for i in r["itens"] if i["tipo"] == "rt_medico")
    assert i["valor"] == round(966.31 - 0.15 * 2546.80, 2) and r["valor_mensal"] == _julgar(_posto())["valor_mensal"]


def test_percentual_declarado_e_aplicado():
    troca = _posto(noturno="-", reduzida="-") + "Gratificação de liderança - 20% sobre salário base 40% R$ 1.018,72 "
    i = next(i for i in _julgar(troca)["itens"] if i["tipo"] == "percentual")
    assert i["valor"] == round(1018.72 - 509.36, 2)
    assert "percentual" in _tipos(_julgar(_posto(indiretos="1% 516,32")))
    assert "percentual" not in _tipos(_julgar(_posto(indiretos="5,00% 300,00")))


def test_so_provisao_de_rescisao_e_fraco():
    r = _julgar(_posto(noturno="-", reduzida="-"), _medicao(n=100))
    assert _tipos(r) == {"provisao"} and r["grau"] == "fraco" and r["valor_mensal"] == 0 and r["provisao_mensal"] == 16528.0
    assert _julgar(_posto(noturno="-", reduzida="-"), _medicao(n=2)) is None


def test_medicao_conta_pessoas_diferentes_e_linha_com_total():
    assert P.medidos(_medicao(n=3) + " " + _medicao(n=3))[7776.52] == 3
    assert P.medidos("ENFERMEIRO 12 7.776,52 93.318,24")[7776.52] == 12


def test_atestado_prova_o_preco_e_nao_a_quantidade():
    r = R.julgar([("doc 1", "Planilha de Custos", f"{EMPRESA} {_posto()}")], [("doc 2", "Atestado de Realização de Serviços", _medicao(n=40))], [(CNPJ, EMPRESA)])
    assert {i["quantidade"] for i in r["itens"]} == {1}
