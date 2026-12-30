# -*- coding: utf-8 -*-
"""Gravação da cláusula × julgado: só a posterior ao julgado vira achado, a Prefeitura fica fora e a releitura é só do que mudou."""
from __future__ import annotations

import json
import sqlite3

from compliance_agent import varredura_orgaos as VO
from compliance_agent.detectores import clausula_julgado as D

LEI = " Lei 14.133/2021. " + "Condições gerais do edital. " * 90
VISITA = "Da licitação. A vistoria do local é obrigatória para os licitantes."
P = "42498600000171-1-"


def _bases(tmp_path):
    con = sqlite3.connect(tmp_path / "c.db")
    con.execute("CREATE TABLE edital_documento (numero_controle_pncp TEXT, orgao_cnpj TEXT, objeto TEXT, valor_estimado REAL, texto TEXT)")
    con.execute("CREATE TABLE pncp_certame_datas (certame TEXT, processo TEXT, unidade TEXT, data_publicacao TEXT)")
    linhas = {"000001/2026": VISITA, "000002/2026": "Da licitação. A vistoria não é obrigatória.",
              "000003/2026": "Habilitação: comprovação da cota de aprendizes.", "000004/2026": "Habilitação: comprovação da cota de aprendizes.",
              "000005/2026": "PREFEITURA DA CIDADE DO RIO DE JANEIRO " * 3 + VISITA}
    for i, (n, t) in enumerate(linhas.items(), 1):
        con.execute("INSERT INTO edital_documento VALUES (?, '42498600000171', 'obj', 1000, ?)", (P + n, t + LEI))
        con.execute("INSERT INTO pncp_certame_datas VALUES (?, ?, 'UERJ', ?)", (P + n, f"SEI-260007/00000{i}/2026", "2026-05-02" if i != 4 else "2026-08-01"))
    con.execute("INSERT INTO edital_documento VALUES (?, '42498600000171', 'obj', 1000, ?)", (P + "000007/2026", VISITA + LEI))
    con.execute("INSERT INTO pncp_certame_datas VALUES (?, '77/2026', 'PREF.MUN.DE TRES RIOS', '2026-05-02')", (P + "000007/2026",))
    con.execute("INSERT INTO edital_documento VALUES (?, '42498600000171', 'obj', 1000, ?)", (P + "000006/2026", VISITA + LEI))
    con.execute("INSERT INTO pncp_certame_datas VALUES (?, '006300.000617/2026-74', 'MRJ-PREFEITURA MUNICIPAL DO RIO DE JANEIRO', '2026-05-02')", (P + "000006/2026",))
    con.commit()
    return con, VO.abrir_achados(str(tmp_path / "a.db"))


def test_so_a_clausula_posterior_ao_julgado_vira_achado(tmp_path):
    con, ca = _bases(tmp_path)
    n = D.gravar(con, ca)
    assert (n["lidos"], n["faltam"], n["processos"], n["destaque"]) == (7, 0, 2, 2)
    linhas = {p: (json.loads(v)["regras"], m) for p, v, m in ca.execute("SELECT processo, valores, motivo FROM achado_detector")}
    assert set(linhas) == {"SEI-260007/000001/2026", "SEI-260007/000004/2026"}          # aprendizes: julgado de 08/07/2026
    assert linhas["SEI-260007/000001/2026"][0] == ["visita_obrigatoria"] and "23/07/2014" in linhas["SEI-260007/000001/2026"][1]


def test_rele_so_o_que_mudou_e_rebaixa_o_que_caiu(tmp_path):
    con, ca = _bases(tmp_path)
    D.gravar(con, ca)
    assert D.gravar(con, ca)["lidos"] == 0
    con.execute("UPDATE edital_documento SET texto = ? WHERE numero_controle_pncp = ?", ("Errata: visita facultativa." + LEI, P + "000001/2026"))
    n = D.gravar(con, ca)
    assert (n["lidos"], n["cairam"], n["processos"]) == (1, 1, 1)
    assert ca.execute("SELECT status FROM achado_detector WHERE processo = 'SEI-260007/000001/2026'").fetchone()[0] == "descartado"


def test_a_fonte_diz_o_tribunal_certo():
    assert D._fonte("Súmula TCE-RJ 1") == "Súmula TCE-RJ 1"
    assert D._fonte("Súmula TCU 283") == "Súmula TCU 283"
    assert D._fonte("964/2012-Plenário") == "TCU, Acórdão 964/2012-Plenário"


def test_clausula_que_o_proprio_edital_desmente_nao_e_destaque(tmp_path):
    con, ca = _bases(tmp_path)
    retem = "O pagamento fica condicionado à regularidade fiscal da contratada."
    normal = " Havendo a execução do objeto, os pagamentos serão realizados normalmente."
    con.execute("UPDATE edital_documento SET texto = ? WHERE numero_controle_pncp = ?", (retem + LEI, P + "000001/2026"))
    con.execute("UPDATE edital_documento SET texto = ? WHERE numero_controle_pncp = ?", (retem + normal + LEI, P + "000002/2026"))
    D.gravar(con, ca)
    destaque = {p: json.loads(v)["destaque"] for p, v in ca.execute("SELECT processo, valores FROM achado_detector")}
    assert destaque["SEI-260007/000001/2026"] is True
    assert destaque["SEI-260007/000002/2026"] is False
