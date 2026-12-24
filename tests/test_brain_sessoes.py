# -*- coding: utf-8 -*-
"""Lembrança automática do cérebro: só o que é relevante, sem repetir na sessão, e memória em série não passa na frente."""
import sys
import types
from pathlib import Path

import pytest

from compliance_agent import cerebro_fts as F

DIR = Path(__file__).resolve().parents[1] / "deploy/vm2/brain"


class _Con:
    def execute(self, *_):
        return self

    def fetchone(self):
        return ("Comparador", "comparador", "unidade de medida dos preços", "comparador de preços por menor unidade de medida")

    def close(self):
        pass


@pytest.fixture
def s(monkeypatch):
    def mem(i, nota, assunto="x"):
        return {"id": i, "score": nota, "subject": assunto, "created_at": "2026-12-22T00:00", "content": f"memória {i}"}
    b = types.SimpleNamespace(recall=lambda q, k: [mem(1, 18.0), mem(2, 12.0), mem(3, 17.0, "alerta emendas"), mem(4, 0.0)])
    fts = types.SimpleNamespace(abrir=lambda p: _Con(), termos=F.termos, sem_acento=F.sem_acento,
                                consultar=lambda c, q, n: [{"nota": "a/comparador.md", "trecho": "trecho"}])
    for nome, m in (("brain_core", b), ("brain_notas", types.SimpleNamespace(FTS="x")), ("cerebro_fts", fts)):
        monkeypatch.setitem(sys.modules, nome, m)
    monkeypatch.syspath_prepend(str(DIR))
    monkeypatch.delitem(sys.modules, "brain_sessoes", raising=False)
    import brain_sessoes
    yield brain_sessoes
    sys.modules.pop("brain_sessoes", None)


def test_so_passa_o_relevante_e_nao_repete(s):
    q = "comparador de preços na mesma unidade de medida"
    assert [x["ref"] for x in s.lembrar(q, set())] == ["mem:1", "a/comparador.md"]
    assert s.lembrar(q, {"mem:1", "a/comparador.md"}) == []


def test_nota_sem_as_palavras_do_pedido_fica_fora(s):
    assert [x["ref"] for x in s.lembrar("prazo do boleto da conta de luz atrasada", set())] == ["mem:1"]


def test_pedido_de_uma_palavra_nao_busca(s):
    assert s.lembrar("segue", set()) == []
