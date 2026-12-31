# -*- coding: utf-8 -*-
"""Pós-coleta do diário do SIAFE: recoleta de status das OBs intermediárias e Guias de Devolução, na MESMA janela
de sessão do diário (só roda depois de um login que deu certo — nunca pede MFA a ninguém de madrugada)."""
import asyncio

import pytest

from compliance_agent import siafe_runner as R


@pytest.fixture(autouse=True)
def _lock_isolado(tmp_path, monkeypatch):
    """`pos_coleta` chama o `refresh_lock` REAL: sem isto o teste renovava o lock de produção do SIAFE
    (data/sei_cache/siafe_lock.json) — um lock órfão de diário morto ganhava mais 30 min de vida (19/11/2026). E o
    `_log` REAL escrevia "pós-coleta 2026 gd: … ingeridas: 7" em data/siafe_runner.log, que é a SONDA da fonte
    `siafe_gd` da propagação: cada execução do teste virava um evento falso de GD ingerida."""
    monkeypatch.setattr(R, "_LOCK", tmp_path / "siafe_lock.json")
    monkeypatch.setattr(R, "_LOG", tmp_path / "siafe_runner.log")


async def _sem_lacuna(*a):
    return {"ok": True, "fila": 0, "dias": {}}


def test_pos_coleta_recolhe_lacunas_do_tfe_antes_do_status(monkeypatch):
    """24/12/2026: a recoleta das lacunas só existia no `--remediar`, fora do fluxo desde 25/11 — 13 dias parados e
    430 rodadas de sensor. Vem PRIMEIRO: o status costuma gastar o prazo comum inteiro."""
    ordem = []

    async def lacunas(ano, max_dias, prazo):
        ordem.append(("lacunas", ano, max_dias, prazo))
        return {"ok": True, "fila": 13, "dias": {}}

    async def status(*a):
        ordem.append(("status",))
        return {"ok": True}

    async def gd(*a):
        ordem.append(("gd",))
        return {"ok": True}
    monkeypatch.delenv("JFN_SIAFE_POS_DIARIO", raising=False)
    r = asyncio.run(R.pos_coleta(2026, minutos=40, _status=status, _gd=gd, _lacunas=lacunas, _relogio=lambda: 1_000.0))
    assert ordem == [("lacunas", 2026, R.POS_MAX_DIAS_TFE, 1_000.0 + 40 * 60), ("status",), ("gd",)]
    assert r["lacunas_tfe"]["fila"] == 13


def test_pos_coleta_roda_status_e_gd_com_prazo_comum(monkeypatch):
    vistos = {}

    async def status(ano, max_dias, prazo):
        vistos["status"] = (ano, max_dias, prazo)
        return {"ok": True, "dias": [{"data": "01/09/2026"}], "viraram_erro_no_pagamento": 2}

    async def gd(ano, max_ugs, ate):
        vistos["gd"] = (ano, max_ugs, ate)
        return {"ok": True, "ugs": [{"ug": "100100", "ingeridas": 7}]}
    monkeypatch.delenv("JFN_SIAFE_POS_DIARIO", raising=False)
    r = asyncio.run(R.pos_coleta(2026, minutos=40, _status=status, _gd=gd, _lacunas=_sem_lacuna,
                                 _relogio=lambda: 1_000.0))
    assert vistos["status"] == (2026, R.POS_MAX_DIAS, 1_000.0 + 40 * 60)
    assert vistos["gd"][0:2] == (2026, R.POS_MAX_UGS_GD) and "T" in vistos["gd"][2]
    assert r["status"]["viraram_erro_no_pagamento"] == 2 and r["gd"]["ugs"][0]["ingeridas"] == 7


def test_pos_coleta_desligavel_e_erro_de_uma_etapa_nao_derruba_a_outra(monkeypatch):
    async def quebra(*a):
        raise TimeoutError("browser_lock")

    async def gd(*a):
        return {"ok": True, "ugs": []}
    monkeypatch.setenv("JFN_SIAFE_POS_DIARIO", "0")
    assert asyncio.run(R.pos_coleta(2026, _status=quebra, _gd=gd)) == {"ok": True, "pulado": "JFN_SIAFE_POS_DIARIO=0"}
    monkeypatch.delenv("JFN_SIAFE_POS_DIARIO")
    r = asyncio.run(R.pos_coleta(2026, _status=quebra, _gd=gd, _lacunas=_sem_lacuna))
    assert r["status"]["ok"] is False and "TimeoutError" in r["status"]["erro"]
    assert r["gd"] == {"ok": True, "ugs": []}


def test_gd_nao_tenta_login_com_a_sessao_que_acabou_de_cair(monkeypatch):
    async def status(*a):
        return {"ok": True, "dias": [{"ok": True}, {"ok": False, "erro": "tela:TimeoutError"}, {"pulado": "prazo"}]}

    async def gd(*a):
        raise AssertionError("não devia entrar")
    monkeypatch.delenv("JFN_SIAFE_POS_DIARIO", raising=False)
    r = asyncio.run(R.pos_coleta(2026, _status=status, _gd=gd, _lacunas=_sem_lacuna))
    assert "sessão" in r["gd"]["pulado"]


def test_passada_propria_da_gd_leva_prazo_e_falha_quando_nenhuma_ug_vem():
    visto = []

    async def gd(ano, n, ate):
        visto.append((ano, n, ate))
        return {"ok": True, "ugs": [{"ug": "1", "ok": False, "etapa": "login"}, {"ug": "2", "pulada": "prazo"}]}
    r = asyncio.run(R.passada_gd(2026, 2, 45, _gd=gd, _hoje=lambda: False))
    assert r["ok"] is False and r["erro"] == "login" and visto[0][:2] == (2026, 2) and len(visto[0][2]) == 16


def test_passada_da_gd_nao_repete_o_que_o_diario_ja_colheu(tmp_path):
    import sqlite3
    db = tmp_path / "c.db"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE gd_siafe (coletado_em TEXT)")
        con.execute("INSERT INTO gd_siafe VALUES ('2026-12-22 05:32:50')")
    assert R.gd_colhida_hoje(db) is False
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO gd_siafe VALUES (datetime('now', 'localtime'))")
    assert R.gd_colhida_hoje(db) is True

    async def gd(*a):
        raise AssertionError("não era para entrar no SIAFE")
    assert asyncio.run(R.passada_gd(2026, _gd=gd, _hoje=lambda: True))["pulado"]


def test_etapa_que_passa_do_prazo_e_cortada_e_a_seguinte_nao_comeca():
    """31/12/2026: a releitura de status só via o prazo entre um dia e outro; o job morria nas 2 h e a diária recomeçava inteira."""
    chamadas = []

    async def status(a, max_dias, prazo):
        chamadas.append("status")
        await asyncio.sleep(30)

    async def gd(a, max_ugs, ate):
        chamadas.append("gd")
        return {"ok": True}

    r = asyncio.run(R.pos_coleta(2026, minutos=0.002, _status=status, _gd=gd, _lacunas=_sem_lacuna))
    assert r["status"]["ok"] is False and r["status"]["erro"].startswith("TimeoutError")
    assert r["gd"] == {"ok": True, "pulado": "prazo"} and chamadas == ["status"] and r["ok"] is True
