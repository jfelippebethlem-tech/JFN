# -*- coding: utf-8 -*-
"""E8: 2º leitor grátis (particle-1 pela Kilo) SOMA ao Haiku — desligado por padrão; duplicata sai; fato novo
verificado entra com a proveniência dele; valor divergente no mesmo trecho vira CONFLITO nos dois (nunca VERIFICADO)."""
from compliance_agent.aplicacao.estagios import fatos as E8


def _f(ini, fim, valor, tipo="valor", estado=E8.VERIFICADO, doc="sei:1"):
    return {"doc_id": doc, "tipo": tipo, "valor": valor, "inicio": ini, "fim": fim, "estado": estado,
            "citacao": "x", "descricao": "d"}


def test_desligado_por_padrao(monkeypatch):
    monkeypatch.delenv(E8.ENV_SEGUNDO_LEITOR, raising=False)
    assert E8.segundo_leitor() is None
    monkeypatch.setenv(E8.ENV_SEGUNDO_LEITOR, "kilo")
    assert callable(E8.segundo_leitor())


def test_duplicata_nao_entra_e_fato_novo_entra_com_o_motor_dele():
    h = [_f(10, 40, "R$ 1.000,00")]
    out = E8.somar_leituras(h, [_f(12, 38, "R$ 1.000,00"), _f(100, 140, "R$ 7,00")])
    assert len(out) == 2 and out[1]["motor"] == E8.MOTOR_KILO and out[1]["estado"] == E8.VERIFICADO
    assert out[0]["estado"] == E8.VERIFICADO and "motor" not in out[0]


def test_valor_divergente_no_mesmo_trecho_vira_conflito_nos_dois():
    out = E8.somar_leituras([_f(10, 40, "R$ 1.000,00")], [_f(15, 35, "R$ 1.900,00")])
    assert [f["estado"] for f in out] == [E8.CONFLITO, E8.CONFLITO]


def test_fato_do_segundo_que_falhou_a_ancora_nao_entra():
    out = E8.somar_leituras([], [_f(1, 30, "R$ 5,00", estado=E8.FALHA_CITACAO)])
    assert out == []


def test_outro_documento_ou_tipo_nao_e_conflito():
    out = E8.somar_leituras([_f(10, 40, "R$ 1.000,00")], [_f(10, 40, "R$ 2,00", doc="sei:2"),
                                                          _f(10, 40, "10/01/2026", tipo="data")])
    assert [f["estado"] for f in out] == [E8.VERIFICADO] * 3


def test_kilo_que_falha_devolve_none_e_o_haiku_segue(monkeypatch):
    from compliance_agent.llm import free_llm as FL
    monkeypatch.setenv(E8.ENV_SEGUNDO_LEITOR, "kilo")

    def boom(*a, **k):
        raise FL.ModeloNaoGratis("fora da lista")
    monkeypatch.setattr(FL, "extra_chat", boom)
    assert E8.segundo_leitor()("s", "t") is None
