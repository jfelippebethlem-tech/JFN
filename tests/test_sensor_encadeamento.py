# -*- coding: utf-8 -*-
"""24/12/2026: o sensor dizia «966 processos esperando texto que ninguém vai extrair»; em 880 de 895 o texto já existia e a
leitura só esperava a vez. Vale o que falta de fato no PG da captura, não a última mensagem do trabalho."""
from types import SimpleNamespace

from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo import fila
from tools import automelhoria_geral as A


def test_so_acusa_o_processo_a_que_falta_texto_de_fato(monkeypatch):
    def execute(sql, *_):
        return SimpleNamespace(fetchall=lambda: [("falta",), ("ja-tem",)] if "esperando texto" in sql else [])
    con = SimpleNamespace(execute=execute, close=lambda: None)
    monkeypatch.setattr(fila, "conectar", lambda: con)
    monkeypatch.setattr(T, "conectar", lambda: con)
    monkeypatch.setattr(T, "deve_texto", lambda _con, p: p == "falta")
    itens = A.sensor_encadeamento()
    assert len(itens) == 1 and "falta" in str(itens) and "ja-tem" not in str(itens)
    monkeypatch.setattr(T, "deve_texto", lambda *_: False)
    assert A.sensor_encadeamento() == []
