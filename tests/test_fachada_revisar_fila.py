# -*- coding: utf-8 -*-
"""Validar fachadas: a sede já julgada não gasta vaga da lista, e o total é o da fila (25/12/2026)."""
import json
import sqlite3

from rotas import intel_pessoas as R


def test_julgada_sai_antes_do_corte(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE verificacao_sede (cnpj, razao, endereco, municipio, uf, total_recebido, nivel, evidencia, geo_lat, geo_lon, "
                "places_status, visual_classe)")
    con.execute("CREATE TABLE fachada_veredito (cnpj, status)")
    con.executemany("INSERT INTO verificacao_sede (cnpj, total_recebido, nivel) VALUES (?,?,'SEM_GOOGLE')", [(str(i), 100 - i) for i in range(5)])
    con.executemany("INSERT INTO fachada_veredito VALUES (?,?)", [("0", "real"), ("1", "fachada"), ("2", "mais_info"), (None, "real")])
    monkeypatch.setattr(R, "_ro", lambda **_: con)
    d = json.loads(R.api_fachada_revisar(limite=2).body)
    assert d["total"] == 3 and [f["cnpj"] for f in d["fachadas"]] == ["2", "3"]
