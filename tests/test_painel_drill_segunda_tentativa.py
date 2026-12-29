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
