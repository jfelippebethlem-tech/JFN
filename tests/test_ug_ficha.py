"""Ficha de UG (/api/ug/ficha): pago a TERCEIROS com a régua do catálogo, o resto À PARTE, CPF de credor
mascarado, UG sem OB = INDISPONÍVEL (≠ 0), código inválido recusado."""
import json
import sqlite3

import rotas.ug as U


def _base(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, credor, nome_credor, status, "
                "valor, exercicio, data_emissao_iso)")
    con.execute("CREATE TABLE pericia_fornecedor (cnpj, ug, favorecido, grau, score, total_pago, n_obs, "
                "n_confirmados, n_indicios, resumo, atualizado_em)")
    linhas = [
        ("1", "133100", "12345678000199", "EMPRESA A", "Contabilizado", 100.0, 2025, "2025-01-02"),
        ("2", "133100", "12345678901", "FULANO", "Contabilizado", 50.0, 2025, "2025-02-03"),
        ("3", "133100", "999999", "OUTRA UG", "Contabilizado", 30.0, 2025, "2025-03-04"),
        ("4", "133100", "12345678000199", "EMPRESA A", "Cancelado", 999.0, 2025, "2025-04-05"),
    ]
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?)", linhas)
    con.execute("INSERT INTO pericia_fornecedor VALUES ('12345678000199','133100','EMPRESA A','🟡',7,100,1,0,1,'r','x')")
    con.commit(); con.close()
    monkeypatch.setattr(U, "_ro", lambda linhas=False: _con(db))
    monkeypatch.setattr(U, "_cache_calc", lambda chave, ttl, f: f())


def _con(db):
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    return c


def test_terceiros_e_codigo_interno_separados_e_cpf_mascarado(tmp_path, monkeypatch):
    _base(tmp_path, monkeypatch)
    d = json.loads(U.api_ug_ficha(ug="133100").body)
    p = d["pagamento"]
    assert p["estado"] == "VERIFICADO"
    assert (p["total"], p["n_ob"]) == (150.0, 2)            # empresa + pessoa física; a cancelada não entra
    assert (p["total_outros"], p["n_ob_outros"]) == (30.0, 1)
    cred = {c["nome"]: c for c in d["credores"]}
    assert cred["FULANO"]["credor"] == "***.456.789-**"
    assert cred["EMPRESA A"]["credor"] == "12.345.678/0001-99"
    assert cred["OUTRA UG"]["terceiro"] is False
    assert d["pericias"]["n"] == 1 and d["pericias"]["itens"][0]["cnpj"] == "12.345.678/0001-99"


def test_ug_sem_ob_e_indisponivel(tmp_path, monkeypatch):
    _base(tmp_path, monkeypatch)
    d = json.loads(U.api_ug_ficha(ug="000001").body)
    assert d["pagamento"]["estado"] == "INDISPONIVEL"


def test_codigo_invalido_recusado():
    assert U.api_ug_ficha(ug="12").status_code == 400
