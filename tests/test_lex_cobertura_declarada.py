# -*- coding: utf-8 -*-
"""O parecer diz quantos processos leu de quantos existem e o que falhou ao consultar (25/12/2026)."""
from __future__ import annotations

from compliance_agent import lex
from compliance_agent.lex_parecer import _lacunas, mapa_de_cobertura


def _analise(lidos, total, falhas=()):
    return {"ctx": {}, "leituras": [{"lido": True}] * lidos, "sei": [{}] * total, "falhas": list(falhas)}


def _linha_sei(a):
    return next(x for x in mapa_de_cobertura(a) if x[1].startswith("Íntegra dos processos SEI"))


def test_leitura_parcial_diz_n_de_m_e_nao_sai_verificada():
    a = _analise(3, 40)
    assert any("3 de 40 processos" in x for x in _lacunas(a))
    assert _linha_sei(a)[2:] == ("PENDENTE", "3 de 40 processo(s) lidos")


def test_leitura_completa_fica_verificada_sem_lacuna():
    a = _analise(2, 2)
    assert _linha_sei(a)[2] == "VERIFICADO" and not any("processos do fornecedor" in x for x in _lacunas(a))


def test_consulta_que_falha_aparece_no_parecer_e_nao_vira_ausencia():
    falhas: list[str] = []

    def quebra(_):
        raise RuntimeError("banco travado")
    assert lex._tentar(falhas, "contratos e compras diretas do TCE-RJ", quebra, "1", vazio=[]) == []
    lac = _lacunas(_analise(0, 0, falhas))
    assert any("falha na consulta" in x and "TCE-RJ" in x for x in lac)
    assert not any(x.startswith("nenhum contrato") for x in lac)
