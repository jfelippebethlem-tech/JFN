# -*- coding: utf-8 -*-
"""Triagem de processo SIMPLES (dono 29/11/2026): vai ao Sonnet na perícia integral, não ao Opus."""
import sqlite3

from compliance_agent import triagem_simples as T


def _con():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ob_orcamentaria_siafe(credor TEXT, nome_credor TEXT, status TEXT DEFAULT 'Contabilizado')")
    c.execute("CREATE TABLE contratos_tcerj(sei_norm TEXT, valor_contrato REAL)")
    c.execute("CREATE TABLE contratos_siga(sei_norm TEXT, valor_contrato REAL)")
    c.execute("CREATE TABLE ne_siafe(processo TEXT, valor REAL)")
    c.executemany("INSERT INTO ob_orcamentaria_siafe(credor, nome_credor) VALUES(?,?)", [
        ("11128809000101", "Fundo Municipal De Saude De Duque De Caxias"),
        ("00000000000191", "Banco Do Brasil S/a"), ("00360305000104", "Caixa Economica Federal"),
        ("01773012000100", "LUMINUS ELETRICIDADE GERADORES E SERVICOS EIRELI"),
        ("10547330000100", "Hydra Engenharia E Saneamento Ltda")])
    return c


def _obs(*credores, valor=2_000_000.0):
    return {"n": len(credores), "total": valor * len(credores),
            "obs": [{"credor": c, "valor_efetivo": valor} for c in credores]}


def test_conta_recorrente_so_com_cnpj_da_lista_fechada():
    c = _con()
    r = T.classificar("SEI-1/1/2025", _obs("60444437000146", "33050071000158"), c)       # Light + Ampla/Enel
    assert r["simples"] and r["regra"] == "conta_recorrente" and r["categorias"] == ["energia"]
    # controle negativo: empreiteira de SANEAMENTO (obra) e processo MISTO não são conta
    assert not T.classificar("SEI-1/1/2025", _obs("10547330000100"), c)["simples"]
    assert not T.classificar("SEI-1/1/2025", _obs("60444437000146", "10547330000100"), c)["simples"]


def test_repasse_a_orgao_publico_por_cnpj_ug_ou_nome():
    c = _con()
    assert T.classificar("SEI-1/1/2025", _obs("00000000000191", "00360305000104"), c)["regra"] == "repasse_publico"
    assert T.classificar("SEI-1/1/2025", _obs("294200"), c)["regra"] == "repasse_publico"            # UG do Estado
    assert T.classificar("SEI-1/1/2025", _obs("11128809000101"), c)["regra"] == "repasse_publico"    # fundo municipal
    # controle negativo: empresa privada de nome «elétrico» fora da lista fechada não é conta nem órgão público
    assert not T.classificar("SEI-1/1/2025", _obs("01773012000100"), c)["simples"]


def test_valor_baixo_pelo_contrato_e_sem_contrato_pelo_maior_entre_empenhado_e_pago():
    c = _con()
    c.execute("INSERT INTO contratos_tcerj VALUES('112025', 800000.0)")
    r = T.classificar("SEI-1/1/2025", _obs("10547330000100", valor=300_000.0), c)
    assert r["simples"] and r["regra"] == "valor_baixo" and r["fonte_valor"] == "contrato"
    # contrato pequeno com pago ACIMA do teto (aditivo/inconsistência): não é simples
    assert not T.classificar("SEI-1/1/2025", _obs("10547330000100", valor=3_000_000.0), c)["simples"]
    c.execute("INSERT INTO ne_siafe VALUES('SEI-020002/00001/2025', 600000.0)")
    r = T.classificar("SEI-020002/000001/2025", _obs("10547330000100", valor=400_000.0), c)
    assert r["simples"] and r["fonte_valor"] == "empenho_e_ob" and r["valor_ref"] == 600_000.0
    assert not T.classificar("SEI-020002/000001/2025", _obs("10547330000100", valor=1_200_000.0), c)["simples"]
    # sem contrato, sem empenho e sem OB: não há base — fica com o Opus
    assert not T.classificar("SEI-020003/000001/2025", {"n": 0, "total": 0.0, "obs": []}, c)["simples"]


def test_contrato_acima_do_teto_nao_e_simples_mesmo_com_pouco_pago():
    c = _con()
    c.execute("INSERT INTO contratos_siga VALUES('112025', 5000000.0)")
    assert not T.classificar("SEI-1/1/2025", _obs("10547330000100", valor=10_000.0), c)["simples"]


def test_pericia_integral_escolhe_sonnet_so_no_simples(monkeypatch):
    from compliance_agent import pericia_integral as P
    from compliance_agent.llm import claude_motor as M
    assert P.modelo_da_pericia({"triagem": {"simples": True}}) == M.MODELO_VOLUME
    assert P.modelo_da_pericia({"triagem": {"simples": False}}) == M.MODELO_JUIZO
    assert P.modelo_da_pericia({}) == M.MODELO_JUIZO                       # sem triagem: Opus
    monkeypatch.setenv("JFN_INTEGRAL_TRIAGEM", "0")
    assert P._triagem("SEI-020001/000001/2025", None)["simples"] is False


def test_e11_usa_o_mesmo_sonnet_e_volta_ao_opus_sem_triagem(monkeypatch):
    from compliance_agent.aplicacao.estagios import periciar as E11
    from compliance_agent.llm import claude_api
    assert E11.MODELO_SIMPLES == claude_api.MODELO_VOLUME and E11.MODELO == claude_api.MODELO_JUIZO
    c = _con()
    monkeypatch.setattr("compliance_agent.ob_processo.obs_por_processo",
                        lambda con, ps, **k: {"020001/1/2025": _obs("60444437000146")})
    monkeypatch.delenv("JFN_PERICIA_JUIZ", raising=False)
    assert E11.JUIZ_PADRAO == E11.MODELO                                            # dono 21/12: sem perder para o Opus
    assert E11.modelo_da_triagem("SEI-020001/000001/2025", c) == E11.MODELO_SIMPLES
    monkeypatch.setenv("JFN_PERICIA_JUIZ", "claude-sonnet-5-6")                     # a troca, quando validada
    assert E11.modelo_da_triagem("SEI-020001/000001/2025", c) == "claude-sonnet-5-6" in claude_api.PRECOS
    monkeypatch.delenv("JFN_PERICIA_JUIZ")
    monkeypatch.setenv("JFN_INTEGRAL_TRIAGEM", "0")
    assert E11.modelo_da_triagem("SEI-020001/000001/2025", c) == E11.MODELO
