# -*- coding: utf-8 -*-
"""30/12/2026: três entradas antigas no SIAFE não olhavam a trava do aviso da SEFAZ e podiam logar no meio da espera."""
from __future__ import annotations

import asyncio

import playwright.async_api
import playwright.sync_api
import pytest

from compliance_agent import siafe_login, siafe_ob_orcamentaria, siafe_session
from compliance_agent.collectors import siafe_ob


@pytest.fixture(autouse=True)
def _com_aviso(monkeypatch):
    def _abriu(*_a, **_k):
        raise AssertionError("abriu o navegador com o aviso da SEFAZ em vigor")
    monkeypatch.setattr(siafe_ob_orcamentaria, "_espera_do_aviso", lambda *_: 1800.0)
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", _abriu)
    monkeypatch.setattr(playwright.async_api, "async_playwright", _abriu)


def test_sessao_e_login_manual_nao_entram():
    assert siafe_session.login_with_mfa()["status"] == "aviso_sefaz"
    f = next(getattr(siafe_login, n) for n in dir(siafe_login) if "_creds()" in _fonte(getattr(siafe_login, n)) and n != "_creds")
    assert f()["status"] == "aviso_sefaz"


def _fonte(o) -> str:
    import inspect
    try:
        return inspect.getsource(o) if inspect.isfunction(o) else ""
    except (OSError, TypeError):
        return ""


def test_coleta_diaria_antiga_devolve_zero_com_motivo():
    r = asyncio.run(siafe_ob.run_daily_collection())
    assert r["status"] == "aviso_sefaz" and r["records_saved"] == 0 and r["errors"]
