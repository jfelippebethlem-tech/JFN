# -*- coding: utf-8 -*-
"""Lista cortada ou fonte que falhou não pode parecer lista inteira (25/12/2026)."""
from __future__ import annotations

import asyncio
import sqlite3

import httpx
import pytest

from compliance_agent import cruzamentos_intel as CI
from compliance_agent import lex_conflito as LC
from compliance_agent import sobrepreco as SP
from compliance_agent.collectors import portal_transparencia as PT
from compliance_agent.collectors import querido_diario as QD
from tools import siga_contratos as SC
from tools import siga_sancoes as SS


def _cliente(responder, sincrono=False):
    t = httpx.MockTransport(responder)
    return httpx.Client(transport=t) if sincrono else httpx.AsyncClient(transport=t)


def test_lex_conta_todos_os_tac_do_fornecedor_e_nao_o_xara(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE doerj_tac (data_doe, numero_tac, orgao, valor, processo, fornecedor, cnpj)")
    con.executemany("INSERT INTO doerj_tac VALUES (?,?,'SES',1.0,'','BRAVO OUTRA LTDA','')", [(f"2024-{i:04d}", str(i)) for i in range(500)])
    con.executemany("INSERT INTO doerj_tac VALUES (?,?,'SES',1.0,'','BRAVO SERVICOS ESPECIAIS LTDA','')", [(f"2026-{i:04d}", str(i)) for i in range(250)])
    con.commit()
    monkeypatch.setattr(LC, "_resolver_db", lambda: db)
    r = LC.tacs_do_fornecedor("", "BRAVO SERVICOS ESPECIAIS LTDA")
    assert len(r) == 250 and r[-1]["data"] == "2026-0249"


def test_corrida_de_dezembro_diz_o_total_e_nao_o_tamanho_do_corte(tmp_path):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (credor, nome_credor, valor REAL, data_emissao, status, numero_ob, ug_emitente)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,3e6,'10/12/2025','Contabilizado',?,'1')", [(f"{i:014d}", f"EMPRESA {i}", str(i)) for i in range(1, 8)])
    con.commit()
    r = CI.corrida_dezembro(str(db), limite=3)
    assert (r["n"], len(r["achados"])) == (7, 3)


def test_preco_de_referencia_le_as_paginas_e_nao_confunde_queda_com_falta(monkeypatch):
    real = httpx.AsyncClient
    paginas = {1: [{"precoUnitario": 10}] * 100, 2: [{"precoUnitario": 10}] * 100, 3: [{"precoUnitario": 30}] * 50}
    fora = set()

    def resp(req):
        p = int(req.url.params["pagina"])
        return httpx.Response(503) if p in fora else httpx.Response(200, json={"resultado": paginas.get(p, [])})
    monkeypatch.setattr(SP.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(resp)))
    assert asyncio.run(SP.sobrepreco(1))["n_amostra"] == 250
    fora.add(3)
    r = asyncio.run(SP.sobrepreco(1, valor_pago=99))
    assert r["mediana_ref"] is None and "não respondeu" in r["fonte"]
    fora.clear()
    paginas.clear()
    assert "sem amostra" in asyncio.run(SP.sobrepreco(1))["fonte"]


def test_portal_da_transparencia_le_todas_as_paginas():
    def rodar(lotes):
        async def f():
            async with _cliente(lambda q: lotes[int(q.url.params["pagina"]) - 1]) as c:
                return await PT.consultar(c, "ceis", {"nome": "x"}, "k")
        return asyncio.run(f())
    cheia = httpx.Response(200, json=[{"i": 1}] * 15)
    assert len(rodar([cheia, httpx.Response(200, json=[{"i": 2}] * 3)])[1]) == 18
    assert rodar([cheia, httpx.Response(500)]) == (False, [], "HTTP 500")


@pytest.mark.parametrize("total,texto,esperado", [(500, "contrato", None), (1, "contrato", False), (500, "aplica multa", True)])
def test_diario_so_diz_sem_sancao_quando_leu_tudo(monkeypatch, total, texto, esperado):
    async def fake(*a):
        return True, [{"excerpts": [{"text": texto}]}], total
    monkeypatch.setattr(QD, "_buscar_medido", fake)
    r = asyncio.run(QD.historico_empresa("X"))
    assert (r["tem_sancao_historica"], r["total_publicacoes"], r["lidas"]) == (esperado, total, 1)


def test_siga_le_ate_o_fim_e_pagina_que_falha_levanta(monkeypatch):
    monkeypatch.setattr(SC.time, "sleep", lambda s: None)

    def resp(fora):
        def f(req):
            inicio = int(dict(x.split("=") for x in req.content.decode().split("&"))["start"])
            if inicio == fora:
                return httpx.Response(502)
            return httpx.Response(200, json={"recordsFiltered": 1150, "data": [["c"] * 12] * min(100, 1150 - inicio)})
        return f
    assert len(SC.listar("11222333000181", _cliente(resp(None), True))) == 1150
    with pytest.raises(httpx.HTTPStatusError):
        SC.listar("11222333000181", _cliente(resp(300), True))


def test_siga_sancoes_vazio_nao_zera_a_tabela(tmp_path, monkeypatch):
    monkeypatch.setattr(SS, "DB", tmp_path / "c.db")
    item = {k: "x" for k in ("id_sancao", "nome", "doc", "tipo_doc", "enquadramento", "data_efetivacao", "orgao_apenador", "status")}
    SS.materializar([item] * 10)
    for ruim in ([item] * 4, []):
        with pytest.raises(RuntimeError, match="tabela mantida"):
            SS.materializar(ruim)
    assert sqlite3.connect(tmp_path / "c.db").execute("SELECT count(*) FROM siga_sancoes").fetchone() == (10,)


def test_corrida_de_dezembro_conta_ano_a_ano(tmp_path):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, credor, nome_credor, valor REAL, data_emissao, status, ug_emitente)")
    linhas = [("A" * 14, "10/06/2023", 9e6), ("A" * 14, "20/12/2024", 3e6), ("B" * 14, "10/06/2024", 3e6), ("B" * 14, "20/12/2024", 1e6)]
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,'Contabilizado','1')",
                    [(str(i), c, c, v, d) for i, (c, d, v) in enumerate(linhas)])
    con.commit()
    con.close()
    (a,) = CI.corrida_dezembro(str(db))["achados"]
    assert (a["cnpj"], a["anos"], a["total"], a["share"]) == ("A" * 14, "2024", 3e6, 1.0)
