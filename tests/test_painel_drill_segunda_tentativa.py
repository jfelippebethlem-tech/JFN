"""29/12/2026: cartão que some entre a leitura e o clique é redesenho da aba, não métrica errada; sumindo duas vezes, é achado."""
from tools import painel_drill_check as D


def _pagina(monkeypatch, respostas):
    idas = []
    monkeypatch.setattr(D, "_abrir_e_contar", lambda pg, nome: respostas.pop(0))
    monkeypatch.setattr(D, "_abrir_aba", lambda pg, aba, espera: idas.append(aba))
    return idas


def test_cartao_que_sumiu_volta_a_aba_e_mede(monkeypatch):
    idas = _pagina(monkeypatch, [{"_erro_clique": "TimeoutError"}, 200])
    assert D._medir(None, "g_hub", "hubTodos", 0) == 200 and idas == ["g_hub"]


def test_sumiu_duas_vezes_segue_acusado(monkeypatch):
    idas = _pagina(monkeypatch, [{"_erro_clique": "TimeoutError"}, {"_erro_clique": "TimeoutError"}])
    assert "_erro_clique" in D._medir(None, "g_hub", "hubTodos", 0) and idas == ["g_hub"]


def test_leitura_boa_nao_reabre_a_aba(monkeypatch):
    idas = _pagina(monkeypatch, [55])
    assert D._medir(None, "g_hub", "hubTodos", 0) == 55 and idas == []


def test_nao_medido_nao_e_divergencia():
    from tools.painel_drill_check import veredito
    base = {"divergencias": [], "erros_de_pagina": [], "abas_sem_medir": []}
    clique = {"aba": "g_hub", "metrica": "hubTodos", "kpi": "200", "gaveta": None, "erro": "TimeoutError"}
    numero = {"aba": "g_hub", "metrica": "hubTodos", "kpi": 200, "gaveta": 55}
    assert veredito(base) == 0
    assert veredito({**base, "divergencias": [clique]}) == 75 and veredito({**base, "abas_sem_medir": ["g_nepo"]}) == 75
    assert veredito({**base, "divergencias": [clique, numero]}) == 1 and veredito({**base, "erros_de_pagina": ["pageerror"]}) == 1
