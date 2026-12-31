# -*- coding: utf-8 -*-
"""Partes puras do detector TAC × favorecimento: chave de casamento por nome e grau do agente público."""
from __future__ import annotations

from tools.doerj_tac_favorecimento import grau_agente, tokens


def test_tokens_ignora_forma_juridica_e_acentos():
    assert tokens("BRAVO ASSESSORIA E SERVIÇOS EMPRESARIAIS LTDA") == ["BRAVO", "ASSESSORIA"]
    assert tokens("LEFE EMERGÊNCIAS MÉDICAS LTDA") == ["LEFE", "EMERGENCIAS"]
    assert tokens("LTDA") == []


def test_agente_da_saude_e_vermelho_outros_amarelo():
    assert grau_agente("FUNDACAO SAUDE DO ESTADO DO RIO DE JANEIRO") == "🔴"
    assert grau_agente("Secretaria de Estado de Saúde") == "🔴"
    assert grau_agente("SECRETARIA DE ESTADO DE POLICIA MILITAR") == "🟡"
    assert grau_agente(None) == "🟡"
    assert grau_agente("PREFEITURA DO RIO — RioSaúde (RS/PRE)") == "🟡"   # saúde municipal não é o contratante do TAC


# ── 10/09/2026: contrato venceu → TAC no mês seguinte (TUISE × HETO: contrato até 13/01/2026, TAC desde 14/01/2026) ──
from tools.doerj_tac_favorecimento import contrato_vencido_para_tac, periodos_dos_tacs


def test_periodos_dos_tacs_le_o_periodo_indenizado():
    objs = ["indenização … no período de 14/01/2026 a 31/01/2026, conforme", "sem período", "no período de 01/02/2026 a 28/02/2026."]
    assert periodos_dos_tacs(objs) == [("2026-01-14", "2026-01-31"), ("2026-02-01", "2026-02-28")]


def test_contrato_vencido_no_dia_anterior_ao_tac_e_vermelho_quando_nada_mais_vige():
    ctr = [("2025-01-13", "2026-01-13", 30839124.84)]
    r = contrato_vencido_para_tac(ctr, [("2026-01-14", "2026-01-31"), ("2026-02-01", "2026-02-28")])
    assert r["grau"] == "🔴" and r["n"] == 2 and r["casos"][0]["dias"] == 1   # jan e fev caem na janela de 45 dias
    # outro contrato ainda vigente na data → 🟡 (pode ser outra unidade)
    ctr2 = ctr + [("2025-06-01", "2026-06-01", 9e6)]
    assert contrato_vencido_para_tac(ctr2, [("2026-01-14", "2026-01-31")])["grau"] == "🟡"
    # TAC 200 dias depois do fim: não é "o dia seguinte" — sem sinal
    assert contrato_vencido_para_tac(ctr, [("2026-08-01", "2026-08-31")]) is None
    assert contrato_vencido_para_tac([], [("2026-01-14", "2026-01-31")]) is None


def test_chaves_do_objeto_e_ug_do_orgao():
    from tools.doerj_tac_favorecimento import chaves_objeto, ug_do_orgao
    assert chaves_objeto("Tem por objeto a indenização pela prestação de serviços de apoio técnico assistencial, para UPA 24h Penha") == ["APOIO", "TECNICO", "ASSISTENCIAL"]
    assert chaves_objeto("Tem por objeto a indenização pela prestação de serviços médicos, para UPA 24h Campos") == ["MEDICOS"]
    assert ug_do_orgao("Fundação Saúde do Estado do Rio de Janeiro") == "294200" and ug_do_orgao("Secretaria de Estado de Educação") == "180100"
    assert ug_do_orgao("INSTITUTO VITAL BRAZIL S/A") is None


