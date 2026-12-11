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


def test_indice_do_processo_lista_todos_os_documentos_e_a_fatia_de_cada():
    p = P.Preparo(processo="080002/1/2026", eixos=("execucao",),
                  originais={"a": {"titulo": "Contrato"}, "b": {"titulo": "Nota fiscal"}},
                  fatias=[P.Fatia(idx=0, chave="k0", mapa={}, documentos=[], doc_ids=["a"]),
                          P.Fatia(idx=1, chave="k1", mapa={}, documentos=[], doc_ids=["b"])])
    ind = P.indice_do_processo(p)
    assert ind[0].startswith("ÍNDICE DOS DOCUMENTOS DO PROCESSO")
    assert "- a — Contrato (fatia 1)" in ind and "- b — Nota fiscal (fatia 2)" in ind


def test_formato_de_saida_no_sistema_fora_da_chave_do_laudo():
    s = P.sistema(tuple(P._EIXO))
    assert P.FORMATO_SAIDA_TEXTO in s and "ponto omitido vale «indeterminado»" in s
    assert P.FORMATO_SAIDA not in P.PROMPT_VERSION                      # não re-pericia o acervo
    assert P.release_ia(P.MODELO, ("execucao",))["formato_saida"] == P.FORMATO_SAIDA


def test_ponto_omitido_vale_indeterminado_como_o_escrito():
    """A economia de saída não muda o julgamento: omitir o ponto = escrever «indeterminado»."""
    ids = [x["id"] for x in P._EIXO["execucao"]["pontos"]]
    cheio = {"grau": 0, "pontos": {i: "indeterminado" for i in ids} | {ids[0]: "conforme"}, "achados": []}
    curto = {"grau": 0, "pontos": {ids[0]: "conforme"}, "achados": []}
    a = P.validar_eixo("execucao", cheio, {}, {}, ob_paga=None)
    b = P.validar_eixo("execucao", curto, {}, {}, ob_paga=None)
    assert a["pontos"] == b["pontos"] and a["grau"] == b["grau"]
