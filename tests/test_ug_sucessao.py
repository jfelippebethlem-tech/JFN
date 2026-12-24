# -*- coding: utf-8 -*-
"""Órgão que muda de nome e de UG (dono, 24/12/2026) e a ordem da fila da perícia."""
import json

from compliance_agent import ugs
from tools import priorizar_couto_pericia as P


def test_ug_extinta_leva_a_que_existe_hoje_e_repasse_parcial_nao():
    assert ugs.orgao_atual("070100") == "530100" and ugs.orgao_atual("404350") == "404310"
    assert ugs.orgao_atual("530100") == "530100" and ugs.orgao_atual("") == ""
    assert ugs.orgao_atual("140100") == "140100"      # Casa Civil repassou processos à Mulher e continua existindo


def test_toda_sucessao_tem_ato_fonte_e_ug_com_nome():
    d = {u: x for u, x in json.loads(ugs._SUCESSAO.read_text(encoding="utf-8")).items() if u.isdigit()}
    for u, x in d.items():
        assert x["ato"] and x["fonte"] and x["desde"], u
        assert ugs.nome_canonico(u) and ugs.nome_canonico(x["sucessora"]), u


def test_ordem_da_fila_dinheiro_por_fatia_e_pequeno_sem_sinal_no_fim():
    k = P.chave_ordem
    assert k(50e6, True, 10, False) < k(60e6, True, 100, False)          # mais dinheiro por fatia vai antes
    assert k(200e3, True, 5, False) < k(90e6, False, 5, True)            # Couto segue à frente
    assert k(50e3, True, 1, False)[0] == 3 and k(50e3, True, 1, True)[0] == 0
    assert k(0.0, False, 1, False)[0] == 2                               # sem OB conhecida não é «pequeno»


def test_processo_sem_pasta_na_maquina_ainda_acha_o_pago():
    from compliance_agent.ob_processo import chave_processo
    assert P._chave("SEI-310001/000537/2024", {}) == chave_processo("310001/000537/2024")
