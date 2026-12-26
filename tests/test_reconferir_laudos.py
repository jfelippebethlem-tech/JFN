# -*- coding: utf-8 -*-
"""26/12/2026: reconferência só do que passou por versão anterior, e o achado derrubado fora do quadro, no PostgreSQL de verdade."""
from __future__ import annotations

import json

from compliance_agent import laudos_painel as LP
from compliance_agent import quadro_ilicito, reincidencia
from compliance_agent.aplicacao.estagios import conferir as C
from compliance_agent.fluxo import fila
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401
from tools import reconferir_laudos as T


def _laudos(con, esq):
    con.execute(C.DDL.format(e=esq))
    con.execute(f'CREATE TABLE IF NOT EXISTS "{esq}".laudos_v2(processo text, vigente bool, grau_global int, modelo text, cobertura jsonb, laudo jsonb, '
                "criado_em timestamptz)")
    con.execute(f'TRUNCATE "{esq}".laudos_v2, "{esq}".conferencia_e12')
    a = {"doc_id": "sei:1", "ponto": "O4", "grau": 2, "estado": "VERIFICADO", "consequencia": "determinacao"}
    for p, nota, versao, resposta in (("velho", 2, "e12-4", None), ("hoje", 2, C.VERSAO_LAUDO, {"achados_derrubados": [
            {"id": "execucao/1", "doc_id": "sei:1", "falha": "citacao", "porque": "de outra nota"}]}), ("nota1", 1, "e12-4", None), ("sem", 2, None, None)):
        laudo = {"ob_paga": 10, "eixos": {"execucao": {"achados": [{**a, "descricao": d} for d in ("fica", "caiu")]}}}
        con.execute(f"INSERT INTO \"{esq}\".laudos_v2 VALUES (%s, true, %s, 'm', '{{\"docs_julgados\": 1}}', %s, now() - interval '1 hour')", (p, nota, json.dumps(laudo)))
        if versao:
            con.execute(f'INSERT INTO "{esq}".conferencia_e12(chave, entrada_sha, alvo, ref, motivos, decisao, estado, motivo, versao, veredito, resposta) '
                        "VALUES (%s, 's', 'laudo', %s, '[]', 'fila', 'CONFERIDO', 'm', %s, 'confirma', %s)", (p, p, versao, json.dumps(resposta or {})))
        fila.enfileirar(con, "conferir", f"conferir:laudo:{p}", {"ref": p})
    con.execute("UPDATE jobs SET estado = 'feito'")


@precisa_pg
def test_reabre_so_a_nota_pedida_de_versao_anterior(con, esquema_tmp):  # noqa: F811
    _laudos(con, esquema_tmp)
    assert T.alvos(con, esquema_tmp, 2, C.VERSAO_LAUDO) == ["velho"] and T.alvos(con, esquema_tmp, 1, C.VERSAO_LAUDO) == ["nota1"]
    assert T.reabrir(con, ["velho"]) == 1 and T.reabrir(con, ["velho"]) == 0
    assert con.execute("SELECT chave FROM jobs WHERE estado = 'fila'").fetchall() == [("conferir:laudo:velho",)]


@precisa_pg
def test_achado_derrubado_sai_do_quadro_e_da_reincidencia(con, esquema_tmp):  # noqa: F811
    _laudos(con, esquema_tmp)
    fora = LP.chaves_derrubadas(con, esquema_tmp)
    assert fora == ["hoje|execucao/1|sei:1"]
    quadro = [(p, a["descricao"]) for p, _m, _ob, a in con.execute(quadro_ilicito._SQL.format(esq=esquema_tmp), (fora,)).fetchall()]
    assert ("hoje", "fica") in quadro and ("hoje", "caiu") not in quadro and ("velho", "caiu") in quadro
    n = {p: k for p, _pt, _g, k in con.execute(reincidencia._SQL.format(esq=esquema_tmp), (fora,)).fetchall()}
    assert n["hoje"] == 1 and n["velho"] == 2
