# -*- coding: utf-8 -*-
"""As chaves que tiram o Claude da tarefa (`llm/porta_assinatura`): a tarefa ESPERA, nenhuma outra IA assume."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from compliance_agent.llm import claude_motor as CM
from compliance_agent.llm import porta_assinatura as P


def _nunca(*a, **k):
    raise AssertionError("o Claude foi chamado com a chave ligada")


def test_opus_fora_so_barra_o_opus_nas_tarefas_de_juizo(monkeypatch):
    assert P.opus_fora("pericia_integral", CM.MODELO_JUIZO) is None            # sem a chave: nada muda
    monkeypatch.setenv(P.ENV_OPUS_FORA, "1")
    assert P.opus_fora("conferencia_opus", CM.MODELO_JUIZO)
    assert P.opus_fora("pericia_integral", CM.MODELO_VOLUME) is None           # Sonnet segue
    assert P.opus_fora("parecer_juridico", CM.MODELO_JUIZO) is None            # fora da perícia: Opus segue
    assert CM.pensar("conferencia_opus", "x", modelo=CM.MODELO_JUIZO, executar=_nunca) is None
    assert "Opus fora" in CM.ultimo_motivo


def test_sem_assinatura_barra_todo_modelo(monkeypatch):
    monkeypatch.setenv(P.ENV_SEM_ASSINATURA, "1")
    for modelo in (CM.MODELO_VOLUME, CM.MODELO_JUIZO):
        assert CM.pensar("lex_execucao", "x", modelo=modelo, executar=_nunca) is None
        assert "assinatura fora do fluxo" in CM.ultimo_motivo


@pytest.mark.parametrize("tarefa", ["leitura_integral", "pericia_integral", "conferencia_e12", "canario"])
def test_sem_assinatura_fecha_a_porta_do_ritmo_para_toda_tarefa(monkeypatch, tarefa):
    from compliance_agent.fluxo import ritmo as R
    monkeypatch.setenv(P.ENV_SEM_ASSINATURA, "1")
    assert "assinatura fora do fluxo" in R.motivo(object(), tarefa)            # nem chega a consultar o PG
    assert "assinatura fora do fluxo" in R.motivo_local(tarefa)


def test_o_freebuff_nao_volta_ao_codigo():
    """Dono 23/12/2026: «tira o freebuff do sistema pq nao funciona»."""
    raiz = Path(__file__).resolve().parents[1]
    r = subprocess.run(["git", "grep", "-liE", "import freebuff|freebuff_p\\.|JFN_FREEBUFF", "--", "compliance_agent", "tools", "rotas",
                        "server.py", "config"], cwd=raiz, capture_output=True, text=True)
    if r.returncode not in (0, 1):
        pytest.skip("sem git nesta cópia")
    assert r.stdout.split() == []
