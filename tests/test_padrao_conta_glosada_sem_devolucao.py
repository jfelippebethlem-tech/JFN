# -*- coding: utf-8 -*-
"""conta_glosada_sem_devolucao — trechos literais dos autos (FERJEE × SEEL; adiantamento da Loterj; ECOS)."""
import sqlite3
from datetime import date

import pytest

from compliance_agent.padroes import conta_glosada_sem_devolucao as M
from compliance_agent.padroes.conta_glosada_sem_devolucao import avaliar, contestacao, guias, sanado

ASS = " Documento assinado eletronicamente por Fulano de Tal, Assistente, em {}, às 17:09, conforme horário oficial de Brasília"
RELATORIO = ("esta Coordenadoria identifica o projeto como IRREGULAR, no valor total de R$ 1.014.311,70 (um milhão, quatorze mil "
             "trezentos e onze reais e setenta centavos), condicionando a expedição do Termo de Encerramento e Quitação das "
             "providências." + ASS.format("02/10/2026"))
GUIA = ("Governo do Estado do Rio de Janeiro Guia Devolução Encerrado até Agosto Identificação UG Emitente Documento Emissão 170100 - "
        "SECRETARIA DE ESTADO DE ESPORTE E LAZER 2026GD00068 05/10/26 UG Liquidante Domicílio Bancário Retorno Valor 170100 - SEEL "
        "237 - 6898 - 0000000027 - CONTA ÚNICA {} Detalhamento Ordem Bancária 2026OB00351 Valor da OB 8.850.000,00")
LOTERJ = ("restou evidenciada a não comprovação da correta aplicação integral dos recursos concedidos a título de adiantamento, com "
          "saldo não comprovado de R$ 5.657,40 (cinco mil seiscentos e cinquenta e sete reais e quarenta centavos)." + ASS.format("26/03/2026"))
ECOS = "D.1. Despesas Apresentadas pela Entidade R$ 16.966.341,08 D.2. Despesas Não Comprovadas pela Entidade R$ 1.651.248,20" + ASS.format("18/12/2025")
CAPTURA = date(2026, 11, 15)


def _docs(*textos):
    return [{"doc": f"doc {i}", "texto": t} for i, t in enumerate(textos)]


def test_controle_positivo_glosa_com_guia_que_devolve_so_a_tarifa():
    r = avaliar(_docs(RELATORIO, GUIA.format("207,70")), CAPTURA)
    assert (r["grau"], r["valor_contestado"], r["valor_devolvido"], r["valor_sem_devolucao"]) == ("forte", 1014311.70, 207.70, 1014104.00)
    assert "R$ 207,70" in r["prova"] and "IRREGULAR" in r["prova"]


def test_controle_negativo_glosa_devolvida_por_inteiro():
    assert avaliar(_docs(RELATORIO, GUIA.format("1.014.311,70")), CAPTURA) is None
    assert avaliar(_docs(RELATORIO), CAPTURA, devolvido_siafe=1014311.70) is None


def test_adiantamento_com_saldo_nao_comprovado_e_forte():
    assert avaliar(_docs(LOTERJ), CAPTURA)["grau"] == "forte"


def test_decisao_recente_ou_conta_parcial_e_medio():
    assert avaliar(_docs(RELATORIO), date(2026, 10, 12))["grau"] == "medio"
    assert avaliar(_docs(ECOS), CAPTURA)["grau"] == "medio"


def test_falta_pequena_e_fraco():
    assert avaliar(_docs(RELATORIO, GUIA.format("1.013.900,00")), CAPTURA)["grau"] == "fraco"


def test_conta_aprovada_depois_sai_e_promessa_de_aprovacao_nao():
    assert avaliar(_docs(RELATORIO, "As pendências foram integralmente sanadas." + ASS.format("20/10/2026")), CAPTURA) is None
    assert avaliar(_docs(RELATORIO, "Caso as pendências sejam regularizadas, retorne." + ASS.format("20/10/2026")), CAPTURA)
    assert not sanado("até que as irregularidades foram sanadas") and not sanado("quando a prestação de contas for aprovada")


