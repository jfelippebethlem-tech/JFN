# -*- coding: utf-8 -*-
"""Perícia fatia a fatia: o contexto do processo vai ao prefixo (sistema) e é idêntico entre as fatias — 11/12/2026."""
from compliance_agent.aplicacao.estagios import periciar as P


def _instr(i: int) -> str:
    return "\n".join([f"PROCESSO 080002/1/2026 — fatia {i} de 3", "PAGAMENTO: R$ 1,00", "EIXOS A JULGAR: execucao", "FICHA: x"])


def test_contexto_do_processo_vai_ao_sistema_e_e_igual_entre_fatias():
    s1, u1 = P.prefixo_do_processo("SIS", _instr(1))
    s2, u2 = P.prefixo_do_processo("SIS", _instr(2))
    assert s1 == s2 and s1.startswith("SIS") and "PAGAMENTO: R$ 1,00" in s1 and "FICHA: x" in s1
    assert u1 == "PROCESSO 080002/1/2026 — fatia 1 de 3" and u2.endswith("fatia 2 de 3")
    assert "fatia" not in s1.split("CONTEXTO DO", 1)[1].split("\n", 1)[1]


def test_instrucao_sem_cabecalho_fica_como_estava():
    assert P.prefixo_do_processo("SIS", "outra coisa\nlinha") == ("SIS", "outra coisa\nlinha")


def test_juiz_manda_o_contexto_no_sistema(monkeypatch):
    from compliance_agent.adaptadores.llm import gateway as G
    vistos = []

    class R:
        texto, modelo = "{}", "claude-opus-5-5"
    monkeypatch.setattr(G, "chamar", lambda tarefa, msgs, **kw: vistos.append(msgs) or R())
    monkeypatch.setattr(P, "motivo_assinatura", lambda *_a, **_k: None)
    P.juiz_assinatura()("SIS", _instr(1), [])
    assert vistos[0][0]["content"].startswith("SIS\n\n=== CONTEXTO DO PROCESSO 080002/1/2026")
    assert vistos[0][1]["content"] == "PROCESSO 080002/1/2026 — fatia 1 de 3"
