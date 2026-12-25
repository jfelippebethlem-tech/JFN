# -*- coding: utf-8 -*-
"""Itens do PNCP: a compra inteira, e a compra CERTA (25/12/2026).

Sem `tamanhoPagina` a API devolve 10 itens e não avisa. Medido: compra 00091652000189-1-000048/2025 tem 68 itens e a
base guardava 10. E o dossiê do contrato mandava o sequencial do CONTRATO (`-2-`) à rota de compras: o contrato das
barcas (42498600000171-2-000022/2025, material pedagógico) aparecia com itens de vale-transporte.
"""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

from compliance_agent.collectors import pncp
from compliance_agent.collectors import pncp_resultados as P
from compliance_agent.collectors.pncp import PncpIndisponivel
from compliance_agent.contratos import dossie
from compliance_agent.editais import corpus

COMPRA, CONTRATO = "42498600000171-1-000048/2025", "42498600000171-2-000022/2025"


class _Resp:
    def __init__(self, status, corpo=None):
        self.status_code, self._corpo, self.headers = status, corpo, {}

    def json(self):
        return self._corpo


class _Api:
    """Imita a API: página padrão de 10; `teto` = maior página que o servidor aceita. Conta as chamadas."""
    def __init__(self, n=68, teto=5000, status=200, sem_resultado=(), andamento=()):
        self.n, self.teto, self.status, self.urls = n, teto, status, []
        self.sem_resultado, self.andamento = set(sem_resultado), set(andamento)

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, params=None, headers=None):
        self.urls.append(url)
        if self.status != 200:
            return _Resp(self.status)
        if url.endswith("/resultados"):
            return _Resp(200, [{"niFornecedor": "11222333000144", "nomeRazaoSocialFornecedor": "EMPRESA",
                                "ordemClassificacaoSrp": 1, "valorTotalHomologado": 10.0, "valorUnitarioHomologado": 1.0}])
        p = params or {}
        tam = min(int(p.get("tamanhoPagina", 10)), self.teto)
        ini = (int(p.get("pagina", 1)) - 1) * tam
        nums = range(1, self.n + 1)[ini:ini + tam]
        if not nums:
            return _Resp(204)
        return _Resp(200, [{"numeroItem": k, "descricao": f"item {k}", "materialOuServico": "M", "unidadeMedida": "UN",
                            "situacaoCompraItem": 1 if k in self.andamento else 2,
                            "temResultado": k not in self.sem_resultado} for k in nums])


def _con():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    P.init_schema(con)
    return con


def _tabelas_pcrj(con):
    con.execute("create table pcrj_licitacoes (numero_controle_pncp, valor_estimado, orgao_nome, modalidade, objeto)")
    if "unidade" not in {x[1] for x in con.execute("pragma table_info(pcrj_contratos)")}:
        con.execute("create table pcrj_contratos (numero_compra, valor_global, orgao_nome, unidade, objeto)")


CT = {"numeroControlePNCP": COMPRA, "orgaoEntidade": {"cnpj": "42498600000171", "razaoSocial": "ESTADO DO RIO DE JANEIRO"},
      "unidadeOrgao": {"ufSigla": "RJ"}, "modalidadeId": 6, "objetoCompra": "objeto", "dataPublicacaoPncp": "2025-02-01"}


@pytest.mark.parametrize("teto", [5000, 50, 10])
def test_le_todos_os_itens_mesmo_se_a_api_encolher_a_pagina(teto):
    itens = asyncio.run(P._consulta_itens(_Api(68, teto), "42498600000171", "2025", 48))
    assert [i["numeroItem"] for i in itens] == list(range(1, 69))


def test_os_tres_leitores_trazem_a_compra_inteira(monkeypatch):
    monkeypatch.setattr(pncp.httpx, "AsyncClient", _Api(68))
    assert len(asyncio.run(pncp.buscar_itens(COMPRA))) == 68
    assert len(asyncio.run(corpus._itens_crus(COMPRA))) == 68


def test_api_que_ignora_a_pagina_nao_vira_laco_infinito():
    class _Surda(_Api):
        async def get(self, url, params=None, headers=None):
            return await super().get(url, {"tamanhoPagina": 10, "pagina": 1}, headers)
    assert len(asyncio.run(P._consulta_itens(_Surda(68), "42498600000171", "2025", 48))) == 10


