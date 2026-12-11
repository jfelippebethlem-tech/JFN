# -*- coding: utf-8 -*-
"""/api/anomalias no painel (auditoria de 11/12/2026): 33–175 s contra o teto de 30 s do cliente — a tela terminava
em INDISPONÍVEL. O ranking E o estado do modelo (COUNT/MAX na tabela inteira, ~21 s) são calculados uma vez por chave
e reaproveitados por 1 h; o «modelo INDISPONÍVEL ≠ 0 anomalias» continua viajando com a resposta."""
from __future__ import annotations

import json


def test_anomalias_calcula_ranking_e_modelo_uma_vez(monkeypatch, tmp_path):
    import rotas.investigacao as inv
    from compliance_agent import anomalias
    from rotas.consultas import api_anomalias
    monkeypatch.setattr(inv, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(inv, "_cache", {})
    n = {"top": 0, "modelo": 0}

    def top(*a, **k):
        n["top"] += 1
        return [{"numero_ob": "2026OB1", "valor": 10.0, "score": 0.9, "top_features": None}]

    def modelo():
        n["modelo"] += 1
        return {"estado": "VERIFICADO", "n_obs_pontuadas": 1}
    monkeypatch.setattr(anomalias, "top_anomalias", top)
    monkeypatch.setattr(anomalias, "estado_modelo", modelo)
    monkeypatch.setattr(anomalias, "explicar_features", lambda f: "")
    for _ in range(2):
        d = json.loads(api_anomalias(top=5).body)
        assert d["ok"] and d["n"] == 1 and d["modelo"]["estado"] == "VERIFICADO"
    assert n == {"top": 1, "modelo": 1}


def test_valor_antigo_no_cache_nao_quebra_a_rota(monkeypatch, tmp_path):
    """11/12/2026: 225b6f6c mudou a forma do valor guardado sem mudar a chave; o cache em disco (forma antiga, lista)
    foi servido e a rota deu 500. A chave nova não pode casar com a antiga."""
    import time

    import rotas.investigacao as inv
    from compliance_agent import anomalias
    from rotas.consultas import api_anomalias
    monkeypatch.setattr(inv, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(inv, "_cache", {"anomalias:5:None:None:0": (time.time(), [{"numero_ob": "x"}])})
    monkeypatch.setattr(anomalias, "top_anomalias", lambda *a, **k: [])
    monkeypatch.setattr(anomalias, "estado_modelo", lambda: {"estado": "INDISPONÍVEL"})
    r = api_anomalias(top=5)
    assert r.status_code == 200
