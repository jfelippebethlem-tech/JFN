# -*- coding: utf-8 -*-
"""Rotas que passavam do teto de 30 s do painel (auditoria de 11/12/2026) calculam uma vez por chave e guardam em
disco: /api/pericia/integrais (22 s), /api/conjunto/portfolio (10–36 s). Perícia que falhou não fica no cache."""
from __future__ import annotations

import asyncio
import json

import pytest


@pytest.fixture
def cache_isolado(monkeypatch, tmp_path):
    import rotas.investigacao as inv
    monkeypatch.setattr(inv, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(inv, "_cache", {})


def test_pericias_integrais_uma_vez_e_falha_fora_do_cache(monkeypatch, cache_isolado):
    import compliance_agent.pericia_integral_painel as P
    from rotas.pericias_rotinas import api_pericia_integrais
    resp = [{"ok": False, "erro": "base fora"}, {"ok": True, "itens": [1]}]
    n = []
    monkeypatch.setattr(P, "listar", lambda lim: n.append(lim) or resp[0 if len(n) == 1 else 1])
    assert api_pericia_integrais(limite=10).status_code == 503
    assert api_pericia_integrais(limite=10).status_code == 200      # a falha não ficou servida
    assert api_pericia_integrais(limite=10).status_code == 200
    assert len(n) == 2                                               # a falha + UM cálculo; o 3º veio do cache


def test_portfolio_uma_vez(monkeypatch, cache_isolado):
    import compliance_agent.editais.avaliacao_conjunto as A
    from rotas.produtos import api_conjunto_portfolio
    n = []
    monkeypatch.setattr(A, "avaliar_portfolio", lambda _o, mc: n.append(mc) or {"orgaos": [mc]})
    for _ in range(2):
        d = json.loads(asyncio.run(api_conjunto_portfolio(min_certames=3)).body)
        assert d["ok"] and d["orgaos"] == [3]
    assert n == [3]
