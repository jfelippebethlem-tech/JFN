"""`/api/pago`: a resposta curta do Yoda para «quanto pagou». `ano=todos` conta cada credor uma vez só (22/12/2026)."""
import json

import pytest

from compliance_agent import ugs
from rotas import ug


@pytest.fixture
def pago(monkeypatch):
    visto = {}
    monkeypatch.setattr(ugs, "achar", lambda t: ["133100"])
    monkeypatch.setattr(ug, "_cache_calc", lambda chave, ttl, f: f())
    monkeypatch.setattr(ug, "_pago", lambda alvo, ano, credor: visto.update(alvo=alvo, ano=ano) or {"ok": True})
    return visto


@pytest.mark.parametrize("ano,esperado", [("todos", 0), ("TODOS", 0), ("2024", 2024)])
def test_ano_escolhido(pago, ano, esperado):
    assert json.loads(ug.api_pago(orgao="iterj", ano=ano).body)["ok"] and pago["ano"] == esperado


def test_ano_vazio_e_o_exercicio_corrente(pago):
    from datetime import date
    ug.api_pago(orgao="iterj")
    assert pago["ano"] == date.today().year


def test_ano_invalido_diz_o_que_aceita(pago):
    assert ug.api_pago(orgao="iterj", ano="ontem").status_code == 400
