"""/api/triagem/amarelos: o ranking que ia ao Telegram calado vira tela (10/12/2026)."""
import json

import rotas.triagem as T


def _cache_direto(monkeypatch):
    import rotas.investigacao as I
    monkeypatch.setattr(I, "_cache_calc", lambda chave, ttl, fn: fn())


def test_devolve_itens_sem_achados_crus(monkeypatch):
    _cache_direto(monkeypatch)
    import tools.triagem_amarelos as TA
    monkeypatch.setattr(TA, "top_amarelos", lambda n: [
        {"cnpj": "11222333000144", "ug": "133100", "favorecido": "EMPRESA X", "n_obs": 3, "total_pago": 10.5,
         "score": 50, "resumo": "r", "n_sancoes": 0, "achados_json": "[]"}])
    d = json.loads(T.api_triagem_amarelos(limite=15).body)
    assert d["ok"] is True and d["n"] == 1
    assert "achados_json" not in d["itens"][0] and d["itens"][0]["favorecido"] == "EMPRESA X"
    assert "não acusação" in d["ressalva"]


def test_base_fora_e_indisponivel_nao_500(monkeypatch):
    _cache_direto(monkeypatch)
    import sqlite3

    import tools.triagem_amarelos as TA

    def quebra(n):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(TA, "top_amarelos", quebra)
    r = T.api_triagem_amarelos(limite=15)
    d = json.loads(r.body)
    assert r.status_code == 200 and d["ok"] is False and d["indisponivel"] is True and d["erro"]
