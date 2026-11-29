# -*- coding: utf-8 -*-
"""P4: teto de raciocínio por tarefa (`--effort`), desligado por padrão, nunca com --bare (assinatura)."""
from compliance_agent.llm import claude_motor as M


def test_sem_variavel_o_comando_e_o_de_antes(monkeypatch):
    monkeypatch.delenv("JFN_CLAUDE_ESFORCO", raising=False)
    assert M.esforco_da_tarefa("pericia_integral") is None
    cmd = M.montar_comando("claude-opus-5-5", "s", (), M.esforco_da_tarefa("pericia_integral"))
    assert "--effort" not in cmd and "--bare" not in cmd


def test_esforco_so_na_tarefa_listada(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_ESFORCO", "pericia_integral=medium, conferencia_opus=LOW")
    assert M.esforco_da_tarefa("pericia_integral") == "medium"
    assert M.esforco_da_tarefa("conferencia_opus") == "low"
    assert M.esforco_da_tarefa("juiz_qualidade") is None
    cmd = M.montar_comando("claude-opus-5-5", "s", (), "medium")
    assert cmd[cmd.index("--effort") + 1] == "medium" and "--bare" not in cmd


def test_nivel_invalido_e_ignorado(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_ESFORCO", "pericia_integral=turbo")
    assert M.esforco_da_tarefa("pericia_integral") is None
