# -*- coding: utf-8 -*-
"""Minuta de requisição: pede, não acusa.

A lista de processos com acesso restrito não abre nenhum processo sozinha. Ofício abre. Estes testes travam as três
propriedades que fazem a peça ser assinável: agrupamento certo, fundamento citado, e nenhuma
palavra de juízo.
"""
from __future__ import annotations

import sqlite3

import pytest

from compliance_agent.reporting.requisicao import (
    PALAVRAS_VEDADAS, html, markdown, minutas, nome_orgao,
)


@pytest.fixture()
def con(tmp_path):
    c = sqlite3.connect(tmp_path / "t.db")
    c.executescript("""
        CREATE TABLE sei_sigilo (numero_sei TEXT, sei_norm TEXT, cadeado INTEGER,
            n_docs_restritos INTEGER, arvore_carregou INTEGER, n_docs INTEGER,
            tem_texto_local INTEGER, fonte TEXT, visto_em TEXT);
        CREATE TABLE sei_fila_captura (numero_sei TEXT, sei_norm TEXT, motivo TEXT,
            total_pago REAL, n_docs INTEGER, visto_em TEXT);
    """)
    c.executemany("INSERT INTO sei_sigilo VALUES (?,?,?,?,?,?,?,?,?)", [
        ("SEI-080002/018782/2024", "0800020187822024", 1, 3, 1, 12, 0, "f", "2026-07-28"),
        ("SEI-080002/011406/2024", "0800020114062024", 1, 0, 1, 8, 0, "f", "2026-07-28"),
        ("SEI-270006/036795/2025", "2700060367952025", 1, 1, 5, 5, 0, "f", "2026-07-28"),
        ("SEI-030001/000029/2026", "0300010000292026", 0, 0, 1, 82, 0, "f", "2026-07-28"),
    ])
    c.executemany("INSERT INTO sei_fila_captura VALUES (?,?,?,?,?,?)", [
        ("SEI-080002/000001/2024", "0800020000012024", "nunca_capturado", 250000.0, 0, "x"),
        ("SEI-080002/000002/2024", "0800020000022024", "nunca_capturado", 0.0, 0, "x"),
    ])
    c.commit()
    return c


def test_agrupa_por_orgao(con):
    m = {x["orgao"]: x for x in minutas(con)}
    assert set(m) == {"080002", "270006"}
    assert m["080002"]["n_restritos"] == 2


def test_processo_sem_cadeado_nao_entra(con):
    """O marcador de cadeado é o critério; processo aberto não é objeto de requisição."""
    todos = " ".join(markdown(x) for x in minutas(con))
    assert "SEI-030001/000029/2026" not in todos


def test_minuta_cita_o_fundamento_legal(con):
    txt = markdown(minutas(con)[0])
    for base in ("art. 5º, XXXIII", "12.527/2011", "14.133/2021", "art. 70 e 71"):
        assert base in txt, f"falta citar {base}"


def test_pede_o_fundamento_da_restricao_e_nao_so_o_processo(con):
    """Restringir acesso é ato administrativo, e ato administrativo se motiva."""
    txt = markdown(minutas(con)[0])
    assert "fundamento legal da restrição" in txt


def test_nao_contem_palavra_de_juizo(con):
    """Requisição de informação não acusa — presunção de legitimidade."""
    txt = markdown(minutas(con)[0]).lower()
    achadas = [p for p in PALAVRAS_VEDADAS if p in txt]
    assert not achadas, f"palavra de juízo na minuta: {achadas}"


def test_declara_a_presuncao_de_legitimidade(con):
    assert "presunção de legitimidade" in markdown(minutas(con)[0])


def test_fila_de_captura_nao_vira_processo_nao_localizado(con):
    """O que a casa ainda não foi buscar não é "não localizado na consulta pública" (até 26/12/2026 saía assim)."""
    txt = " ".join(markdown(x) for x in minutas(con))
    assert "não localizado" not in txt
    assert "080002/000001/2024" not in txt and "080002/000002/2024" not in txt


def test_passa_no_gate_de_neutralidade(con):
    from compliance_agent.reporting.neutralidade import termos_proibidos
    assert termos_proibidos(markdown(minutas(con)[0])) == []


def test_orgao_desconhecido_nao_ganha_nome_inventado():
    assert nome_orgao("999999") == "Unidade 999999"


def test_tabela_ausente_nao_quebra(tmp_path):
    c = sqlite3.connect(tmp_path / "vazio.db")
    assert minutas(c) == []


