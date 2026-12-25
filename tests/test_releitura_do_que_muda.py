# -*- coding: utf-8 -*-
"""Lido uma vez não é lido para sempre (25/12/2026): aditivo, janela de contrato e favorecido de emenda voltam à fila."""
from __future__ import annotations

import asyncio
import sqlite3

import httpx
import pytest

from compliance_agent.collectors import pncp
from compliance_agent.emendas import db as edb
from compliance_agent.emendas import favorecidos as FAV
from compliance_agent.emendas import pericia as PE
from compliance_agent.pcrj import gastos_db, pericia_gastos
from compliance_agent.reporting import intel_md
from tools import pcrj_gastos_coletar as GC

ESTADO, RIO, EXERCITO = "42498600000171", "42498733000148", "00394452000103"


@pytest.fixture()
def con(tmp_path):
    c = sqlite3.connect(tmp_path / "compliance.db")
    c.row_factory = sqlite3.Row
    gastos_db.init_schema(c)
    edb.init_schema(c)
    c.execute("CREATE TABLE contrato_aditivo (numero_controle_pncp, sequencial_termo, numero_termo, objeto, valor_acrescido, valor_global, "
              "prazo_aditado_dias, vigencia_fim, qualif_acrescimo, qualif_vigencia, qualif_reajuste, fundamento_legal, data_assinatura, "
              "tipo_termo, processo, PRIMARY KEY (numero_controle_pncp, sequencial_termo))")
    yield c
    c.close()


def _contrato(con, n, orgao=ESTADO, fonte="pncp_estado", fim="2099-01-01", checado=1, em=None, aditivos=0):
    ncp = f"{orgao}-2-{n:06d}/2026"
    con.execute("INSERT INTO pcrj_contratos (numero_controle_pncp, orgao_cnpj, orgao_nome, valor_inicial, valor_global, vigencia_fim, fonte, "
                "aditivos_checados, aditivos_em, num_aditivos) VALUES (?,?,'X',100,100,?,?,?,?,?)", (ncp, orgao, fim, fonte, checado, em, aditivos))
    return ncp


def _termos(monkeypatch, valor=20.0):
    lidos = []

    async def fake(cnpj, ano, seq):
        lidos.append(int(seq))
        return True, [{**pncp._parse_termo({"sequencialTermoContrato": 1}), "valor_acrescido": valor}]
    monkeypatch.setattr(pncp, "_termos_medidos", fake)
    return lidos


def test_contrato_em_vigor_volta_a_fila_de_aditivos_e_o_vencido_nao(con, monkeypatch):
    lidos = _termos(monkeypatch)
    _contrato(con, 1)                                                  # em vigor, lido antes de existir a data
    _contrato(con, 2, fim="2023-01-01")                                # vencido há muito
    _contrato(con, 3, fonte="pncp")                                    # do Estado, regravado pela coleta da Prefeitura
    _contrato(con, 4, orgao=EXERCITO, fonte="pncp")                    # federal: fora do escopo
    _contrato(con, 5, checado=0)                                       # nunca lido: vem primeiro
    r = asyncio.run(pncp.coletar_contratos_estado(con, so_aditivos=True, pausa=0))
    assert lidos[0] == 5 and sorted(lidos) == [1, 3, 5] and r["termos"] == 3
    assert con.execute("SELECT valor_global, num_aditivos FROM pcrj_contratos WHERE numero_controle_pncp LIKE '%000001/2026'").fetchone()[:] == (120, 1)
    lidos.clear()
    asyncio.run(pncp.coletar_contratos_estado(con, so_aditivos=True, pausa=0))
    assert lidos == []                                                 # lido hoje: só volta daqui a 30 dias
    con.execute("UPDATE pcrj_contratos SET aditivos_em=datetime('now','-31 days') WHERE numero_controle_pncp LIKE '%000003/2026'")
    asyncio.run(pncp.coletar_contratos_estado(con, so_aditivos=True, pausa=0))
    assert lidos == [3]


