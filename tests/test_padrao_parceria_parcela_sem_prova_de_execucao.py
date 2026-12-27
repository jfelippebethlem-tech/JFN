# -*- coding: utf-8 -*-
"""parceria_parcela_sem_prova_de_execucao — trechos literais (Conexão G, residências, Oficina do Parque, IPROSA)."""
from datetime import date

from compliance_agent.padroes import parceria_parcela_sem_prova_de_execucao as P

TERMO = ("PARÁGRAFO SEGUNDO: Quando a liberação do recurso ocorrerem em mais de duas (02) parcelas, a terceira ficará "
         "condicionada à apresentação de prestação de contas parcial referente à primeira parcela liberada")
TERMO_65 = ("a terceira ficará condicionada à comprovação de execução físico-financeira de, no mínimo, 65% (sessenta e "
            "cinco por cento) das parcelas anteriormente liberadas")
PEDIDO = ("Solicitamos os procedimentos para emissão de liquidação e PD no valor total de R$ 2.233.161,15, relativo à "
          "terceira parcela do Termo de Colaboração nº 005/2026")
SALDO = ("Trata o presente de liquidação e pagamento do valor de R$ 1.316.000,00(um milhão, trezentos e dezesseis mil "
         "reais), referente ao saldo da primeira parcela, com a OFICINA DO PARQUE")


def _ob(n, d, v):
    return {"numero_ob": n, "data_emissao": d, "valor": v}


OBS = [_ob("2026OB1", "14/05/2026", 2233161.15), _ob("2026OB2", "31/08/2026", 2233161.15),
       _ob("2026OB3", "21/12/2026", 2233161.15)]


def _achado(obs, provas=(), relatorios=(), saldos=(), ate=date(2026, 12, 17)):
    a = {"processo": "SEI-1", "grau": "medio", "prova": "regra", "_provas": list(provas), "_ate": ate,
         "_relatorios": list(relatorios), "_saldos": list(saldos)}
    return P._com_terceira_parcela([a], {"SEI-1": obs})


def test_clausula_e_pedido_sem_prova():
    assert P.clausula(TERMO) and P.clausula(TERMO_65)
    assert P.clausula(PEDIDO) is None and P.prova("Despacho 149163287", PEDIDO) is None


def test_positivo_terceira_parcela_sem_nada():
    r = _achado(OBS, relatorios=[date(2026, 7, 22)])
    assert r[0]["grau"] == "medio" and r[0]["valor_sem_prova"] == 2233161.15 and "2026OB3" in r[0]["prova"]


def test_fraco_quando_ha_relatorio_sem_contas():
    assert _achado(OBS, relatorios=[date(2026, 11, 3)])[0]["grau"] == "fraco"


def test_negativo_com_prova_na_janela():
    assert P.prova("Ofício IPROSA", "a prestação de contas referente a outubro foi apresentada em 23 de novembro de 2026")
    assert _achado(OBS, provas=[date(2026, 11, 25)]) == []


def test_negativo_captura_mais_velha_que_o_pagamento():
    assert _achado(OBS, ate=date(2026, 10, 26)) == []


def test_negativo_saldo_da_primeira_parcela():
    assert P._SALDO.search(P.C.norm(SALDO))
    obs = [_ob("A", "22/01/2026", 3334000.0), _ob("B", "26/03/2026", 3334000.0), _ob("C", "28/04/2026", 1316000.0)]
    assert len(P.parcelas(obs)) == 3 and len(P.parcelas(obs, [date(2026, 4, 15)])) == 2
    assert _achado(obs, saldos=[date(2026, 4, 15)], ate=date(2026, 10, 7)) == []


def test_clausula_citada_nao_prova_mas_percentual_medido_sim():
    assert P.prova("Despacho", TERMO_65) is None
    assert P.prova("Despacho", TERMO_65 + ". A entidade executou 84,95% dos recursos repassados")


def test_termo_e_parecer_nao_provam():
    assert P.prova("Termo de Colaboração (127333982)", "extrato bancário e relação de pagamentos") is None


def test_ob_partida_em_duas_fontes_e_uma_parcela():
    assert len(P.parcelas([_ob("A", "04/12/2026", 1.0), _ob("B", "04/12/2026", 2.0), _ob("C", "11/12/2026", 3.0)])) == 1
