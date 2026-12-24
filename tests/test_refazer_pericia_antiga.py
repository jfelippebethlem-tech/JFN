# -*- coding: utf-8 -*-
"""Regra de julgar mudou → o laudo antigo se refaz: por dinheiro pago, com teto e só quando não há perícia nova esperando."""
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.ob_processo import chave_processo
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import refazer_pericia_antiga as R

pytestmark = precisa_pg
A, B, C = "010001/000001/2024", "010001/000002/2024", "010001/000003/2024"
PAGO = {chave_processo(A): (10.0, False), chave_processo(B): (900.0, False), chave_processo(C): (50.0, True)}


def _laudos(con):  # noqa: F811
    con.execute("CREATE TABLE IF NOT EXISTS laudos_v2(processo text, prompt_version text, estagio_versao text, vigente boolean, cobertura jsonb)")
    con.execute("TRUNCATE laudos_v2")
    for proc, pv, lidos in ((A, "pv0-1", 3), (B, "pv0-1", 3), (C, "pv0-1", 3), ("LIDO-NADA", "pv0-1", 0),
                            ("ATUAL", P.PROMPT_VERSION, 3)):
        con.execute("INSERT INTO laudos_v2 VALUES (%s, %s, %s, true, jsonb_build_object('docs_julgados', %s::int))",
                    (proc, pv, P.VERSAO, lidos))
        con.execute("INSERT INTO jobs(tipo, chave, payload, estado, concluido_em) VALUES ('periciar', %s, jsonb_build_object('cnpj', '1'), 'feito', now() - interval '20 days')",
                    (f"periciar:{proc}",))


def _abertos(con):  # noqa: F811
    return {r[0] for r in con.execute("SELECT chave FROM jobs WHERE estado = 'fila' AND payload ? 'refazer'")}


def test_couto_e_maior_pagamento_primeiro_com_teto(con):  # noqa: F811
    _laudos(con)
    assert R.refazer(con, con, PAGO, teto=2) == [C, B]
    assert _abertos(con) == {f"periciar:{C}", f"periciar:{B}"}
    assert con.execute("SELECT count(*) FROM jobs WHERE estado = 'fila' AND payload->>'cnpj' = '1'").fetchone()[0] == 2   # o pedido de origem fica
    prios = {r[0] for r in con.execute("SELECT prioridade FROM jobs WHERE estado = 'fila'")}
    assert min(prios) >= 30
    assert R.refazer(con, con, PAGO, teto=2) == []            # os 2 ainda esperam: nada a mais


def test_pericia_nova_na_fila_vem_antes_e_o_recem_refeito_nao_volta(con):  # noqa: F811
    _laudos(con)
    con.execute("INSERT INTO jobs(tipo, chave, payload, estado) VALUES ('periciar', 'periciar:NOVA', '{}', 'fila')")
    assert R.refazer(con, con, PAGO, teto=1) == []
    con.execute("DELETE FROM jobs WHERE chave = 'periciar:NOVA'")
    con.execute("UPDATE jobs SET concluido_em = now()")            # rodou e não saiu laudo novo: não entra em laço
    assert R.refazer(con, con, PAGO, teto=5) == []