def test_termo_retificado_atualiza_o_valor(con, monkeypatch):
    ncp = _contrato(con, 1)
    for valor in (20.0, 5.0):
        pncp._gravar_termos(con, ncp, [{**pncp._parse_termo({"sequencialTermoContrato": 1}), "valor_acrescido": valor}])
    assert con.execute("SELECT valor_acrescido FROM contrato_aditivo").fetchone()[0] == 5.0


def test_janela_que_falhou_volta_ate_ser_lida(con, monkeypatch):
    monkeypatch.setattr(pncp, "_entes_estado", lambda c: [ESTADO])
    pedidas, falha = [], {"20260301"}

    async def fake(ini, fim, cnpj_orgao=None):
        pedidas.append(ini)
        return {"verificado": ini not in falha, "itens": []}
    monkeypatch.setattr(pncp, "coletar_contratos_pcrj", fake)

    def rodar(mes):
        pedidas.clear()
        return asyncio.run(pncp.coletar_contratos_estado(con, 2026, mes, 2026, mes, limite_termos=0, pausa=0))
    assert rodar(3)["janelas_incompletas"] == 1
    falha.clear()
    rodar(6)
    assert pedidas == ["20260601", "20260301"]
    rodar(6)
    assert pedidas == ["20260601"]


def test_feed_semanal_nao_desfaz_o_que_os_termos_disseram(con):
    com, sem = _contrato(con, 1, aditivos=2), _contrato(con, 2)
    con.execute("UPDATE pcrj_contratos SET valor_global=150 WHERE numero_controle_pncp=?", (com,))
    GC.gravar_contratos(con, [{"numero_controle_pncp": n, "objeto": "novo", "valor_global": 101, "num_aditivos": 0, "fonte": "pncp"} for n in (com, sem)])
    linhas = con.execute("SELECT valor_global, num_aditivos, fonte, objeto FROM pcrj_contratos ORDER BY numero_controle_pncp").fetchall()
    assert [tuple(r) for r in linhas] == [(150, 2, "pncp_estado", "novo"), (101, 0, "pncp_estado", "novo")]


# ── favorecidos de emenda ────────────────────────────────────────────────────
class _Portal:
    def __init__(self, docs):
        self.docs, self.detalhes, self.fora = docs, [], set()

    def get(self, cli, url, params=None):
        if "/emendas/documentos/" in url:
            return httpx.Response(200, json=self.docs if params["pagina"] == 1 else [])
        doc = url.rsplit("/", 1)[1]
        self.detalhes.append(doc)
        if doc in self.fora:
            return httpx.Response(500)
        fase = next(d["fase"] for d in self.docs if d["codigoDocumento"] == doc)
        return httpx.Response(200, json={"codigoFavorecido": "11.222.333/0001-81", "nomeFavorecido": "ONG", "fase": fase, "documento": doc, "valor": "10,00"})


def _emenda(con, codigo="E1", pago=100.0):
    con.execute("INSERT OR REPLACE INTO emendas (codigo, ano, autor_norm, tipo, empenhado, pago) VALUES (?,2024,'FULANO','Emenda Individual',100,?)", (codigo, pago))


def test_favorecido_completa_o_que_faltou_e_so_detalha_documento_novo(con, monkeypatch):
    portal = _Portal([{"fase": "Pagamento", "codigoDocumento": f"OB{i}"} for i in range(5)])
    monkeypatch.setattr(FAV, "_get", portal.get)
    portal.fora = {"OB1"}
    _emenda(con)
    rodar = lambda: FAV.coletar_favorecidos(con, chave="x", pausa=0, cap_docs=3)
    assert rodar()["devidas"] == 1 and portal.detalhes == ["OB0", "OB1", "OB2"]
    portal.detalhes, portal.fora = [], set()
    assert rodar()["devidas"] == 0 and portal.detalhes == ["OB1", "OB3", "OB4"]
    portal.detalhes = []
    assert rodar()["emendas"] == 0                                      # inteira e sem mudança: não volta
    con.execute("UPDATE emendas SET pago=110")
    portal.docs.append({"fase": "Pagamento", "codigoDocumento": "OB9"})
    assert rodar()["emendas"] == 1 and portal.detalhes == ["OB9"]       # pagou mais: só o documento novo
    assert con.execute("SELECT count(*) FROM emenda_favorecidos").fetchone()[0] == 6


