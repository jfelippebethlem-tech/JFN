"""Rota /api/achados aceita entidade=cidade (código IBGE de 7 dígitos) e recusa id malformado."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rotas import achados as RA


def _cliente():
    app = FastAPI()
    app.include_router(RA.router)
    return TestClient(app)


def test_cidade_com_id_errado_e_400():
    r = _cliente().get("/api/achados?entidade=cidade&id=33045")
    assert r.status_code == 400 and "IBGE" in r.json()["erro"]


def test_cidade_chama_os_achados_da_cidade(monkeypatch):
    chamado = {}

    def falso(con, entidade, ident, **kw):
        chamado.update(entidade=entidade, ident=ident)
        return {"entidade": entidade, "id": ident, "achados": []}
    monkeypatch.setattr("compliance_agent.achados.achados", falso)
    monkeypatch.setattr("rotas.investigacao._cache_calc", lambda chave, ttl, f: f())
    monkeypatch.setattr(RA, "_con", lambda: __import__("sqlite3").connect(":memory:"))
    r = _cliente().get("/api/achados?entidade=cidade&id=3304557&governo=castro")
    assert r.status_code == 200 and chamado == {"entidade": "cidade", "ident": "3304557"}
