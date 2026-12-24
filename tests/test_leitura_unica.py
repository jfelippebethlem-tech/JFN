# -*- coding: utf-8 -*-
"""Leitura única: fatos de todos os documentos numa chamada só; a nota ordena a fila, não descarta processo."""
from __future__ import annotations

import json

from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture
from tools import leitura_unica as U


def test_montar_junta_por_documento_tira_repetido_e_diz_o_que_cortou():
    fatos = [("sei:1", "valor", "R$ 10,00", "total"), ("sei:1", "valor", "R$ 10,00", "total"), ("sei:2", "ato", None, "atesto")]
    t = U.montar(fatos, {"sei:1": "NF", "sei:2": "Despacho", "sei:3": "Ofício"})
    assert t.count("valor: total = R$ 10,00") == 1 and "## sei:2 Despacho" in t and "sei:3 Ofício" in t.split("SEM FATO")[1]
    longo = U.montar([("sei:1", "ato", None, f"fato {i} " + "x" * 100) for i in range(300)], {}, teto=5000)
    assert len(longo) <= 5000 and "(+2" in longo


def test_conferir_so_aceita_documento_que_existe():
    r = U.conferir("texto " + json.dumps({"nota": 12, "suspeitas": [{"grau": 2, "o_que": "a", "docs": ["sei:1 (NF)", "sei:9"]},
                                                                    {"grau": 2, "o_que": "b", "docs": ["sei:9"]}],
                                         "documentos_a_ler": ["sei:1", "sei:1", "sei:9"]}), {"sei:1"})
    assert r["nota"] == 10 and [s["docs"] for s in r["suspeitas"]] == [["sei:1"]] and r["documentos_a_ler"] == ["sei:1"]
    assert U.conferir("sem json", set()) is None and U.conferir('{"resumo": "x"}', set()) is None


@precisa_pg
def test_alvos_e_ordem(esquema_tmp):  # noqa: F811
    from compliance_agent.fluxo import fila
    con = fila.conectar(DSN, esquema_tmp)
    con.execute(U.DDL)
    con.execute("CREATE TABLE laudos_v2(processo text, vigente boolean, cobertura jsonb)")
    con.execute("""INSERT INTO laudos_v2 VALUES ('com_laudo', true, '{"docs_julgados": 3}'), ('laudo_vazio', true, '{"docs_julgados": 0}')""")
    for p in ("pronto", "com_laudo", "laudo_vazio", "lendo", "ja_lido"):
        fila.enfileirar(con, "periciar", f"periciar:{p}", {"processo": p}, prioridade=33)
    fila.enfileirar(con, "fatos", "fatos:lendo", {"processo": "lendo"}, prioridade=36)
    U.gravar(con, "ja_lido", {"nota": 8}, 5)
    assert U.alvos(con, con, esquema_tmp, 10) == ["pronto", "laudo_vazio"]
    assert U.adiantar_nota_alta(con, con) == 1 and U.adiantar_nota_alta(con, con) == 0
    assert con.execute("SELECT chave FROM jobs WHERE prioridade = %s", (U.PRIORIDADE_NOTA_ALTA,)).fetchall() == [("periciar:ja_lido",)]
    con.close()
