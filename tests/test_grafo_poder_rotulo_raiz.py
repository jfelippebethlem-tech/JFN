# -*- coding: utf-8 -*-
"""O nó central do grafo de vínculos tem de vir com NOME, não só o código.

Dono, 10/12/2026: «a aba fornecedores tem label, identificadores etc. que eram para ser nomes de empresas…»
e «a gente aperta em vínculos e nada útil aparece». Medido: `/api/grafo?alvo=SMART PHARMA` devolvia o nó raiz
`cnpj:59637555000191` com label vazio — os vizinhos tinham nome (vêm do atributo da aresta), a raiz não.

Rodar só este arquivo:  .venv/bin/python -m pytest tests/test_grafo_poder_rotulo_raiz.py -q
"""
from __future__ import annotations

import sqlite3

from compliance_agent import grafo_poder


def _con():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ordens_bancarias (favorecido_cpf TEXT, favorecido_nome TEXT, ug_codigo TEXT, ug_nome TEXT)")
    c.execute("CREATE TABLE socios_fornecedor (cnpj TEXT, razao_social TEXT, socio_nome_norm TEXT)")
    c.execute("INSERT INTO ordens_bancarias VALUES ('59.637.555/0001-91','SMART PHARMA DISTRIBUIDORA','296100','Fundo Estadual de Saude - FES')")
    return c


def test_raiz_cnpj_ganha_o_nome_do_favorecido():
    assert grafo_poder._rotulo_raiz(_con(), "cnpj:59637555000191") == "SMART PHARMA DISTRIBUIDORA"


def test_raiz_ug_ganha_o_nome_da_ug():
    nome = grafo_poder._rotulo_raiz(_con(), "ug:296100")       # nome canônico da casa ou, sem ele, o da OB
    assert nome and "fundo" in nome.lower()


def test_raiz_por_nome_usa_o_proprio_nome_e_sem_achado_devolve_none():
    assert grafo_poder._rotulo_raiz(_con(), "socio:FULANO DE TAL") == "FULANO DE TAL"
    assert grafo_poder._rotulo_raiz(_con(), "cnpj:00000000000000") is None


def _rede(con):
    con.execute("CREATE TABLE ob_orcamentaria_siafe (credor TEXT, valor REAL)")
    con.execute("CREATE TABLE pncp_resultado (certame TEXT, fornecedor_cnpj TEXT, fornecedor_nome TEXT)")
    con.execute("CREATE TABLE empresas_min (cnpj_basico TEXT, razao_social TEXT)")
    con.execute("CREATE TABLE doacoes_eleitorais (nome_candidato TEXT)")
    con.executemany("INSERT INTO empresas_min VALUES (?,?)", [("38404574", "AMQ BAIXADA LTDA"), ("11111111", "IGUAL LTDA"), ("22222222", "IGUAL LTDA")])
    con.executemany("INSERT INTO pncp_resultado VALUES (?,?,?)", [
        (c, e, n) for c in ("c1", "c2") for e, n in (("38404574000190", "AMQ"), ("48040995000100", "LUTHOR"))]
        + [("c1", "33333333000100", "UMA VEZ SO")] + [("mega", f"{i:08d}000100", "X") for i in range(50, 80)] + [("mega", "38404574000190", "AMQ")])
    return con


def test_empresa_da_rede_abre_pelo_identificador_e_pelo_nome_exato():
    """23/12/2026: a lista dizia «AMQ BAIXADA, 148 ligações» e o toque respondia «nenhum vínculo»."""
    c = _rede(_con())
    assert grafo_poder._resolver_alvo(c, "emp:38404574") == "cnpj:38404574000190"
    assert grafo_poder._resolver_alvo(c, "38404574000190") == "cnpj:38404574000190"
    assert grafo_poder._resolver_alvo(c, "AMQ Baixada Ltda") == "cnpj:38404574000190"
    assert grafo_poder._resolver_alvo(c, "emp:99999999") is None and grafo_poder._resolver_alvo(c, "IGUAL LTDA") is None
    assert grafo_poder._rotulo_raiz(c, "cnpj:38404574000190") == "AMQ BAIXADA LTDA"


def test_disputa_em_comum_exige_dois_certames_e_ignora_o_gigante():
    assert grafo_poder._disputas(_rede(_con()), "38404574000190") == [
        ("cnpj:48040995000100", "disputou_junto", {"label": "LUTHOR", "certames": 2})]
