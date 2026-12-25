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
    monkeypatch.setattr(C, "montar", lambda limite_por_orgao, orgao="": n.append(limite_por_orgao) or
                        {"ok": True, "orgaos": [], "lim": limite_por_orgao})
    monkeypatch.setattr(inv, "_noutro_processo", lambda f, prazo=900, **a: f(**a))   # em produção, fora do painel
    for _ in range(2):
        assert json.loads(api_comissao_orgaos(limite=40).body)["lim"] == 40
    assert n == [40]
    assert list((tmp_path / "cache").iterdir()), "o valor tem de ir ao disco (sobrevive ao restart)"


def test_cidades_do_orgao_calcula_uma_vez(monkeypatch, tmp_path):
    """23/12/2026: 29 s a cada visita, sem cache."""
    import compliance_agent.cruzamento as X
    import rotas.investigacao as inv
    from rotas.consultas import api_orgao_cidades
    monkeypatch.setattr(inv, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(inv, "_cache", {})
    n = []
    monkeypatch.setattr(X, "cidades_de_orgao", lambda ug=None, limite=20: n.append((ug, limite)) or {"ok": True, "ug": ug})
    for ug in (None, None, "133100"):
        assert json.loads(api_orgao_cidades(ug=ug).body)["dados"]["ug"] == ug
    assert n == [(None, 5000), ("133100", 5000)]


def test_prewarm_cobre_a_primeira_carga_das_telas_de_orgaos_e_sistema():
    import re
    from pathlib import Path
    sh = (Path(__file__).resolve().parents[1] / "tools/prewarm_painel.sh").read_text(encoding="utf-8")
    quentes = set(re.findall(r'^\s*"([^"]+)"', sh, re.M))
    assert {"orgaos/ranking", "orcamento_orgao", "comissao/orgaos", "orgao/cidades", "fluxo/esteira", "fluxo/evolucao"} <= quentes
