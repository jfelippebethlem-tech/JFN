# -*- coding: utf-8 -*-
"""Capítulos do dossiê que reaproveitam laudos, itens do PNCP e Registro.br."""
from __future__ import annotations

import json
import sqlite3

import pytest

from compliance_agent.reporting import capitulos_laudo as CL


def _laudo(*achados, pontos=None):
    return {"eixos": {"contratacao": {"estado": "PROPOSTA", "achados": list(achados), "pontos": pontos or {}}}}


def _a(ponto, **k):
    return {"ponto": ponto, "grau": 1, "estado": "VERIFICADO", "doc_id": "sei:123", "pagina": 2, "citacao": "marca <X>",
            "descricao": "exige marca", "hipotese_inocente": "padronização", "forca_prova": "direta", **k}


def test_matriz_traz_fonte_escapa_html_e_mostra_o_nao_aferido():
    h = CL.secao_matriz({"080001/1/2026": _laudo(_a("C5"), pontos={"C2": "indeterminado", "C3": "conforme"})})["html"]
    assert "Documento SEI 123, p. 2" in h and "marca &lt;X&gt;" in h and "marca <X>" not in h
    assert "1 de 1 constatações" in h and "Não aferidos (1)" in h and "C2 ·" in h and "C3 ·" not in h


def test_jargao_da_leitura_nao_chega_ao_dossie():
    h = CL.secao_matriz({"p": _laudo(_a("C8", descricao="a NF está em outra fatia", citacao="fatia de pão"))})["html"]
    assert "outra parte dos autos" in h and "fatia de pão" in h and "FAMÍLIA" not in h


def test_citacao_nao_conferida_nao_sustenta_celula():
    h = CL.secao_matriz({"p": _laudo(_a("C5", estado="PENDENTE"))})["html"]
    assert "exige marca" not in h and "0 de 1 constatações" in h
    assert CL.secao_qualificacao({"p": _laudo(_a("C5", estado="PENDENTE"))}) is None


def test_qualificacao_agrupa_por_vicio_e_so_pede_diligencia():
    s = CL.secao_qualificacao({"p1": _laudo(_a("C5")), "p2": _laudo(_a("C5"), _a("J4"))})["html"]
    assert "(hipótese, 2 processo(s))" in s and s.count("Hipóteses de enquadramento</h3>") == 1   # J4 é rito: sem hipótese
    assert "rebaixado para 'diligencia'" in s


def test_mapa_de_vicios_existe_no_catalogo():
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
    from compliance_agent.knowledge.tipicidade import ENQUADRAMENTOS
    assert not set(CL.VICIO_DO_PONTO) & set(CL.VICIO_SE_GRAVE)
    assert set(CL.VICIO_SE_GRAVE) <= {p["id"] for e in EIXOS for p in e["pontos"]} and set(CL.VICIO_SE_GRAVE.values()) <= set(ENQUADRAMENTOS)
    assert set(CL.VICIO_DO_PONTO) <= {p["id"] for e in EIXOS for p in e["pontos"]}
    assert set(CL.VICIO_DO_PONTO.values()) <= set(ENQUADRAMENTOS)


@pytest.fixture()
def con(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE pncp_resultado (certame, orgao_nome, item, item_descricao, unidade_medida, valor_unitario, quantidade, "
              "valor_homologado, fornecedor_cnpj, ordem_classificacao)")
    c.executemany("INSERT INTO pncp_resultado VALUES ('c1','ORG',?,?,'un',?,1,?,'11111111000100',1)",
                  [(1, "caro", 130.0, 130.0)] + [(i, f"i{i}", 5.0, 5.0) for i in range(2, 6)])
    c.execute("INSERT INTO pncp_resultado VALUES ('c2','ORG',1,'x','un',9,1,9,'11111111000100',1)")
    from compliance_agent import comparador_precos as CP
    monkeypatch.setattr(CP, "_ro", lambda: sqlite3.connect(":memory:"))
    monkeypatch.setattr(CP, "comparacao_homogenea", lambda _c: {"grupos": [{"mediana": 100.0}]})
    monkeypatch.setattr(CP, "achados_do_grupo", lambda g: [({"certame": "c1", "item": 1, "pn": 130.0, "fornecedor_cnpj": "11111111000100"}, 9)])
    return c


def test_curva_mostra_o_excesso_real_e_ignora_planilha_pequena(con):
    h = CL.secao_curva_abc(con, "11.111.111/0001-00")["html"]
    assert "30% acima" in h and "R$ 30,00" in h and "R$ 150,00 homologados" in h and "<td>R$ 130,00</td><td>86,7%</td>" in h and "certame c2" not in h
    assert CL.secao_curva_abc(con, "22222222000100") is None


def test_receita_da_ug_soma_por_exercicio_e_diz_quando_nao_ha(tmp_path):
    from compliance_agent.reporting import inteligencia_orgao as IO
    db = tmp_path / "a.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE v_receita (ano INT, posicao, ug, previsao_inicial, previsao_atualizada, realizada)")
    c.executemany("INSERT INTO v_receita VALUES (?,?,'123400',100,110,?)", [(2024, "12/2024", 50), (2024, "12/2024", 30), (2025, "07/2025", 9)])
    c.commit()
    assert IO._receita_da_ug("123400", db) == [(2025, "07/2025", 100, 110, 9), (2024, "12/2024", 200, 220, 80)]
    linhas = []
    IO._receita_da_ug, orig = (lambda ug: [(2025, "07/2025", 100, 110, 9), (2024, "12/2024", 200, 220, 80)]), IO._receita_da_ug
    try:
        IO._secao_receita_md(linhas.append, {"ug": "123400"})
    finally:
        IO._receita_da_ug = orig
    t = "\n".join(linhas)
    assert "40,0%" in t and "| parcial |" in t


