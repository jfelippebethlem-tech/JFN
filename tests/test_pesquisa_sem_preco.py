# -*- coding: utf-8 -*-
"""Pesquisa de preços que é o print de uma página de erro (textos reais, 23/12/2026)."""
from compliance_agent import pericia_regras as PR
from compliance_agent.sei import pesquisa_sem_preco as K

E404 = ":( Ops!\nPágina não encontrada\nhome\nTente digitar outra URL na barra de endereço, ou\nacesse a página inicial do sistema.\n404\n"


def test_print_de_pagina_nao_encontrada_vira_lacuna():
    (r,) = K.regra([("sei:78474397", "Pesquisa Banco de preços em Saúde (78474397)", E404),
                    ("sei:78474390", "Pesquisa Comprasnet (78474390)", "Item 1 ... R$ 12,50")])
    assert r.sinal is True and r.estado == PR.PENDENTE and "sei:78474397" in r.resumo
    assert "1 outra(s) peça(s)" in r.resumo and "não irregularidade" in r.resumo and r.pontos == ("P1",)
    assert K.tela_de_erro("Recarregar\nNão é possível acessar esse site\npaineldecompras.economia.gov.br demorou muito para responder")
    assert K.tela_de_erro("Recarregar Esta página não está a funcionar\nlicitacoes.caixa.gov.br redirecionou-o demasiadas vezes")


def test_pesquisa_de_verdade_com_print_de_erro_no_meio_nao_entra():
    assert K.regra([("sei:1", "Pesquisa de Preços (1)", E404 + "Item 1 — R$ 10,00\n" * 80)]) == []
    assert K.regra([("sei:1", "Pesquisa de Preços (1)", E404 + "Seringa 10 ml 0,45")]) == []


def test_fonte_que_respondeu_sem_resultado_e_consulta_de_sancao_nao_entram():
    assert K.regra([("sei:1", "Pesquisa (1)", "Pesquisa realizada em: 20/07/2022 Nenhum resultado encontrado."),
                    ("sei:2", "Pesquisa Penalidades SIGA (2)", E404), ("sei:3", "Ofício", E404), ("sei:4", "Pesquisa", "")]) == []
