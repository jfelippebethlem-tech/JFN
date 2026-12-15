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


# ── 14/12/2026: eixo cujas lacunas/diligências já encheram o laudo ────────────────────────────────────────
def _c(lac: int, dil: int, rejeitado=None) -> dict:
    return {"execucao": {"lacunas": [f"L{i}" for i in range(lac)], "diligencias": [f"D{i}" for i in range(dil)],
                         "rejeitado": rejeitado}}


def test_esgotados_faz_a_mesma_conta_do_agregar():
    assert P.esgotados([]) == {}
    assert P.esgotados([_c(19, 9)]) == {}
    assert P.esgotados([_c(20, 3)]) == {"execucao": ["lacunas"]}
    assert P.esgotados([_c(10, 5), _c(10, 5)]) == {}                          # repetidos não contam: 10 + 5 distintos
    assert P.esgotados([_c(25, 10, rejeitado="x")]) == {}                     # eixo rejeitado não entra no laudo
    assert P.esgotados([_c(20, 10)]) == {"execucao": ["lacunas", "diligencias"]}


def test_aviso_so_com_o_interruptor_e_fica_fora_do_prefixo(monkeypatch):
    esg = {"execucao": ["lacunas"]}
    monkeypatch.delenv(P.ENV_LACUNAS_ESGOTADAS, raising=False)
    assert P.aviso_esgotados(esg) == ""
    monkeypatch.setenv(P.ENV_LACUNAS_ESGOTADAS, "1")
    assert P.aviso_esgotados(None) == "" and "execucao: lacunas" in P.aviso_esgotados(esg) and "achados" in P.aviso_esgotados(esg)
    cab = "PROCESSO 080002/1/2026 — fatia 3 de 9" + P.aviso_esgotados(esg)
    s1, u1 = P.prefixo_do_processo("SIS", cab + "\nPAGAMENTO: R$ 1,00")
    s2, _ = P.prefixo_do_processo("SIS", "PROCESSO 080002/1/2026 — fatia 2 de 9\nPAGAMENTO: R$ 1,00")
    assert u1 == cab and s1 == s2                                              # o prefixo cacheado não muda


# ── 14/12/2026: pontos curtos v2 (id + letra, depois dos achados) ─────────────────────────────────────────
def test_ler_pontos_aceita_longo_e_curto_por_id():
    ids = ("X1", "X2", "X3", "X4")
    assert P.ler_pontos({"X1": "conforme", "X2": "Não se aplica", "X3": "lixo"}, ids) == {
        "X1": "conforme", "X2": "nao_se_aplica", "X3": "indeterminado", "X4": "indeterminado"}
    assert P.ler_pontos("X1c X3d X2x", ids) == {"X1": "conforme", "X2": "nao_se_aplica", "X3": "desconforme",
                                                "X4": "indeterminado"}            # fora de ordem e faltando: ok
    assert P.ler_pontos("X1: c  X2=i  X9d", ids)["X1"] == "conforme" and P.ler_pontos(None, ids)["X4"] == "indeterminado"


def test_formato_longo_intacto_e_curto_poe_pontos_depois_dos_achados(monkeypatch):
    monkeypatch.delenv(P.ENV_PONTOS_CURTOS, raising=False)
    longo = P.sistema(("execucao",))
    assert '"pontos": {"<id>": "conforme|desconforme|nao_se_aplica|indeterminado"}, "achados"' in longo
    monkeypatch.setenv(P.ENV_PONTOS_CURTOS, "1")
    curto = P.sistema(("execucao",))
    assert curto.index('"achados"') < curto.index('"pontos"') and "id + letra" in curto
    assert "NÃO reduz o julgamento" in curto
