# -*- coding: utf-8 -*-
"""Parecer Lex de ÓRGÃO × SUB-03 (inocente testada com documento) e SUB-06 (presunção de inocência).

Caso real: LOTERJ (UG 203100), reprovado pelo juiz de 21/11 a 23/12/2026. O parecer não lê contrato, edital nem ata, e
mesmo assim dizia que "os dados refutam" a explicação inocente; nomeava pessoa física como exemplo de concorrência
simulada; pedia "certames" de rubrica de premiação; e homônimos se sobrescreviam no pago por favorecido.
Nomes e valores abaixo são fictícios."""
from __future__ import annotations

import pytest

from compliance_agent import lex_fatos as lf
from compliance_agent.lex_orgao import _achados_orgao, _parecer_orgao_md
from compliance_agent.lex_redflags import _exculpatorio, _grau


def _ob(credor, nome, valor, n):
    return {"numero_ob": f"2025OB{n:05d}", "data": "2025-01-10", "ug_emitente": "999999", "credor": credor,
            "nome_credor": nome, "valor": valor, "exercicio": 2025}


@pytest.fixture
def parecer():
    base = {"estado": lf.VERIFICADO, "tipo": "orgao", "regularizacoes": [], "nao_pagas": [], "pagas": [
        _ob("11222333000181", "ALFA INTERMEDIACOES LTDA", 4_000_000.0, 1),
        _ob("200000001", "PREMIOS FICTICIOS", 3_000_000.0, 2),
        _ob("22333444000155", "BETA EVENTOS LTDA", 3_000_000.0, 3)]}
    ctx = {"nome": "ORGAO FICTICIO", "ug": "999999", "data": "2026-12-23", "pagamentos": lf.pagamentos(base),
           "anomalia_receita": {
               "ok": True,
               "rede_mesmo_orgao": [{"nome_socio": "FULANO DE TAL FICTICIO", "n_fornecedores": 4, "eh_pj": False}],
               "sem_fins_lucrativos": [{"razao_social": "OBRA SOCIAL FICTICIA", "total": 60_000_000.0}],
               "socio_unico_alto_valor": [{"razao_social": "BETA EVENTOS LTDA", "total": 3_000_000.0}]}}
    achados = _achados_orgao(ctx)
    emoji, rotulo, just = _grau(achados)
    return _parecer_orgao_md(ctx, {"achados": achados, "emoji": emoji, "rotulo": rotulo, "just": just, "base": base,
                                   "conluio_md": ""})


def test_sem_documento_lido_a_defesa_nao_e_dada_por_refutada(parecer):
    assert "**refutam**" not in parecer and "| Sim |" not in parecer
    assert "não foi testada" in parecer and "Não testada" in parecer
    # a representação segue proposta, mas condicionada ao documento
    assert "só se o documento requisitado confirmar" in parecer


def test_defesa_testada_continua_podendo_ser_refutada():
    """Controle: o parecer de fornecedor (que lê processo) não muda."""
    (e,) = _exculpatorio([{"rf": "R8", "grav": 4, "obs": "x"}])
    assert e["sobrevive"] is False and e["encaminhamento"] == "representação"
    (e,) = _exculpatorio([{"rf": "R8", "grav": 4, "obs": "x", "defesa_testada": False}])
    assert e["sobrevive"] is True and e["testada"] is False


def test_administrador_comum_nao_nomeia_pessoa_nem_imputa_conduta(parecer):
    assert "**1** administrador(es)" in parecer                       # o fato medido continua lá
    assert "FULANO" not in parecer
    for termo in ("concorrência simulada/", "Art. 337-F", "quase-prova", "laranja"):
        assert termo not in parecer, termo
    assert "grupo econômico" in parecer                               # a explicação inocente é a do fato medido
    assert "especificação restritiva" not in parecer


def test_inscricao_generica_nao_vira_pedido_de_certame(parecer):
    dil = [ln for ln in parecer.split("\n") if "Requisitar à UG" in ln]
    assert any("ALFA INTERMEDIACOES" in ln and "certames" in ln for ln in dil)
    premio = [ln for ln in dil if "PREMIOS FICTICIOS" in ln]
    assert premio and all("certames" not in ln and "prestação de contas" in ln for ln in premio)


def test_homonimos_somam_no_pago_por_favorecido():
    """Matriz e filial com a mesma grafia: a última sobrescrevia a outra e inflava o percentual do maior."""
    p = lf.pagamentos({"estado": lf.VERIFICADO, "tipo": "orgao", "pagas": [
        _ob("11222333000181", "IMPRENSA FICTICIA", 300.0, 1), _ob("11222333000262", "IMPRENSA FICTICIA", 50.0, 2),
        _ob("22333444000155", "ALFA LTDA", 320.0, 3)]})
    assert p["por_favorecido_geral"] == {"IMPRENSA FICTICIA": 350.0, "ALFA LTDA": 320.0}
    assert list(p["por_favorecido_geral"])[0] == "IMPRENSA FICTICIA"
    assert sum(p["por_favorecido_geral"].values()) == p["total_geral"]