@pytest.mark.parametrize("texto", [
    "Serão glosadas pela concedente as despesas realizadas em data anterior ou posterior à vigência do Termo de Fomento",
    "foi identificada a comprovação de 65,52% do valor já repassado",
    "D.2. Despesas Não Comprovadas pela Entidade R$ 0,00",
    # 030001/119900/2025: desconto na nota do fornecedor, nada a devolver
    "o serviço de maneira não satisfatória, na unidade foi apurada glosa no valor de R$ 1.812,67, com base no Acordo de Níveis de Serviço",
    # 300001/001933/2025: devolvido por inteiro
    "E. Saldo a Devolver R$ 611.891,53 G. Devolução Espontânea de Recursos R$ 611.891,53 H. Saldo a Devolver Final (E-G) R$ 0,00",
    "transferirá o valor total de R$ 8.850.000,00 em uma única parcela",
])
def test_controle_negativo_clausula_percentual_e_zero(texto):
    assert contestacao(texto) is None


def test_a_mesma_guia_repetida_conta_uma_vez():
    g = GUIA.format("207,70")
    assert guias(g + " " + g) == {"2026GD00068": 207.70}
    assert avaliar(_docs(RELATORIO, g, g), CAPTURA)["valor_devolvido"] == 207.70


def test_glosa_com_valor_conta_quando_e_de_prestacao_de_contas():
    t = "A análise da prestação de contas do Termo de Fomento resultou em glosa no valor de R$ 25.000,00"
    assert contestacao(t)["conclusivo"] and contestacao(t)["valor"] == 25000.0


@pytest.mark.parametrize("texto,valor", [      # 310005/000164/2023 (139832242) e 210002/002856/2024 (128988209)
    ("O saldo a devolver à concedente, apurado conforme demonstrativo do Anexo II, totaliza R$ 7.156.939,85 (sete milhões", 7156939.85),
    ("foram identificadas pendências que demandam ressarcimento à conta do convênio (...) Total a devolver: R$ 59.634,48", 59634.48),
])
def test_saldo_a_devolver_declarado_ou_cobrado(texto, valor):
    assert contestacao(texto)["valor"] == valor


# 310005/000164/2023, documento 139832242: a conta do Termo 001/2025 foi juntada no processo do Termo 001/2024
FUNRIO = ("FUNRIO CNPJ 04.313.403/0001-41 Termo de Fomento nº 001/FIARJ/2025 Vigência: 21 de fevereiro de 2025 a 20 de fevereiro de 2026 "
          "Processo SEI nº 310002/000054/2025 PRESTAÇÃO DE CONTAS FINAL. O saldo a devolver à concedente, apurado conforme demonstrativo "
          "do Anexo II, totaliza R$ 7.156.939,85")


@pytest.mark.parametrize("cnpj,pago,outro", [("04313403000141", 31152992.64, "SEI-310002/000054/2025"),
                                             ("11111111000111", 10784920.77, None)])      # credor alheio: fica no processo da conta
def test_conta_juntada_em_processo_diferente_do_que_pagou(monkeypatch, cnpj, pago, outro):
    def ob(n, v, c):
        return {"numero_ob": n, "ug_emitente": "424100", "valor": v, "credor": c, "nome_credor": "Fundacao"}
    monkeypatch.setattr(M.C, "obs_pagas", lambda con, ps: {
        "SEI-310005/000164/2023": [ob("2025OB00051", 10784920.77, "04313403000141")], "SEI-310002/000054/2025": [ob("2025OB00247", 31152992.64, cnpj)]})
    monkeypatch.setattr(M.C, "con_ro", lambda: sqlite3.connect(":memory:"))
    monkeypatch.setattr("compliance_agent.siafe_gd.devolvido_por_ob", lambda con: {})
    a, = M._abater_guias_do_siafe([{"processo": "SEI-310005/000164/2023", **avaliar(_docs(FUNRIO), CAPTURA)}])
    assert a["valor_pago_ob"] == pago and a.get("processo_pagador") == outro and "cnpjs" not in a
