# -*- coding: utf-8 -*-
"""Só volta à perícia o laudo de modelo fraco COM motivo concreto de erro; por dinheiro pago, com teto, depois das novas."""
import pytest

from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.ob_processo import chave_processo
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import refazer_pericia_antiga as R

A, B, C = "010001/000001/2024", "010001/000002/2024", "010001/000003/2024"
PAGO = {chave_processo(A): (10.0, False), chave_processo(B): (900.0, False), chave_processo(C): (50.0, True)}
PORQUE = {A: R.CONFERENCIA, B: R.DOCUMENTO, C: R.CONFERENCIA}
FRACO, FORTE = "claude-sonnet-5-5@assinatura", "claude-sonnet-5-6@assinatura"


@pytest.mark.parametrize("modelo,esperado", [
    (FRACO, True), ("claude-sonnet-5-5@api-lote", True), ("claude-haiku-4-5", True), ("hy4-flash:free", True), ("claude-opus-4-8", True),
    (FORTE, False), ("claude-opus-5-5@assinatura", False), ("claude-opus-5-6", False), ("claude-sonnet-6", False)])
def test_modelo_fraco(modelo, esperado):
    assert R.fraco(modelo) is esperado


@precisa_pg
def test_so_tem_motivo_o_fraco_com_erro_concreto(con, esquema_tmp, monkeypatch):  # noqa: F811
    con.execute("CREATE TABLE laudos_v2(processo text, prompt_version text, estagio_versao text, modelo text, vigente boolean DEFAULT true, "
                "cobertura jsonb DEFAULT '{\"docs_julgados\": 3}', laudo jsonb, criado_em timestamptz DEFAULT '2026-12-10')")
    con.execute("CREATE TABLE conferencia_e12(ref text, em timestamptz, veredito text, motivo text, alvo text, estado text, resposta text)")
    con.execute("CREATE TABLE transformacao(processo text, doc_id text, tipo text, saida_sha text, criada_em timestamptz)")

    def laudo(proc, modelo, ponto="C1", pv=P.PROMPT_VERSION):
        con.execute("INSERT INTO laudos_v2(processo, prompt_version, estagio_versao, modelo, laudo) VALUES (%s, %s, %s, %s, "
                    "jsonb_build_object('eixos', jsonb_build_object('preco', jsonb_build_object('achados', jsonb_build_array("
                    "jsonb_build_object('ponto', %s::text))))))", (proc, pv, P.VERSAO, modelo, ponto))
        con.execute("INSERT INTO transformacao VALUES (%s, 'd1', 'texto_nativo', 'x', '2026-12-01')", (proc,))

    def confere(proc, veredito, em="2026-12-11"):
        con.execute("INSERT INTO conferencia_e12 VALUES (%s, %s, %s, 'm', 'laudo', 'CONFERIDO')", (proc, em, veredito))
    for proc, modelo in (("rebaixado", FRACO), ("contestado", FRACO), ("forte", FORTE), ("confirmado", FRACO), ("antes", FRACO)):
        laudo(proc, modelo)
    for proc, v in (("rebaixado", "rebaixa"), ("contestado", "diverge"), ("forte", "rebaixa"), ("confirmado", "confirma")):
        confere(proc, v)
    confere("antes", "rebaixa", "2026-12-09")                     # conferiu o laudo anterior a este
    laudo("doc-novo", FRACO)
    con.execute("INSERT INTO transformacao VALUES ('doc-novo', 'd2', 'ocr', 'y', '2026-12-20')")
    laudo("doc-relido", FRACO)
    con.execute("INSERT INTO transformacao VALUES ('doc-relido', 'd1', 'texto_nativo', 'z', '2026-12-20')")
    laudo("so-versao", FRACO, pv="pv0-1")
    laudo("forte-versao", FORTE, pv="pv0-1")
    laudo("ponto", FRACO, ponto="O5")
    monkeypatch.setattr(R, "PONTO_MUDOU", {"O5": "2026-12-15"})
    porque, sem = R.motivos(con, con, esquema_tmp)
    assert porque == {"rebaixado": R.CONFERENCIA, "contestado": R.CONFERENCIA, "doc-novo": R.DOCUMENTO, "ponto": R.PONTO}
    assert sem == 5                                               # confirmado, antes, doc-relido, so-versao, forte-versao


def _feitos(con):  # noqa: F811
    for p in (A, B, C):
        con.execute("INSERT INTO jobs(tipo, chave, payload, estado, concluido_em) VALUES ('periciar', %s, jsonb_build_object('cnpj', '1'), "
                    "'feito', now() - interval '20 days')", (f"periciar:{p}",))


@precisa_pg
def test_couto_e_maior_pagamento_primeiro_com_teto(con):  # noqa: F811
    _feitos(con)
    assert R.refazer(con, PORQUE, PAGO, teto=2) == [C, B]
    linhas = {r[0]: r[1:] for r in con.execute("SELECT chave, payload, prioridade FROM jobs WHERE estado = 'fila'")}
    assert set(linhas) == {f"periciar:{C}", f"periciar:{B}"}
    assert all(p["cnpj"] == "1" and prio >= 30 for p, prio in linhas.values())       # o pedido de origem fica
    assert "refazer" in linhas[f"periciar:{C}"][0] and "refazer" not in linhas[f"periciar:{B}"][0]   # doc novo: só lê o novo
    assert R.refazer(con, PORQUE, PAGO, teto=2) == []              # os 2 ainda esperam: nada a mais


@precisa_pg
def test_pericia_nova_na_fila_vem_antes_e_o_recem_refeito_nao_volta(con):  # noqa: F811
    _feitos(con)
    con.execute("INSERT INTO jobs(tipo, chave, payload, estado) VALUES ('periciar', 'periciar:NOVA', '{}', 'fila')")
    assert R.refazer(con, PORQUE, PAGO, teto=1) == []
    con.execute("DELETE FROM jobs WHERE chave = 'periciar:NOVA'")
    con.execute("UPDATE jobs SET concluido_em = now()")            # rodou e não saiu laudo novo: não entra em laço
    assert R.refazer(con, PORQUE, PAGO, teto=5) == []