def test_quesitos_uma_linha_por_elemento_sem_palavra_de_juizo():
    from compliance_agent.reporting.quesitos_diligencia import PALAVRAS_VEDADAS
    html = CL.secao_quesitos({"p1": _laudo(_a("C6")), "p2": _laudo(_a("J3"))})["html"]
    perguntas = [x.split("<br>")[0].split("</td>")[0].lower() for x in html.split("<td>") if "?" in x]
    assert perguntas and len(perguntas) == len(set(perguntas)) and "p1, p2" in html
    assert not [w for q in perguntas for w in PALAVRAS_VEDADAS if w in q]


def test_tese_a_conferir_nao_chega_ao_leitor():
    html = CL.secao_qualificacao({"p1": _laudo(_a("P3"))})["html"]
    assert "art. 124" in html and "(a conferir" not in html and "acórdão a conferir" not in html and "verificar antes" not in html


@pytest.fixture
def con_tempo():
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE contratos_siga(cnpj, data_assinatura, data_contratacao, contratacao, unidade, valor_contrato, processo);
      CREATE TABLE sancoes_federais(cadastro, cpf_cnpj, categoria, data_inicio, data_fim, orgao, fundamentacao, uf);
      CREATE TABLE ob_orcamentaria_siafe(credor, valor, data_emissao, status);
      INSERT INTO contratos_siga VALUES('11222333000181','2020-01-10',NULL,'1','ORGAO A',10,'p'),('11222333000181','2024-03-01',NULL,'2','ORGAO B',20,'q');
      INSERT INTO sancoes_federais VALUES('CEIS','11222333000181','Declaração de Inidoneidade com prazo determinado','2024-01-01','2025-01-01','ENTE X','','RJ'),
                                         ('CEIS','11222333000181','Suspensão','2019-01-01','2021-01-01','PREFEITURA DE OUTRO LUGAR','','SP'),
                                         ('CNEP','11222333000181','Multa','2019-01-01',NULL,'ENTE Y','','RJ');
    """)
    return c


def test_linha_do_tempo_julga_contrato_a_contrato(con_tempo, monkeypatch):
    monkeypatch.setattr("compliance_agent.cruzamentos_intel._ob_paga", lambda _c: "1=1")
    html = CL.secao_linha_do_tempo(con_tempo, "11222333000181", {"data_abertura": "2010-05-05", "situacao": "ATIVA", "socios": []})["html"]
    assert "Sanção impeditiva em vigor na contratação (crítico, 1)" in html      # só o 2º; multa e suspensão alheia não vedam
    assert "contratação 2, ORGAO B" in html and "contratação 1, ORGAO A" not in html and "2024-" not in html
    assert "Alcance sobre o Estado do RJ não demonstrado" in html and "ENTE Y" not in html


def test_baixa_sem_data_e_dita_e_pagamento_posterior_e_achado(con_tempo, monkeypatch):
    monkeypatch.setattr("compliance_agent.cruzamentos_intel._ob_paga", lambda _c: "1=1")
    con_tempo.execute("INSERT INTO ob_orcamentaria_siafe VALUES('11222333000181', 50, '02/06/2024', '')")
    cad = {"data_abertura": "2010-05-05", "situacao": "BAIXADA", "socios": []}
    assert "data da baixa INDISPONÍVEL" in CL.secao_linha_do_tempo(con_tempo, "11222333000181", cad)["html"]
    assert "Pagamento após a baixa do CNPJ (crítico, 1)" in CL.secao_linha_do_tempo(
        con_tempo, "11222333000181", {**cad, "raw": {"data_situacao_cadastral": "2024-04-01"}})["html"]


def test_mesma_sancao_com_orgao_escrito_de_dois_jeitos_sai_uma_vez(con_tempo, monkeypatch):
    """B7, 22/12/2026: o CEIS traz a sanção do TCE-RJ duas vezes; a de outro órgão, no mesmo dia, continua."""
    monkeypatch.setattr("compliance_agent.cruzamentos_intel._ob_paga", lambda _c: "1=1")
    con_tempo.executemany("INSERT INTO sancoes_federais VALUES('CEIS','11222333000181','Impedimento','2023-05-06','2026-05-05',?,'','RJ')",
                          [("TRIBUNAL DE CONTAS DO ESTADO DO R. DE JANEIRO",), ("Tribunal de Contas do Estado do Rio de Janeiro - TCE-RJ",),
                           ("Polícia Civil do Estado",)])
    html = CL.secao_linha_do_tempo(con_tempo, "11222333000181", {"data_abertura": "2010-05-05", "situacao": "ATIVA", "socios": []})["html"]
    assert html.count("início de sanção: Impedimento") == 2
    assert "TCE-RJ" in html and "Polícia Civil do Estado" in html


def test_capitulos_do_dossie_saem_em_sequencia():
    from compliance_agent.dossie import _numerar
    r = _numerar([{"titulo": "6. Red flags"}, {"titulo": "8. Matriz", "chart": "x"}, {"titulo": "Linha do tempo"}])
    assert [x["titulo"] for x in r] == ["1. Red flags", "2. Matriz", "3. Linha do tempo"] and r[1]["chart"] == "x"


def test_fornecedor_sem_laudo_e_dito_no_dossie(monkeypatch):
    from compliance_agent import dossie as D
    monkeypatch.setattr(CL, "laudos_dos_processos", lambda _p: {})
    monkeypatch.setattr(CL, "secao_pericias_por_agente", lambda *_a: None)
    [s] = D._secoes_dos_laudos(["a", "b", "b"])
    assert "Nenhum dos 2 processos" in s["html"] and "não é ausência de achado" in s["html"]


def test_matriz_diz_que_o_laudo_foi_rebaixado_na_conferencia():
    laudo = {**_laudo(_a("C5")), "conferencia": ("rebaixa", "a nota é de outro contrato")}
    h = CL.secao_matriz({"p": laudo})["html"]
    assert "Rebaixado na conferência" in h and "a nota é de outro contrato" in h
    assert "Rebaixado" not in CL.secao_matriz({"p": {**laudo, "conferencia": ("confirma", "ok")}})["html"]


def test_pericia_por_agente_so_mostra_achado_com_citacao_localizada(tmp_path):
    trecho = "material de baixa qualidade e quantidade insuficiente para o período"
    (tmp_path / "030022_000757_2024.json").write_text(json.dumps({
        "tag": "030022_000757_2024", "processo": "SEI-030022/000757/2024", "lido": {"docs_lidos": 9, "docs_total": 9},
        "achados_principais": [{"titulo": "Sem glosa", "prova": f'doc 1: "{trecho}"', "valor_envolvido": 197177.55, "porque": "p", "norma": "n"},
                               {"titulo": "Não localizado", "prova": 'doc 2: "frase que não está em nenhum documento do processo"'}]}), encoding="utf-8")
    args = {"pasta": tmp_path, "corpus": lambda _t: f"Relatório. {trecho}. Fim."}
    h = CL.secao_pericias_por_agente(["SEI-030022/000757/2024", "SEI-1/2/2024"], **args)["html"]
    assert "Sem glosa" in h and "R$ 197.177,55" in h and "1 de 2 constatações" in h and "Não localizado" not in h
    assert CL.secao_pericias_por_agente(["SEI-030022/000757/2024"], ["030022/000757/2024"], **args) is None      # o laudo do motor prevalece


def test_achado_derrubado_sai_das_constatacoes_e_fica_com_o_motivo():
    laudo = CL._sem_derrubados("p", _laudo(_a("C5"), _a("C5", descricao="preço em dobro")), {("p", "contratacao/1", "sei:123"): "a citação é de outra nota"})
    h = CL.secao_matriz({"p": laudo})["html"]
    assert "1 de 1 constatações" in h and "Derrubados na conferência" in h and "preço em dobro" in h and "a citação é de outra nota" in h
    assert [a["descricao"] for a in CL._achados(laudo)] == ["exige marca"]
