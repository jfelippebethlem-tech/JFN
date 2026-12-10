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


def _base_ob(tmp_path, monkeypatch):
    db = tmp_path / "o.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, credor, status, valor)")
    con.execute("CREATE TABLE ordens_bancarias (numero_ob, ug_codigo, favorecido_cpf, valor, raw_json)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?)", [
        ("2026OB00001", "133100", "12345678901", "Contabilizado", 10.0),
        ("2026OB00001", "200200", "12345678000199", "Cancelado", 20.0)])
    con.execute("INSERT INTO ordens_bancarias VALUES ('2026OB00001','133100','12345678901',10.0,'{\"cpf\":\"12345678901\"}')")
    con.commit(); con.close()
    monkeypatch.setattr(U, "_ro", lambda linhas=False: _con(db))


def test_ficha_de_ob_traz_linhas_inteiras_com_veredito_e_cpf_mascarado(tmp_path, monkeypatch):
    _base_ob(tmp_path, monkeypatch)
    d = json.loads(U.api_ob_ficha(numero="2026ob00001").body)
    assert d["estado"] == "VERIFICADO" and len(d["siafe"]) == 2          # sem UG: todas as UGs
    por_ug = {r["ug_emitente"]: r for r in d["siafe"]}
    assert por_ug["133100"]["_e_pagamento"] is True and por_ug["200200"]["_e_pagamento"] is False
    assert por_ug["133100"]["credor"] == "***.456.789-**"
    assert d["tfe"][0]["favorecido_cpf"] == "***.456.789-**" and "raw_json" not in d["tfe"][0]
    d = json.loads(U.api_ob_ficha(numero="2026OB00001", ug="200200").body)
    assert [r["ug_emitente"] for r in d["siafe"]] == ["200200"] and d["tfe"] == []


def test_ob_sem_linha_no_siafe_e_indisponivel_e_numero_invalido_recusado(tmp_path, monkeypatch):
    _base_ob(tmp_path, monkeypatch)
    assert json.loads(U.api_ob_ficha(numero="2026OB99999").body)["estado"] == "INDISPONIVEL"
    assert U.api_ob_ficha(numero="abc").status_code == 400


def test_ficha_por_raiz_lista_cnpjs_pagos_e_cadastro(tmp_path, monkeypatch):
    db = tmp_path / "r.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE empresas_cadastro (cnpj_basico, razao_social, natureza_cod, capital_social, porte_txt, fonte_mes)")
    con.execute("INSERT INTO empresas_cadastro VALUES ('12345678','EMPRESA A','2062',1000,'ME','2026-11')")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (credor, nome_credor, status, valor, data_emissao_iso, ug_emitente)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?)", [
        ("12345678000199", "EMPRESA A", "Contabilizado", 10.0, "2025-01-01", "133100"),
        ("12345678000270", "EMPRESA A FILIAL", "Contabilizado", 5.0, "2025-02-01", "200200"),
        ("12345678000199", "EMPRESA A", "Cancelado", 99.0, "2025-03-01", "133100")])
    con.commit(); con.close()
    monkeypatch.setattr(U, "_ro", lambda linhas=False: _con(db))
    d = json.loads(U.api_empresa_raiz(raiz="12.345.678").body)
    assert d["cadastro"]["razao_social"] == "EMPRESA A"
    assert [(x["cnpj"], x["total"]) for x in d["pagamento"]["cnpjs"]] == [
        ("12.345.678/0001-99", 10.0), ("12.345.678/0002-70", 5.0)]
    d = json.loads(U.api_empresa_raiz(raiz="87654321").body)
    assert d["pagamento"]["estado"] == "INDISPONIVEL" and d["cadastro"] is None
    assert U.api_empresa_raiz(raiz="123").status_code == 400
