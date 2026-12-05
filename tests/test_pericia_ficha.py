# -*- coding: utf-8 -*-
"""Ficha oficial da perícia (4/12/2026): família embutida na cópia distribuída da fonte e lida pelo E11."""
import json
import sqlite3

from compliance_agent.aplicacao.estagios import pericia_ficha as PF
from compliance_agent.fluxo import fonte_coleta as FC


def test_familia_embutida_e_lida_pelos_digitos_do_processo(tmp_path):
    arq = tmp_path / "sei_familia.json"
    arq.write_text(json.dumps({"cita": {"SEI-140001/057912/2025": {"SEI-140001/000001/2024": 7}},
                               "citado_por": {"SEI-140001/057912/2025": {"SEI-140001/099999/2026": 2}},
                               "no_acervo": ["SEI-140001/000001/2024"]}), encoding="utf-8")
    con = sqlite3.connect(":memory:")
    assert FC.embutir_familia(con, arq) == 2
    f = PF.familia(con, "140001/057912/2025")                       # sem o prefixo SEI-: casa pelos dígitos
    assert f["estado"] == "OK"
    assert f["cita"] == [{"processo": "SEI-140001/000001/2024", "n_docs": 7, "no_acervo": True}]
    assert f["citado_por"] == [{"processo": "SEI-140001/099999/2026", "n_docs": 2, "no_acervo": False}]
    assert PF.familia(con, "999999/000001/2020") == {"estado": "OK", "cita": [], "citado_por": []}


def test_sem_json_nao_cria_tabela_e_o_leitor_declara_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setattr(FC, "FAMILIA_DB", tmp_path / "nao.db")
    con = sqlite3.connect(":memory:")
    assert FC.embutir_familia(con, tmp_path / "nao_existe.json") == 0
    assert PF.familia(con, "140001/057912/2025")["estado"] == "INDISPONIVEL"
    assert any("FAMÍLIA: INDISPONIVEL" in x for x in PF.bloco({"familia": PF.familia(con, "1/1/2020")}))


def test_instalar_familia_grava_arquivo_proprio_sem_tocar_a_base(tmp_path, monkeypatch):
    js = tmp_path / "f.json"
    js.write_text(json.dumps({"cita": {"SEI-1/2/2020": {"SEI-3/4/2021": 1}}, "citado_por": {}, "no_acervo": []}))
    fam = tmp_path / "familia.db"
    assert FC.instalar_familia(js, "0" * 32, fam).startswith("familia: md5 divergente")       # controle negativo
    assert not fam.exists()
    assert FC.instalar_familia(js, FC._md5(js), fam) == "familia ok: 1 linhas"
    monkeypatch.setattr(FC, "FAMILIA_DB", fam)
    base = sqlite3.connect(":memory:")                       # a fonte do nó NÃO tem a tabela: lê o arquivo próprio
    assert PF.familia(base, "1/2/2020")["cita"][0]["processo"] == "SEI-3/4/2021"
    monkeypatch.setattr(FC, "FAMILIA_DB", tmp_path / "nao.db")
    assert PF.familia(base, "1/2/2020")["estado"] == "INDISPONIVEL"