# ── 25/12/2026: 147 de 730 CNPJs eram de outra empresa (casava pelas duas primeiras palavras do nome) ──
def _base():
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE contratos_tcerj (fornecedor TEXT, cnpj TEXT);
        CREATE TABLE socios_fornecedor (razao TEXT, cnpj TEXT);
        CREATE TABLE empresas (razao_social TEXT, cnpj TEXT);
        CREATE TABLE ob_orcamentaria_siafe (processo TEXT, credor TEXT, nome_credor TEXT, status TEXT DEFAULT 'Contabilizado',
            status_envio TEXT DEFAULT '', tipo_regularizacao TEXT DEFAULT '');
        CREATE TABLE doerj_tac (fornecedor TEXT, cnpj TEXT, valor REAL, processo TEXT);
        CREATE TABLE compras_diretas_tcerj (processo TEXT, fornecedor TEXT, valor REAL, ano_processo INT, afastamento TEXT, enquadramento_legal TEXT);
    """)
    return con


def test_cnpj_do_tac_so_com_prova_e_grafias_da_mesma_empresa_somam():
    from tools.doerj_tac_favorecimento import empresas_dos_tacs
    con = _base()
    con.executemany("INSERT INTO contratos_tcerj VALUES (?,?)", [
        ("MOBILESAT AUTO SEG RASTREIO LTDA", "28711082000100"), ("ALFA CLINICA MEDICA LTDA", "11111111000111"),
        ("GEMEA LTDA", "22222222000122"), ("GEMEA EIRELI", "33333333000133")])
    tac = lambda nome, n, proc="": [(nome, None, 10.0, f"{proc}{i}") for i in range(n)]
    con.executemany("INSERT INTO doerj_tac VALUES (?,?,?,?)", tac("ALFA CLÍNICA MÉDICA LTDA", 2) + tac("Alfa Clinica Medica Ltda, inscrita no", 2)
                    + tac("AUTO SEG RASTREIO COMERCIO LTDA", 3) + tac("GÊMEA LTDA", 3) + tac("NOVA RAZAO LTDA", 4, "p") + tac("CEDEU LTDA", 4, "b"))
    con.executemany("INSERT INTO ob_orcamentaria_siafe (processo, credor, nome_credor) VALUES (?,?,?)", [(f"p{i}", "44444444000144", "ANTIGA DENOMINACAO SA") for i in range(4)]
                    + [(f"b{i}", "60746948000112", "Banco Bradesco S.a.") for i in range(4)])
    e = {x["fornecedor"]: x for x in empresas_dos_tacs(con, 3)}
    alfa = next(x for x in e.values() if x["cnpj"] == "11111111000111")
    assert (alfa["n"], alfa["soma"], len(alfa["grafias"])) == (4, 40.0, 2)
    assert e["AUTO SEG RASTREIO COMERCIO LTDA"]["cnpj"] is None      # duas palavras iguais não são prova
    assert e["GÊMEA LTDA"]["cnpj"] is None                           # homônimos: não se escolhe
    assert e["NOVA RAZAO LTDA"]["cnpj"] == "44444444000144"          # o Estado paga sempre este CNPJ
    assert e["CEDEU LTDA"]["cnpj"] is None                           # banco que recebeu o crédito cedido


def test_compra_direta_conta_processo_e_nao_item():
    from tools.doerj_tac_favorecimento import emergencias_por_empresa
    con = _base()
    con.executemany("INSERT INTO compras_diretas_tcerj VALUES (?,?,?,?,?,?)", [("1", "ALFA LTDA", 100.0, 2024, "Emergência", "")] * 5
                    + [("2", "ALFA LTDA", 50.0, 2025, "Emergência", ""), ("3", "ALFA LTDA", 9.0, 2025, "Inexigibilidade", "")])
    assert emergencias_por_empresa(con) == {"ALFA": {"n": 2, "soma": 150.0, "anos": [2024, 2025]}}


def test_ranking_conta_o_sinal_uma_vez_por_empresa_e_nao_por_grafia(tmp_path, monkeypatch):
    """25/12/2026: 11 grafias de uma empresa com 1 sinal apareciam no topo como «11 vermelhos», à frente de quem tinha 2."""
    import sqlite3

    from tools import doerj_tac_favorecimento as F
    con = sqlite3.connect(tmp_path / "b.db")
    con.execute("CREATE TABLE doerj_tac_sinal (fornecedor TEXT, cnpj TEXT, n_tac INT, soma_tac REAL, sinal TEXT, grau TEXT, detalhe TEXT, evidencia TEXT, gerado_em TEXT)")
    lin = [(f"ALFA {i}", "1", 75, 10.0, "contrato_vencido_tac", "🔴", "", "", "") for i in range(11)]
    lin += [(f, "2", 5, 90.0, s, g, "", "", "") for f in ("BETA", "BETA LTDA") for s, g in (("doacao_socio", "🔴"), ("sancao_siga", "🔴"), ("socio_comum", "🟡"))]
    con.executemany("INSERT INTO doerj_tac_sinal VALUES (?,?,?,?,?,?,?,?,?)", lin)
    con.commit()
    con.close()
    monkeypatch.setattr(F, "DB", tmp_path / "b.db")
    r = F.resumo(5)
    assert [(x["cnpj"], x["vermelhos"], x["n"], x["n_tac"]) for x in r] == [("2", 2, 3, 5), ("1", 1, 1, 75)]
