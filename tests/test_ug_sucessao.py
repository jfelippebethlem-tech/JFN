# -*- coding: utf-8 -*-
"""Órgão que muda de nome e de UG (dono, 24/12/2026) e a ordem da fila da perícia."""
import json

from compliance_agent import ugs
from tools import priorizar_couto_pericia as P


def test_ug_extinta_soma_na_nova_so_para_quem_seguiu_o_orgao():
    f = ugs.somar_por_orgao
    assert f({"070100": 5.0, "530100": 7.0}, {"070100": "2021-02-01", "530100": "2023-04-01"}) == {"530100": 12.0}
    # recebia de Infraestrutura E de Cidades antes da fusão: eram dois órgãos
    dois = {"070100": 5.0, "530100": 7.0}
    assert f(dois, {"070100": "2021-02-01", "530100": "2021-05-01"}) == dois
    assert f({"070100": 5.0}, {"070100": "2021-02-01"}) == {"070100": 5.0}      # nunca passou à nova: fica com quem pagou
    assert f({"404350": 1.0, "404310": 2.0}, {"404350": "2022-07-01", "404310": "2021-01-01"}) == {"404310": 3.0}


def test_repasse_parcial_e_secretaria_recriada_nao_sao_sucessao():
    assert not {"140100", "404100", "400100"} & ugs._sucessao().keys()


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


def test_servidor_que_seguiu_o_proprio_orgao_nao_mudou_de_casa():
    from compliance_agent.fornecedor_segue_servidor import _ugs_por_orgao
    c = [{"ug": "070100", "assinatura": None, "processo": "SEI-170026/000538/2022"}, {"ug": "530100", "assinatura": "2025-06-24", "processo": "SEI-330018/000421/2023"}]
    assert _ugs_por_orgao(c, {"070100", "530100"}) == {"530100"}
    c[1] |= {"assinatura": "2022-06-24"}                       # antes da fusão: Infraestrutura e Cidades eram duas casas
    assert _ugs_por_orgao(c, {"070100", "530100"}) == {"070100", "530100"}