def test_empenho_sai_quando_a_emenda_e_paga(con, monkeypatch):
    portal = _Portal([{"fase": "Empenho", "codigoDocumento": "NE1"}])
    monkeypatch.setattr(FAV, "_get", portal.get)
    _emenda(con, pago=0)
    FAV.coletar_favorecidos(con, chave="x", pausa=0)
    portal.docs.append({"fase": "Pagamento", "codigoDocumento": "OB1"})
    _emenda(con, pago=10.0)
    FAV.coletar_favorecidos(con, chave="x", pausa=0)
    assert [r[0] for r in con.execute("SELECT documento_ref FROM emenda_favorecidos")] == ["OB1"]


def _ob(con, emenda, doc, ob, valor, fase="Pagamento"):
    con.execute("INSERT INTO emenda_favorecidos (codigo_emenda, documento_favorecido, nome_favorecido, fase, documento_ref, valor) VALUES (?,?,?,?,?,?)",
                (emenda, doc, "ONG " + doc[:2], fase, ob, valor))


def test_a_mesma_ob_em_duas_emendas_conta_uma_vez(con, tmp_path):
    con.execute("INSERT INTO emendas (codigo, ano, autor_norm, tipo) VALUES ('A',2024,'FULANO','Emenda Individual'),('B',2024,'BANCADA RJ','Emenda de Bancada')")
    doc = "11222333000181"
    _ob(con, "A", doc, "OB1", 300_000.0)
    _ob(con, "B", doc, "OB1", 300_000.0)
    _ob(con, "A", doc, "OB2", 300_000.0)
    _ob(con, "A", "44555666000199", "NE1", 9_000_000.0, fase="Empenho")  # empenhado não é recebido
    con.commit()
    a = PE.d4_favorecido_fantasma(con, avaliar_cnpj=lambda c: {"score": 99, "sinais": []}, valor_minimo=100_000)
    assert [(x["evidencias"]["cnpj"], x["evidencias"]["total"]) for x in a] == [(doc, 600_000.0)] and "2 emenda(s)" in a[0]["descricao"]
    em = intel_md.emendas_do_favorecido(doc, db_path=tmp_path / "compliance.db")
    assert (em["total"], em["total_bancada"], [x["v"] for x in em["autores"]]) == (600_000.0, 300_000.0, [600_000.0, 300_000.0])


def test_d4_avalia_todos_e_diz_quantos_ficaram_sem_cadastro(con):
    for i in range(230):
        _ob(con, "A", f"{i:08d}000199", f"OB{i}", 1_000_000.0 + i)
    PE.d4_favorecido_fantasma(con, avaliar_cnpj=lambda c: None if c.startswith("00000000") else {"score": 0}, valor_minimo=1)
    assert PE.d4_favorecido_fantasma.cobertura == "229 de 230 favorecido(s) avaliados; 1 sem cadastro na base: INDISPONÍVEL, não limpo"


def test_d8_alcanca_o_credor_pequeno_e_usa_a_abertura_da_empresa(con):
    con.execute("CREATE TABLE receita_credor (cnpj TEXT PRIMARY KEY, abertura_empresa TEXT)")
    for i in range(80):
        doc = f"{i:08d}000199"
        con.execute("INSERT INTO pcrj_contratos (numero_controle_pncp, orgao_cnpj, orgao_nome, fornecedor_documento, fornecedor_nome, data_assinatura, "
                    "valor_global) VALUES (?,?,'MUNICIPIO DE RIO DE JANEIRO',?,'F','2026-03-01',?)", (f"{RIO}-2-{i:06d}/2026", RIO, doc, 9e6 - i))
        con.execute("INSERT INTO receita_credor VALUES (?,?)", (doc, "20260201" if i == 79 else "19900101"))
    a = pericia_gastos.d8_credor_recem_aberto(con, consulta_cnpj=lambda c: pytest.fail("não consulta quem está na base"))
    assert [x["evidencias"]["cnpj"] for x in a] == ["00000079000199"]
    assert pericia_gastos.d8_credor_recem_aberto.cobertura == "80 de 80 credor(es) com data de abertura"
