# -*- coding: utf-8 -*-
"""Lex: TAC como rotina vira achado estrutural graduado por quantidade/valor (Decreto 47.283/2020, art. 4º, III)."""
from __future__ import annotations

from compliance_agent.lex_conflito import achado_tac_recorrente


def _tac(d, v, org="Fundação Saúde do Estado do Rio de Janeiro"):
    return {"data": d, "numero": "1/2026", "orgao": org, "valor": v, "processo": "SEI-080002/000001/2026"}


def test_ate_dois_tacs_nao_e_achado():
    assert achado_tac_recorrente([]) is None
    assert achado_tac_recorrente([_tac("2026-01-02", 1.0), _tac("2026-02-02", 1.0)]) is None


def test_tres_tacs_grave_3_e_seis_ou_dez_milhoes_grave_4():
    a = achado_tac_recorrente([_tac("2026-01-02", 100.0), _tac("2026-02-02", 100.0), _tac("2026-03-02", 100.0)])
    assert a["rf"] == "DD/TAC-RECORRENTE" and a["grav"] == 3
    assert "3 Termos de Ajuste de Contas" in a["obs"] and "2026-01-02 → 2026-03-02" in a["obs"]
    assert achado_tac_recorrente([_tac("2026-0%d-02" % i, 1.0) for i in range(1, 7)])["grav"] == 4
    assert achado_tac_recorrente([_tac("2026-01-02", 4e6), _tac("2026-02-02", 4e6), _tac("2026-03-02", 4e6)])["grav"] == 4


def test_tac_de_outra_empresa_nao_entra_no_parecer(tmp_path, monkeypatch):
    """25/12/2026: casava pelas duas primeiras palavras; 136 de 527 empresas recebiam TAC alheio."""
    import sqlite3
    from compliance_agent import lex_conflito as LC
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE doerj_tac (data_doe, numero_tac, orgao, valor, processo, fornecedor, cnpj)")
    con.execute("CREATE TABLE doerj_tac_sinal (fornecedor, cnpj, sinal, grau, detalhe)")
    con.executemany("INSERT INTO doerj_tac VALUES (?,?,'SES',1.0,'',?,NULL)", [
        ("2026-01-01", "1", "MED RIO SERVIÇOS MÉDICOS LTDA"), ("2026-01-02", "2", "Med Rio Servicos Medicos Ltda, inscrita no"),
        ("2026-01-03", "3", "MED RIO EMERGENCIAS LTDA"), ("2026-01-04", "4", "MEDRIO NOVA RAZAO LTDA")])
    con.executemany("INSERT INTO doerj_tac_sinal VALUES (?,?,'capital_infimo','🟡','x')", [
        ("MED RIO SERVIÇOS MÉDICOS LTDA", "11111111000111"), ("MEDRIO NOVA RAZAO LTDA", "11111111000111"), ("MED RIO EMERGENCIAS LTDA", "22222222000122")])
    con.commit()
    monkeypatch.setattr(LC, "_resolver_db", lambda: db)
    assert [t["numero"] for t in LC.tacs_do_fornecedor("11.111.111/0001-11", "MED RIO SERVICOS MEDICOS")] == ["1", "2", "4"]
    assert [t["numero"] for t in LC.tacs_do_fornecedor(None, "MED RIO EMERGÊNCIAS LTDA")] == ["3"]
    assert LC.tacs_do_fornecedor(None, "MED RIO LTDA") == []
    assert len(LC.sinais_tac_do_fornecedor("MED RIO SERVICOS MEDICOS")) == 1      # repetido por grafia, contado uma vez


def test_cruzamentos_entram_na_obs_quando_existem():
    tacs = [_tac("2026-0%d-02" % i, 1.0) for i in range(1, 4)]
    sin = [{"sinal": "contrato_vencido_tac", "grau": "🔴", "detalhe": "contrato até 2026-01-13 → TAC desde 2026-01-14"}]
    a = achado_tac_recorrente(tacs, sin)
    assert "Cruzamentos: 🔴 contrato_vencido_tac — contrato até 2026-01-13" in a["obs"]
    assert "Cruzamentos" not in achado_tac_recorrente(tacs)["obs"]
