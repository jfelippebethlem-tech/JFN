# -*- coding: utf-8 -*-
"""Captura e dependência varrem a OB uma vez por cópia analítica, e o nome do credor não muda de uma rodada para outra."""
import json
import os
import sqlite3

import pytest

import compliance_agent.duckdb_util as DU
import compliance_agent.grafo_cartel as G

_COLS = "numero_ob, ug_emitente, data_emissao, status, status_envio, credor, nome_credor, processo, valor, exercicio"


def _grava(db, linhas):
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE IF NOT EXISTS ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, data_emissao TEXT, status TEXT, "
                "status_envio TEXT, credor TEXT, nome_credor TEXT, processo TEXT, valor REAL, exercicio INTEGER)")
    con.executemany(f"INSERT INTO ob_orcamentaria_siafe ({_COLS}) VALUES (?,?,?,'Contabilizado','Processado e Pago',?,?,'p',?,2026)", linhas)
    con.commit()
    con.close()


@pytest.fixture
def copia(tmp_path, monkeypatch):
    db = tmp_path / "copia.db"
    empresa = [(f"OB{i}", "100100", "01/02/2026", f"1111111100010{i}", f"EMPRESA {i} LTDA", 300_000.0 * (i + 1)) for i in range(6)]
    fundo = [("OB90", "200200", "10/01/2024", "04261487000117", "Fundo De Assietncia Social", 900_000.0),
             ("OB91", "200200", "21/10/2026", "04261487000117", "FUNDO MUNICIPAL DE ASSISTENCIA SOCIAL", 400_000.0)]
    _grava(db, empresa + fundo)
    monkeypatch.setattr(DU, "escolher_db", lambda *_a, **_k: (str(db), "snapshot"))
    monkeypatch.setattr(G, "_ob_paga_duck", lambda alias="": "status='Contabilizado'")
    return db


def test_segunda_leitura_vem_do_guardado_e_muda_quando_a_copia_muda(copia, monkeypatch):
    primeira = G.captura_orgaos(), G.dependencia_fornecedores()
    guarda = copia.parent / "cache" / "cartel_pago_por_par.json"
    assert guarda.exists() and (G.captura_orgaos(), G.dependencia_fornecedores()) == primeira
    d = json.loads(guarda.read_text())
    d["pares"] = []
    guarda.write_text(json.dumps(d))
    assert G.captura_orgaos() == []                 # leu o guardado, não a base
    _grava(copia, [("OB99", "100100", "02/02/2026", "22222222000199", "NOVA LTDA", 9_000_000.0)])
    os.utime(copia, ns=(1, 1))
    assert G.captura_orgaos()[0]["top_cnpj"] == "22222222000199"
    monkeypatch.setattr(G, "_ob_paga_duck", lambda alias="": "status='Contabilizado' AND valor < 1600000")
    assert G.captura_orgaos()[0]["top_cnpj"] == "11111111000104"        # régua nova descarta o guardado


def test_banco_vivo_nao_e_guardado(copia, monkeypatch):
    monkeypatch.setattr(DU, "escolher_db", lambda *_a, **_k: (str(copia), "vivo: snapshot ausente"))
    assert G.captura_orgaos()
    assert not (copia.parent / "cache").exists()


def test_nome_e_o_da_ob_mais_recente(copia):
    """Com um nome qualquer o fundo municipal virava fornecedor «dependente» em parte das rodadas (medido em 25/12/2026)."""
    assert "04261487000117" not in {f["cnpj"] for f in G.dependencia_fornecedores()}
    cap = G.captura_orgaos(min_total=1)[0]
    assert (cap["ug"], cap["n_fornecedores"], cap["total"], cap["top_share"]) == ("100100", 6, 6_300_000.0, 28.6)