@pytest.mark.parametrize("codigo,trecho", [
    ("070002", "INEA"), ("080001", "Saúde"), ("080002", "Fundação Saúde"), ("210001", "Polícia Penal"),
    ("260006", "UERJ"), ("260007", "UERJ"), ("270006", "Defesa Civil"), ("490001", "Habitação"),
])
def test_oficio_vai_para_o_orgao_certo(codigo, trecho):
    """Até 26/12/2026 estes oito saíam endereçados a outro órgão (UERJ → Administração Penitenciária)."""
    assert trecho in nome_orgao(codigo)


def test_lista_cortada_diz_o_total(con):
    m = next(x for x in minutas(con, limite_por_orgao=1) if x["orgao"] == "080002")
    assert (m["n_restritos"], len(m["restritos"])) == (2, 1)
    txt = markdown(m)
    assert "acesso restrito (1 de 2)" in txt


def test_lista_inteira_nao_fala_em_corte(con):
    m = next(x for x in minutas(con) if x["orgao"] == "080002")
    assert "acesso restrito (2)" in markdown(m)


@pytest.fixture()
def con_pago(con):
    con.executescript("""
        CREATE TABLE ob_orcamentaria_siafe (processo TEXT, valor REAL, status TEXT);
        CREATE TABLE contratos_siga (processo TEXT, unidade TEXT, valor_contrato TEXT);
    """)
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?)", [
        ("SEI-080002/018782/2024", 1500.5, "Contabilizado"),
        ("SEI-080002/011406/2024", 9000.0, "Anulado"),        # não é pagamento
    ])
    con.executemany("INSERT INTO contratos_siga (processo, unidade) VALUES (?,?)",
                    [(f"SEI-260005/{i:06d}/2024", "FAETEC") for i in range(10)]
                    + [(f"SEI-150016/{i:06d}/2024", "DETRAN" if i < 7 else "PRODERJ") for i in range(10)]
                    + [(f"SEI-270007/{i:06d}/2024", "FUNESBOM - FUNDO ESPECIAL" if i < 6 else "SEDEC - Sec Est Def Civil")
                       for i in range(10)]
                    + [(f"SEI-999001/{i:06d}/2024", "FUNX - FUNDO SEM GESTOR") for i in range(10)])
    con.executemany("INSERT INTO sei_sigilo (numero_sei, cadeado) VALUES (?,1)", [
        ("SEI-260005/000001/2024",), ("SEI-150016/000001/2024",), ("SEI-270007/000001/2024",), ("SEI-999001/000001/2024",)])
    con.commit()
    return con


def test_corte_guarda_o_que_mais_recebeu(con_pago):
    m = next(x for x in minutas(con_pago, limite_por_orgao=1) if x["orgao"] == "080002")
    assert m["restritos"][0]["numero"] == "SEI-080002/018782/2024"      # pela ordem do número sairia o 011406
    assert m["pago"] == 1500.5                                          # OB anulada não soma
    assert "| 1 | SEI-080002/018782/2024 | — | 1.500,50 |" in markdown(m)


def test_sem_pagamento_localizado_sai_traco_e_nao_zero(con_pago):
    m = next(x for x in minutas(con_pago) if x["orgao"] == "080002")
    assert "| 2 | SEI-080002/011406/2024 | — | — |" in markdown(m)


def test_nome_do_siga_so_quando_um_orgao_domina_e_fundo_vai_ao_gestor(con_pago):
    m = {x["orgao"]: x["nome"] for x in minutas(con_pago)}
    assert m["260005"] == "FAETEC"
    assert m["150016"] == "Unidade 150016" and m["999001"] == "Unidade 999001"
    assert "Bombeiros" in m["270007"]


def test_contrato_sem_ob_propria_sobe_na_lista(con_pago):
    """SEI-330003/000613/2026: R$ 48,6 mi contratados, OB só nos processos de medição, registrado 3 vezes no SIGA."""
    con_pago.executemany("INSERT INTO contratos_siga VALUES ('080002/011406/2024','FSERJ',?)", [("48000.0",), ("48000.0",)])
    m = next(x for x in minutas(con_pago, limite_por_orgao=1) if x["orgao"] == "080002")
    assert "| 1 | SEI-080002/011406/2024 | 48.000,00 | — |" in markdown(m)


def test_pdf_leva_o_texto_da_minuta(con):
    """Até 26/12/2026 o --pdf saía só com a capa: `render_html` ignora markdown."""
    h = html(markdown(next(x for x in minutas(con) if x["orgao"] == "080002")))
    assert "SEI-080002/011406/2024" in h and "<table>" in h and "fundamento legal da restrição" in h
