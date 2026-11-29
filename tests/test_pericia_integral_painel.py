# -*- coding: utf-8 -*-
"""Painel das perícias integrais: rodada VIGENTE pela régua única (SQL_RODADA_VIGENTE), estado honesto, CPF mascarado."""
from __future__ import annotations

import json
import sqlite3

from compliance_agent import pericia_integral as PI
from compliance_agent import pericia_integral_painel as PP


def _db(tmp_path):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(PI._DDL)
    ins = ("INSERT INTO pericia_integral(rodada,processo,eixo,grau,achados,modelo,provedor,versao_prompt,"
           "conferido_opus,valor_pago,criado_em) VALUES(?,?,?,?,?,?,?,?,?,?,?)")
    ach = json.dumps({"achados": [{"citacao": "sócio CPF 123.456.789-01", "grau": 2, "ponto": "E2"}],
                      "hipotese_inocente": "aditivo justificado"})
    # processo A: rodada da cascata (substituída, 2) e depois a do Opus (vigente, 1)
    for rod, conf, g in (("r1", 2, 1), ("r2", 1, 2)):
        con.execute(ins, (rod, "SEI-1", "_global", g, json.dumps({"cobertura": {"leitura": "integral", "fracao_lida": 1.0}}),
                          "m", "p", "pi-3", conf, 100.0, f"2026-11-2{rod[1]}"))
        con.execute(ins, (rod, "SEI-1", "economicidade", g, ach, "m", "p", "pi-3", conf, 100.0, f"2026-11-2{rod[1]}"))
    # processo B: só proposta da cascata (0) → NÃO JULGADO; OB nula = INDISPONÍVEL, não zero
    con.execute(ins, ("r3", "SEI-2", "_global", 1, "{}", "gemini", "p", "pi-3", 0, None, "2026-11-25"))
    con.execute(ins, ("r3", "SEI-2", "juridico", 1, "{}", "gemini", "p", "pi-3", 0, None, "2026-11-25"))
    con.commit(); con.close()
    return db


def test_listar_rodada_vigente_e_estado(tmp_path, monkeypatch):
    db = _db(tmp_path)
    monkeypatch.setattr(PI, "_ro", lambda: sqlite3.connect(f"file:{db}?mode=ro", uri=True))
    r = PP.listar()
    assert r["ok"] and r["total"] == 2 and r["verificados"] == 1
    a = next(x for x in r["itens"] if x["processo"] == "SEI-1")
    assert a["rodada"] == "r2" and a["estado"] == "VERIFICADO" and a["grau_max"] == 2 and a["eixos_graves"] == "economicidade"
    assert a["leitura"] == "integral" and a["n_achados"] == 1
    b = next(x for x in r["itens"] if x["processo"] == "SEI-2")
    assert b["estado"] == "NÃO JULGADO" and b["valor_pago"] is None        # INDISPONÍVEL ≠ R$ 0,00
    assert r["itens"][0]["processo"] == "SEI-1"                            # o mais grave primeiro
    assert "123.456.789-01" not in json.dumps(r)


def test_detalhe_eixos_historico_e_cpf(tmp_path, monkeypatch):
    db = _db(tmp_path)
    monkeypatch.setattr(PI, "_ro", lambda: sqlite3.connect(f"file:{db}?mode=ro", uri=True))
    d = PP.detalhe("SEI-1")
    assert d["ok"] and d["global"]["rodada"] == "r2" and d["global"]["estado"] == "VERIFICADO"
    assert [e["eixo"] for e in d["eixos"]] == ["economicidade"] and d["eixos"][0]["pergunta"]
    assert [h["situacao"] for h in d["historico"]] == ["vigente/Opus", "substituída pelo Opus"]
    s = json.dumps(d, ensure_ascii=False)
    assert "123.456.789-01" not in s and "***.456.789-**" in s
    assert PP.detalhe("SEI-9")["ok"] is False and "informe" in PP.detalhe("")["erro"]
