# -*- coding: utf-8 -*-
"""/api/comissao/orgaos (auditoria de 11/12/2026): 38–90 s com o cache frio, contra o teto de 30 s do painel — o
cache de `montar` vivia só na memória e sumia no restart. A rota calcula uma vez por chave e guarda em disco."""
from __future__ import annotations

import json


def test_comissao_calcula_uma_vez_e_guarda_em_disco(monkeypatch, tmp_path):
    import compliance_agent.comissao_orcamento as C
    import rotas.investigacao as inv
    from rotas.comissao import api_comissao_orgaos
    monkeypatch.setattr(inv, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(inv, "_cache", {})
    n = []
    monkeypatch.setattr(C, "montar", lambda lim, orgao="": n.append(lim) or {"ok": True, "orgaos": [], "lim": lim})
    for _ in range(2):
        assert json.loads(api_comissao_orgaos(limite=40).body)["lim"] == 40
    assert n == [40]
    assert list((tmp_path / "cache").iterdir()), "o valor tem de ir ao disco (sobrevive ao restart)"
