# -*- coding: utf-8 -*-
"""Capítulos novos do dossiê completo — cláusulas íntegra, veredito de fachada, suspeitas, SEI.
Rodar só este arquivo:  .venv/bin/python -m pytest tests/test_capitulos_dossie.py -q
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from compliance_agent.editais.db import init_schema
from compliance_agent.reporting import capitulos_dossie as cap
from compliance_agent.reporting.neutralidade import termos_proibidos

CNPJ = "58229293000163"


@pytest.fixture()
def con():
    c = sqlite3.connect(":memory:")
    init_schema(c)
    c.execute("CREATE TABLE pcrj_contratos (numero_controle_pncp TEXT, numero_compra TEXT, "
              "fornecedor_documento TEXT)")
    c.execute("CREATE TABLE pncp_resultado (certame TEXT, fornecedor_cnpj TEXT, ordem_classificacao INTEGER)")
    cert = "42498600000171-1-000001/2026"
    c.execute("INSERT INTO edital_documento (numero_controle_pncp, ano, orgao_cnpj) VALUES (?, 2026, 'x')", (cert,))
    c.execute("INSERT INTO pcrj_contratos (numero_controle_pncp, numero_compra, fornecedor_documento) "
              "VALUES ('c-2', ?, ?)", (cert, CNPJ))
    c.execute("INSERT INTO edital_clausula (numero_controle_pncp, eixo, subtipo, texto, trecho_fonte) "
              "VALUES (?, 'habilitacao', 'atestado_quantitativo', "
              "'Exige-se atestado de no mínimo 80% do quantitativo licitado.', 'item 10.2')", (cert,))
    cid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    c.execute("INSERT INTO clausula_veredito (clausula_id, numero_controle_pncp, score_final, veredito, "
              "sumula, raridade) VALUES (?, ?, 8, 'direcionamento', 'Súmula TCU 263', 0.9)", (cid, cert))
    # cláusula suspeita (score 4)
    c.execute("INSERT INTO edital_clausula (numero_controle_pncp, eixo, subtipo, texto) "
              "VALUES (?, 'habilitacao', 'visita_tecnica', 'Visita técnica obrigatória.')", (cert,))
    cid2 = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    c.execute("INSERT INTO clausula_veredito (clausula_id, numero_controle_pncp, score_final, veredito) "
              "VALUES (?, ?, 4, 'atipica')", (cid2, cert))
    c.commit()
    yield c
    c.close()


def test_clausulas_restritivas_transcreve_integra_e_sumula(con):
    sec = cap.secao_clausulas_restritivas(con, CNPJ)
    assert sec is not None
    assert "atestado de no mínimo 80%" in sec["html"]  # íntegra transcrita
    assert "parcelas de maior relevância" in sec["html"]  # súmula 263 verbatim
    assert "item 10.2" in sec["html"]  # trecho-fonte
    assert termos_proibidos(sec["html"]) == []  # neutro


def test_clausulas_none_sem_certame(con):
    assert cap.secao_clausulas_restritivas(con, "00000000000000") is None


def test_veredito_fachada_explicito():
    d = {"fantasma": {"score": 78, "classificacao": "FORTE",
                      "sinais": ["CNPJ aberto 2 meses antes do 1º contrato", "capital R$ 1.000 frente a R$ 5 mi"]}}
    sec = cap.secao_veredito_fachada(d)
    assert "78/100" in sec["html"] and "FORTE" in sec["html"]
    assert "capital R$ 1.000" in sec["html"]


def test_veredito_fachada_indisponivel_honesto():
    sec = cap.secao_veredito_fachada({})
    assert "INDISPONÍVEL" in sec["html"]


def test_suspeitas_registra_grau_medio(con):
    sec = cap.secao_suspeitas(con, CNPJ, {"red_flags": [{"grav": 2, "obs": "pesquisa de preços frágil"}]})
    assert sec is not None
    assert "visita_tecnica" in sec["html"]  # cláusula score 4 = suspeita
    assert "pesquisa de preços frágil" in sec["html"]


def test_sei_arvore_le_arquivo(tmp_path, monkeypatch):
    proc = "270006_012938_2025"
    pdir = tmp_path / proc
    (pdir / "texto").mkdir(parents=True)
    (pdir / "texto" / "005_parecer.txt").write_text("Parecer da PGE: recomenda-se a exclusão da exigência.")
    manifest = {"processo": proc, "docs": [
        {"i": 0, "titulo": "Despacho inicial", "fase": "tramitacao", "tipo": "despacho", "texto": None},
        {"i": 5, "titulo": "Parecer PGE", "fase": "controle", "tipo": "parecer", "texto": "texto/005_parecer.txt"}]}
    (pdir / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(cap, "_ARQUIVO_SEI", tmp_path)
    sec = cap.secao_sei_arvore([proc])
    assert sec is not None
    assert "Parecer PGE" in sec["html"]  # árvore
    assert "recomenda-se a exclusão" in sec["html"]  # recorte da íntegra
    assert termos_proibidos(sec["html"]) == []


def test_sei_arvore_none_sem_arquivo(tmp_path, monkeypatch):
    monkeypatch.setattr(cap, "_ARQUIVO_SEI", tmp_path)
    assert cap.secao_sei_arvore(["inexistente"]) is None


def test_nomeacoes_orgao_com_datas(tmp_path):
    db = tmp_path / "pcrj.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE pcrj_comissionado_candidato (nome_norm TEXT, nome_pcrj TEXT, "
              "cargo_pcrj TEXT, orgao_pcrj TEXT, admissao TEXT, exoneracao TEXT, matricula TEXT, "
              "cand_cargo TEXT)")
    c.execute("INSERT INTO pcrj_comissionado_candidato VALUES "
              "('joao','JOAO SILVA','ESPECIAL','SMAS','15/12/2021','05/12/2022','123','Vereador')")
    c.commit(); c.close()
    sec = cap.secao_nomeacoes_orgao("Secretaria SMAS", pcrj_db_path=str(db))
    assert sec is not None
    assert "15/12/2021" in sec["html"] and "05/12/2022" in sec["html"]  # datas de admissão/exoneração
    assert "Vereador" in sec["html"]
    assert termos_proibidos(sec["html"]) == []


def test_nomeacoes_orgao_none_sem_match(tmp_path):
    db = tmp_path / "pcrj.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE pcrj_comissionado_candidato (nome_norm TEXT, nome_pcrj TEXT, "
              "cargo_pcrj TEXT, orgao_pcrj TEXT, admissao TEXT, exoneracao TEXT, matricula TEXT, "
              "cand_cargo TEXT)")
    c.commit(); c.close()
    assert cap.secao_nomeacoes_orgao("Órgão Inexistente XPTO", pcrj_db_path=str(db)) is None


def test_secao_tac_separa_reconhecido_de_pago(monkeypatch):
    from compliance_agent import reincidencia
    t = lambda proc, v, data, n="1": {"data": data, "numero": n, "orgao": "FUNDAÇÃO SAÚDE", "valor": v, "processo": proc}
    tacs = [t("SEI-080002/000001/2025", 1000.0, "2025-02-01"), t("SEI-080002/000001/2025", 900.0, "2025-01-10", "2"),   # republicação
            t("SEI-080002/000002/2025", 500.0, "2025-03-01"), t("SEI-080002/000003/2025", 700.0, "2025-04-01"),
            t("SEI-080002/000004/2026", 300.0, "2026-04-01")]
    from compliance_agent.dominio.processo_id import chave_processo as k
    monkeypatch.setattr(reincidencia, "credores", lambda c, ps: {
        k("SEI-080002/000001/2025"): {"cnpj": CNPJ, "nome": "X", "pago": 950.0},
        k("SEI-080002/000002/2025"): {"cnpj": CNPJ, "nome": "X", "pago": 5000.0},          # mistura outra despesa
        k("SEI-080002/000003/2025"): {"cnpj": "11111111000111", "nome": "Y", "pago": 700.0}})
    h = cap.secao_tac(None, CNPJ, tacs)["html"]
    assert "<b>4</b> termo(s)" in h and "<b>R$ 2.500,00</b>" in h                    # 1000 + 500 + 700 + 300
    assert "Em <b>1</b> deles" in h and "<b>R$ 950,00</b>" in h
    assert "10/01/2025" in h and "INDISPONÍVEL" in h and "outro credor" in h
    assert termos_proibidos(h) == []
    assert cap.secao_tac(None, CNPJ, []) is None
