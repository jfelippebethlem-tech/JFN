# -*- coding: utf-8 -*-
"""P8 (dono 29/11/2026: «pode gravar o valor na fila e priorizar»): a fila de conferência do Opus grava a OB PAGA
(SIAFE, régua única `ob_processo`) de cada item e confere primeiro o de maior valor. Sem OB = valor NULO e marcado
como consultado — INDISPONÍVEL nunca vira R$ 0,00."""
import json

import pytest

from compliance_agent.llm import conferencia_opus as Q


@pytest.fixture(autouse=True)
def _isola(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path / "dados"))
    monkeypatch.setenv("JFN_CONFERENCIA_DB", str(tmp_path / "conf.db"))
    monkeypatch.setenv("JFN_CONFERENCIA_SO_CAPTURA_COMPLETA", "0")   # porta: test_conferencia_captura_completa
    monkeypatch.setenv("JFN_CRUZAMENTO_DB", str(tmp_path / "cruz.db"))
    monkeypatch.setenv("JFN_CLAUDE_API", "0")


def _fila(con, itens):
    for it in itens:
        Q.enfileirar("pericia_execucao", it, f"entrada {it}", motor="groq",
                     resposta=json.dumps({"execucao_comprovada": "parcial", "nota_risco_execucao": 7}), con=con)


def test_grava_ob_paga_e_sem_ob_fica_nulo_e_consultado():
    con = Q.conectar()
    _fila(con, ["sei:SEI-1/1/2025", "sei:SEI-2/2/2025", "sei:SEI-3/3/2025"])
    pagos = {"SEI-1/1/2025": 1_500_000.0, "SEI-2/2/2025": 80_000.0}          # SEI-3 sem OB paga na base
    n = Q.valorar_pendentes(con, ob_de=lambda procs: {p: pagos[p] for p in procs if p in pagos})
    assert n == 2
    v = dict(con.execute("SELECT item, valor FROM fila"))
    assert v == {"sei:SEI-1/1/2025": 1_500_000.0, "sei:SEI-2/2/2025": 80_000.0, "sei:SEI-3/3/2025": None}
    assert con.execute("SELECT count(*) FROM fila WHERE valor_consultado_em IS NULL").fetchone()[0] == 0
    # segunda rodada não reconsulta quem já foi consultado (nem o que ficou sem OB)
    chamados = []
    Q.valorar_pendentes(con, ob_de=lambda procs: chamados.extend(procs) or {})
    assert chamados == []


def test_maior_valor_vem_primeiro_na_ordem():
    con = Q.conectar()
    _fila(con, ["sei:SEI-1/1/2025", "sei:SEI-2/2/2025", "sei:SEI-3/3/2025"])
    Q.valorar_pendentes(con, ob_de=lambda procs: {"SEI-2/2/2025": 9e6, "SEI-1/1/2025": 1e5})
    ordem = [r[0] for r in con.execute(f"SELECT item FROM fila WHERE status='pendente' {Q._ORDEM}")]
    assert ordem == ["sei:SEI-2/2/2025", "sei:SEI-1/1/2025", "sei:SEI-3/3/2025"]


def test_fonte_fora_nao_derruba_e_nao_marca():
    con = Q.conectar()
    _fila(con, ["sei:SEI-1/1/2025"])

    def quebra(procs):
        raise OSError("SIAFE local indisponível")
    assert Q.valorar_pendentes(con, ob_de=quebra) == 0
    assert con.execute("SELECT valor_consultado_em FROM fila").fetchone()[0] is None    # tenta de novo depois
