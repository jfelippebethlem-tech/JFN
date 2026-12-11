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
