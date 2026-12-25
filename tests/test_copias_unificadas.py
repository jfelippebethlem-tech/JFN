# -*- coding: utf-8 -*-
"""Cópias idênticas viraram uma função só (F21, 25/12/2026): quem usava cada cópia usa a mesma, com o mesmo resultado."""
import zipfile

import tools.receita_dump as RD
from compliance_agent.aplicacao.detectores import fracionamento_objeto as E10
from compliance_agent.sei import acervo_texto
from tools import empresas_dump_sweep, empresas_min_build, socios_dump_sweep, socios_reverso_build, sweep_fracionamento_tcerj


def test_sweep_do_tcerj_usa_a_regra_do_detector():
    assert sweep_fracionamento_tcerj._norm_processo is E10._norm_processo
    assert sweep_fracionamento_tcerj._sem_nome_da_unidade is E10._sem_nome_da_unidade
    assert E10._norm_processo("SEI 310001/001411/2024A") == E10._norm_processo("SEI-310001/001411/2024a") == "3100010014112024A"
    assert E10._sem_nome_da_unidade("toner para o DEGASE", "DEGASE - Novo") == "toner para o  "


def test_quatro_indexadores_da_receita_usam_o_mesmo_zip_ok(tmp_path):
    for m in (empresas_dump_sweep, empresas_min_build, socios_dump_sweep, socios_reverso_build):
        assert m.zip_ok is RD.zip_ok and m.conectar is RD.conectar
    bom, ruim = tmp_path / "a.zip", tmp_path / "b.zip"
    with zipfile.ZipFile(bom, "w") as z:
        z.writestr("x.csv", "1")
    ruim.write_bytes(bom.read_bytes()[:20])
    assert RD.zip_ok(bom) is True and RD.zip_ok(ruim) is False
    con = RD.conectar(tmp_path / "c.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and con.execute("PRAGMA busy_timeout").fetchone()[0] == 60000
    con.close()


def test_docs_sem_etiqueta_ignora_lixo_e_nao_muda_o_original():
    docs = [{"ref": "a", "texto": None, "x": 1}, "lixo", {"texto": "corpo do documento"}]
    out = acervo_texto.docs_sem_etiqueta(docs)
    assert out == [{"ref": "a", "texto": "", "x": 1}, {"texto": "corpo do documento"}] and docs[0]["texto"] is None
    assert acervo_texto.docs_sem_etiqueta(out) == out and acervo_texto.docs_sem_etiqueta(None) == []
