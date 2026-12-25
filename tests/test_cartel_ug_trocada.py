# -*- coding: utf-8 -*-
"""Órgão que trocou de código conta uma vez no grafo de cartel (dono, 24/12/2026: «orgaos mudam de nome e de ug»)."""
from __future__ import annotations

import duckdb
import pytest

from compliance_agent import grafo_cartel as G
from compliance_agent import ugs


@pytest.fixture
def base(monkeypatch):
    monkeypatch.setattr(ugs, "_sucessao", lambda: {"070100": {"sucessora": "530100", "desde": "2023-01-01"}})
    con = duckdb.connect()
    con.execute("ATTACH ':memory:' AS db")
    con.execute("CREATE TABLE db.ob_orcamentaria_siafe (credor VARCHAR, nome_credor VARCHAR, ug_emitente VARCHAR, valor DOUBLE, data_emissao VARCHAR)")
    a, b = "1" * 14, "2" * 14
    con.executemany("INSERT INTO db.ob_orcamentaria_siafe VALUES (?,?,?,?,?)", [
        (a, "A", "070100", 6e6, "10/05/2022"), (a, "A", "530100", 4e6, "10/05/2023"),
        (b, "B", "070100", 5e6, "10/05/2022"), (b, "B", "530100", 1e6, "10/05/2023"), (b, "B", "180100", 4e6, "10/05/2022")])
    monkeypatch.setattr(G, "_ob_paga_duck", lambda alias="": "1=1")

    class _Con:
        execute = staticmethod(con.execute)

        def close(self):
            pass
    monkeypatch.setattr(G, "conectar", lambda *_: _Con())
    return a, b


def test_dependencia_soma_o_codigo_antigo_no_novo(base):
    a, b = base
    d = {x["cnpj"]: x for x in G.dependencia_fornecedores()}
    assert (d[a]["dependencia_top"], d[a]["n_orgaos"], d[a]["top_ug"]) == (100.0, 1, "530100")
    assert (d[b]["dependencia_top"], d[b]["n_orgaos"]) == (60.0, 2)


def test_orgao_em_comum_nao_conta_duas_vezes(base):
    v = G.vizinhanca_cartel(base[0])
    assert v["n_orgaos"] == 1 and v["vizinhos"][0]["orgaos_comuns"] == 1


def test_quem_recebia_dos_dois_antes_da_fusao_tinha_dois_orgaos(base):
    G.conectar().execute("INSERT INTO db.ob_orcamentaria_siafe VALUES (?,?,?,?,?)", ("3" * 14, "C", "070100", 9e6, "10/05/2022"))
    G.conectar().execute("INSERT INTO db.ob_orcamentaria_siafe VALUES (?,?,?,?,?)", ("3" * 14, "C", "530100", 1e6, "11/05/2022"))
    d = {x["cnpj"]: x for x in G.dependencia_fornecedores()}
    assert (d["3" * 14]["dependencia_top"], d["3" * 14]["n_orgaos"]) == (90.0, 2)
    assert {v["cnpj"]: v["orgaos_comuns"] for v in G.vizinhanca_cartel(base[0])["vizinhos"]}["3" * 14] == 2
