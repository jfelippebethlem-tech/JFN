# -*- coding: utf-8 -*-
"""Ronda de produção de 26/12/2026: rotas que passavam de 60 s depois de cada publicação e impasse na fila."""
import json
import threading

import pytest

from rotas import investigacao as I
from rotas import sistema as S
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import priorizar_couto_pericia as P


@pytest.fixture
def cache_vazio(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(I, "_cache", {})
    monkeypatch.setattr(I, "_cache_travas", {})


def _corpo(resp):
    return json.loads(resp.body)


def test_ugs_guarda_o_catalogo_em_disco_e_filtra_sobre_ele(cache_vazio, monkeypatch):
    from compliance_agent.reporting import inteligencia_orgao as IO
    original, inteiras = IO.listar_ugs, []

    def falsa(filtro=None, limite=50, catalogo=None):
        if catalogo is not None:
            return original(filtro, limite, catalogo=catalogo)
        inteiras.append(1)
        return {"ok": True, "ugs": [{"ug": "296100", "nome": "Fundo de Saúde", "n_obs": 2, "total": 9.0},
                                    {"ug": "203100", "nome": "Loterj", "n_obs": 1, "total": None}]}
    monkeypatch.setattr(IO, "listar_ugs", falsa)
    assert _corpo(S.api_ugs())["n_total"] == 2
    d = _corpo(S.api_ugs(filtro="saude"))
    assert [u["ug"] for u in d["ugs"]] == ["296100"] and len(inteiras) == 1
    assert list((I._CACHE_DIR).glob("*.json"))                       # atravessa o reinício do painel


def test_ugs_sem_base_diz_indisponivel_e_nao_guarda(cache_vazio, monkeypatch):
    from compliance_agent.reporting import inteligencia_orgao as IO
    monkeypatch.setattr(IO, "listar_ugs", lambda *a, **k: {"ok": False, "texto": "Base local indisponível."})
    d = _corpo(S.api_ugs())
    assert d["ok"] is False and d["indisponivel"] is True and d["erro"] == "Base local indisponível."
    assert not I._cache


def test_lift_mede_uma_vez_para_as_duas_rotas_e_nao_guarda_o_degradado(cache_vazio, monkeypatch):
    from compliance_agent import retro_auditoria as R
    from compliance_agent.reporting import painel_lift
    from rotas import intel_contratacao as IC
    monkeypatch.setattr(painel_lift, "montar", lambda r=None: {"estado": "medido" if r["ok"] else "sem_medicao"})
    vezes = []
    monkeypatch.setattr(R, "avaliar_lift", lambda *a: vezes.append(1) or {"ok": False, "erro": "vazio"})
    assert _corpo(S.api_eval_lift())["estado"] == "sem_medicao" and not I._cache
    monkeypatch.setattr(R, "avaliar_lift", lambda *a: vezes.append(1) or {"ok": True, "detectores": []})
    assert _corpo(S.api_eval_lift())["estado"] == "medido"
    IC.api_intel_lift()
    assert len(vezes) == 2


def test_filho_morto_de_fora_diz_o_codigo(monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, -15, "", ""))
    with pytest.raises(RuntimeError, match="encerrado de fora .código -15"):
        I._noutro_processo(json.dumps)


def test_telas_de_vinculos_guardam_em_disco_inclusive_lista_vazia_e_nunca_a_falha(cache_vazio):
    from rotas import vinculos as V
    vezes = []
    for _ in range(2):
        assert V._cache("vazia", lambda: vezes.append(1) or []) == []
    I._cache.clear()                                                  # reinício do painel: a memória some, o disco fica
    assert len(vezes) == 1 and len(list(I._CACHE_DIR.glob("*.json"))) == 1
    for _ in range(2):
        assert V._cache("falha", lambda: vezes.append(1) or {"ok": False, "erro": "x"})["erro"] == "x"
    assert len(vezes) == 3


@pytest.mark.parametrize("atas,indisponivel", [(0, True), (12, None)])
def test_perdedoras_sem_nenhuma_ata_lida_diz_indisponivel(monkeypatch, atas, indisponivel):
    from compliance_agent import cruzamentos_intel as C
    from rotas import intel_contratacao as IC
    monkeypatch.setattr(C, "ler_cache_intel", lambda n: {"ok": True, "perdedoras": [], "n": 0, "cobertura_extracao": {"atas_entrada": atas}})
    assert _corpo(IC.api_intel_perdedoras()).get("indisponivel") is indisponivel


@precisa_pg
def test_reordenar_pula_job_preso_em_vez_de_esperar(con, esquema_tmp):  # noqa: F811
    from compliance_agent.fluxo import fila
    for c in "abc":
        fila.enfileirar(con, "periciar", f"periciar:{c}", {"processo": c}, prioridade=36)
    ids = [r[0] for r in con.execute("SELECT id FROM jobs ORDER BY id")]
    base = con.execute("SELECT now()").fetchone()[0]
    outro = fila.conectar(DSN, esquema_tmp)
    try:
        with outro.transaction():
            outro.execute("UPDATE jobs SET prioridade = 1 WHERE id = %s", (ids[1],))
            feito = []
            t = threading.Thread(target=lambda: feito.append(P.reordenar(con, [ids[2], ids[1], ids[0]], base)))
            t.start(); t.join(20)
            assert feito == [2]                                       # não esperou pelo job preso
    finally:
        outro.close()
    d = dict(con.execute("SELECT id, disponivel_em FROM jobs"))
    assert d[ids[2]] < d[ids[0]] < base                               # a ordem pedida, não a do id
