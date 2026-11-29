# -*- coding: utf-8 -*-
"""Triagem de alertas: consenso de 2 grátis como 1º filtro (flag desligada por padrão). Só ⚪ com as duas leituras
válidas e iguais fecha sem o Claude — e PENDENTE, nunca VERIFICADO; divergência, citação falsa e 🔴/🟡 vão ao Opus."""
import json

from compliance_agent import triagem_alertas as T

A = {"id": 7, "tipo": "acumulacao", "severidade": "media", "titulo": "Servidor com dois vínculos",
     "descricao": "Carga horária somada de 80 horas semanais em dois órgãos", "evidencias": "{}"}
CIT = "Carga horária somada de 80 horas semanais"


def _r(p, cit=CIT):
    return T.interpretar(json.dumps({"prioridade": p, "nota": 3, "citacao": cit, "justificativa": "j",
                                     "proximo_passo": "x"}))


def test_flag_desligada_nao_faz_nada(monkeypatch):
    monkeypatch.delenv(T.ENV_CONSENSO, raising=False)
    assert T.consenso_ativo() is False and T.triar_consenso_gratis(None) == []


def test_consenso_em_falso_positivo_fecha():
    assert T.decidir_consenso(A, _r("provavel_falso_positivo"), _r("provavel_falso_positivo"))[0] == "fecha"


def test_divergencia_vai_ao_claude():
    rota, motivo = T.decidir_consenso(A, _r("provavel_falso_positivo"), _r("monitorar"))
    assert rota == "claude" and "divergiram" in motivo


def test_vermelho_ou_amarelo_sempre_ao_claude_mesmo_com_consenso():
    assert T.decidir_consenso(A, _r("aprofundar"), _r("aprofundar"))[0] == "claude"
    assert T.decidir_consenso(A, _r("monitorar"), _r("monitorar"))[0] == "claude"


def test_citacao_inexistente_vai_ao_claude():
    rota, motivo = T.decidir_consenso(A, _r("provavel_falso_positivo", "trecho que não existe no alerta"),
                                      _r("provavel_falso_positivo"))
    assert rota == "claude" and "descartada" in motivo


def test_grava_pendente_e_so_a_divergencia_pede_opus(monkeypatch):
    import sqlite3
    con = sqlite3.connect(":memory:")
    T.garantir(con)
    monkeypatch.setattr(T, "selecionar", lambda c, n: [A, {**A, "id": 8}])
    respostas = iter([json.dumps({"prioridade": "provavel_falso_positivo", "nota": 1, "citacao": CIT}),
                      json.dumps({"prioridade": "provavel_falso_positivo", "nota": 2, "citacao": CIT}),
                      json.dumps({"prioridade": "provavel_falso_positivo", "nota": 1, "citacao": CIT}),
                      json.dumps({"prioridade": "aprofundar", "nota": 8, "citacao": CIT})])
    ler = lambda p, s: next(respostas)  # noqa: E731
    out = T.triar_consenso_gratis(con, 2, ler_a=ler, ler_b=ler)
    assert [x["rota"] for x in out] == ["fecha", "claude"]
    rows = con.execute("SELECT alerta_id, estado, opus_pendente FROM alertas_triagem ORDER BY alerta_id").fetchall()
    assert rows == [(7, T.PENDENTE, 0), (8, T.PENDENTE, 1)]