def test_fonte_fora_do_ar_nao_vira_compra_sem_itens(monkeypatch):
    monkeypatch.setattr(pncp.httpx, "AsyncClient", _Api(status=503))
    with pytest.raises(PncpIndisponivel):
        asyncio.run(corpus._itens_crus(COMPRA))
    with pytest.raises(PncpIndisponivel):
        asyncio.run(pncp.buscar_itens(COMPRA))


def test_numero_de_contrato_nao_vai_para_a_rota_de_compras(monkeypatch):
    api = _Api(3)
    monkeypatch.setattr(pncp.httpx, "AsyncClient", api)
    with pytest.raises(ValueError):
        asyncio.run(pncp.buscar_itens(CONTRATO))
    assert api.urls == []


def test_dossie_do_contrato_le_os_itens_da_compra_de_origem(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("""
        create table pcrj_contratos (numero_controle_pncp, ano, orgao_cnpj, orgao_nome, fornecedor_documento, fornecedor_nome,
          tipo, objeto, valor_inicial, valor_global, data_assinatura, vigencia_ini, vigencia_fim, num_aditivos, numero_compra);
        create table contrato_aditivo (numero_controle_pncp, sequencial_termo, numero_termo, objeto, valor_acrescido, valor_global,
          prazo_aditado_dias, vigencia_fim, qualif_acrescimo, qualif_vigencia, fundamento_legal);""")
    con.execute("insert into pcrj_contratos (numero_controle_pncp, numero_compra) values (?,?)", (CONTRATO, COMPRA))
    con.execute("insert into pcrj_contratos (numero_controle_pncp) values ('42498600000171-2-000023/2025')")
    pedidos = []
    d = dossie.montar_dossie(con, CONTRATO, com_rede=False, itens_fn=lambda nc: pedidos.append(nc) or [{"numero": 1}])
    assert pedidos == [COMPRA] and d["itens"] == [{"numero": 1}] and d["proveniencia"]["itens"] == f"PNCP itens da compra {COMPRA}"
    # sem compra de origem gravada: INDISPONÍVEL dito, e nada pedido à API
    d = dossie.montar_dossie(con, "42498600000171-2-000023/2025", com_rede=False, itens_fn=pedidos.append)
    assert len(pedidos) == 1 and d["itens"] == [] and d["proveniencia"]["itens"].startswith("INDISPONÍVEL")

    def fora(_nc):
        raise PncpIndisponivel("503")
    d = dossie.montar_dossie(con, CONTRATO, com_rede=False, itens_fn=fora)
    assert d["itens"] == [] and d["proveniencia"]["itens"].startswith("INDISPONÍVEL")


def test_certame_grava_todos_os_vencedores_e_so_pergunta_o_que_tem_resultado():
    con, api, tot = _con(), _Api(30, sem_resultado={29, 30}, andamento={30}), {"certames": 0, "itens_com_resultado": 0}
    assert asyncio.run(P._gravar_certame(con, api, CT, tot)) == 28
    assert sum(u.endswith("/resultados") for u in api.urls) == 28          # os 2 sem resultado não gastam chamada
    r = con.execute("select n_itens, n_com_resultado, n_em_andamento from pncp_certame_itens").fetchone()
    assert tuple(r) == (30, 28, 1)


def test_certame_lido_pela_metade_nao_fica_marcado_como_lido():
    class _Falha(_Api):
        async def get(self, url, params=None, headers=None):
            if url.endswith("/itens/7/resultados"):
                return _Resp(503)
            return await super().get(url, params, headers)
    con, tot = _con(), {"certames": 0, "itens_com_resultado": 0}
    assert asyncio.run(P._gravar_certame(con, _Falha(12), CT, tot)) == 11
    assert con.execute("select count(*) from pncp_certame_itens").fetchone()[0] == 0


def test_releitura_pega_o_cortado_e_o_que_estava_em_andamento(monkeypatch):
    con = _con()
    _tabelas_pcrj(con)
    lido, velho, federal = "42498733000148-1-000001/2025", "42498733000148-1-000002/2025", "00394502000144-1-000003/2025"
    vazio = "42498733000148-1-000004/2025"
    con.execute("insert into pcrj_licitacoes (numero_controle_pncp, valor_estimado) values (?, 1)", (vazio,))
    con.execute("insert into pncp_resultado (certame, item, fornecedor_cnpj) values (?,1,'1')", (vazio,))
    con.execute("insert into pncp_certame_itens values (?, 0, 0, 0, datetime('now','-40 days'))", (vazio,))
    for nc in (COMPRA, lido, velho, federal):
        con.execute("insert into pcrj_licitacoes (numero_controle_pncp, valor_estimado) values (?, 1)", (nc,))
        con.execute("insert into pncp_resultado (certame, orgao_cnpj, item, fornecedor_cnpj, uf, objeto) values (?,?,1,'1','RJ','o')", (nc, nc[:14]))
    con.execute("insert into pncp_certame_itens values (?, 5, 5, 0, datetime('now'))", (lido,))
    con.execute("insert into pncp_certame_itens values (?, 5, 1, 4, datetime('now','-40 days'))", (velho,))
    assert set(P.certames_a_reler(con)) == {COMPRA, velho, vazio}                 # o federal está fora do escopo
    monkeypatch.setattr(P.httpx, "AsyncClient", _Api(30))
    r = asyncio.run(P.reler_itens(con, pausa=0))
    assert r["certames"] == 3 and r["faltam"] == 0
    # o cadastro do certame já estava na base: continua o mesmo nas linhas novas
    assert con.execute("select count(*), min(uf), min(objeto) from pncp_resultado where certame=? and item>1", (COMPRA,)).fetchone()[:] == (29, "RJ", "o")


def test_consulta_fora_do_ar_nao_para_a_releitura(monkeypatch):
    """25/12/2026: 503/429 na API de consulta. Quem não tem vencedor é marcado como lido sem ela; quem tem e não está na
    base fica pendente; depois de 5 falhas seguidas ela deixa de ser chamada."""
    class _ConsultaCaida(_Api):
        async def get(self, url, params=None, headers=None):
            if "/consulta/" in url:
                self.urls.append(url)
                return _Resp(503)
            self.sem_resultado = {1, 2, 3} if "/99/" in url else set()
            return await super().get(url, params, headers)
    con, api = _con(), _ConsultaCaida(3)
    _tabelas_pcrj(con)
    con.executemany("insert into pcrj_licitacoes (numero_controle_pncp, valor_estimado) values (?, ?)",
                    [(f"42498600000171-1-0000{k:02d}/2025", 100 - k) for k in (*range(1, 10), 99)])
    monkeypatch.setattr(P.httpx, "AsyncClient", api)
    r = asyncio.run(P.reler_itens(con, pausa=0))
    assert r["sem_vencedor"] == 1 and r["cadastro_indisponivel"] == 9 and r["faltam"] == 9
    assert sum("/consulta/" in u for u in api.urls) == 5


def test_cadastro_sai_da_base_da_prefeitura_sem_a_rota_que_recusa(monkeypatch):
    """25/12/2026: 12.545 certames com itens lidos e jogados fora — a rota de cadastro aceita ~9 chamadas por minuto."""
    class _ComData(_Api):
        async def get(self, url, params=None, headers=None):
            r = await super().get(url, params, headers)
            if url.endswith("/itens") and r.json():
                for i, it in enumerate(r.json()):
                    it["dataInclusao"] = f"2024-05-{10 + i}T08:00:00"
            return r
    lic, ctr = "42498733000148-1-000007/2024", "42498733000148-1-000008/2024"
    con, api = _con(), _ComData(2)
    _tabelas_pcrj(con)
    con.execute("insert into pcrj_licitacoes values (?, 5, 'MUNICIPIO', 'Dispensa', 'gaze')", (lic,))
    con.execute("insert into pcrj_contratos (numero_compra, valor_global, orgao_nome, unidade, objeto) values (?, 5, 'MUNICIPIO', 'SMS', 'luva')", (ctr,))
    monkeypatch.setattr(P.httpx, "AsyncClient", api)
    r = asyncio.run(P.reler_itens(con, pausa=0))
    assert r["faltam"] == 0 and not any("/consulta/" in u for u in api.urls)
    linhas = con.execute("select distinct certame, orgao_cnpj, modalidade, objeto, data_pub, unidade_nome, uf from pncp_resultado order by 1").fetchall()
    assert [tuple(x) for x in linhas] == [(lic, lic[:14], 8, "gaze", "2024-05-10", None, "RJ"),
                                          (ctr, ctr[:14], None, "luva", "2024-05-10", "SMS", "RJ")]
