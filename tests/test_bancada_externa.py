# -*- coding: utf-8 -*-
"""Bancada congelada (16/12/2026): resultado de dois juízes no mesmo arquivo não se apaga; relatório contra a ref."""
from tools import bancada_externa as B


def _r(graus, achados=1):
    return {"resumo": {"graus": graus, "achados": achados}}


def test_dois_juizes_gravam_sem_apagar_um_ao_outro_e_relatorio_compara(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(B, "PASTA", tmp_path)
    B._gravar_resultado("claude:s", "k1", _r({"preco": 2, "contabil": None}))
    B._gravar_resultado("codex", "k1", _r({"preco": 0, "contabil": None}))       # perdeu o grave
    B._gravar_resultado("gemini", "k1", _r({"preco": 2, "contabil": 1}))
    B._gravar_resultado("gemini", "k2", {"resumo": None})                         # sem ref: não conta
    assert set(B._resultados()) == {"claude:s", "codex", "gemini"}
    B.relatorio("claude:s")
    out = capsys.readouterr().out
    assert "== codex: 1 fatia" in out and "graves PERDIDOS 1" in out
    assert "== gemini: 1 fatia" in out and "graus iguais 1/2" in out and "PERDIDOS 0" in out
