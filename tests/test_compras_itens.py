# -*- coding: utf-8 -*-
"""Especificação do item no Compras.gov.br: ausência é registrada, falha de rede não."""
import sqlite3

from compliance_agent.collectors import compras_itens as CI


def _con():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE pncp_resultado (certame, item, ordem_classificacao, valor_unitario, data_pub, "
                "unidade_codigo, orgao_cnpj)")
    con.executemany("INSERT INTO pncp_resultado VALUES (?,1,1,10,?,?,?)", [
        ("A", "2025-03-01", "986001", "1"), ("B", "2025-02-01", "986001", "1"), ("C", "2025-01-01", "294200", "42498733000148"), ("ESTADO", "2025-01-01", "080002", "42498600000171"),
        ("PORTAL", "2025-01-01", "1", "1"), ("NOVA", "2999-01-01", "986001", "1")])
    return con


def test_ausente_fica_marcado_e_falha_volta_na_proxima():
    con = _con()
    assert CI.pendentes(_criada(con), 10) == ["C", "A", "B"]          # Prefeitura primeiro; Estado, portal próprio e recente fora
    r = {"A": [{"numeroItemPncp": 1, "codItemCatalogo": 602307, "materialOuServico": "M",
                "descricaodetalhada": "PNEU  225/45 ARO 17"}], "B": [], "C": None}
    tot = CI.coletar(con, buscar=r.get)
    assert (tot["itens"], tot["ausentes"], tot["sem_resposta"]) == (1, 1, 1)
    assert con.execute("SELECT cod_catalogo, detalhe FROM pncp_item_detalhe WHERE certame='A'").fetchone() == (
        "602307", "PNEU 225/45 ARO 17")
    assert CI.pendentes(con, 10) == ["C"]


def _criada(con):
    CI.init_schema(con)
    return con


def test_fonte_fora_do_ar_para_e_nao_grava(monkeypatch):
    monkeypatch.setattr(CI, "FALHAS_SEGUIDAS", 2)
    con = _con()
    tot = CI.coletar(con, buscar=lambda ce: None)
    assert "INDISPONÍVEL" in tot["parou"] and tot["pedidas"] == 2
    assert con.execute("SELECT COUNT(*) FROM pncp_item_detalhe").fetchone()[0] == 0


def test_banco_ocupado_guarda_o_lote_para_o_proximo(monkeypatch):
    """22/12/2026: `database is locked` no meio da coleta derrubou a rodada e jogou fora o lote já baixado."""
    class Con:
        falhas, gravados = 1, []

        def executescript(self, *_a): pass

        def execute(self, *_a): return self

        def commit(self): pass

        def rollback(self): pass

        def executemany(self, _s, linhas):
            if Con.falhas:
                Con.falhas -= 1
                raise sqlite3.OperationalError("database is locked")
            Con.gravados += linhas
    monkeypatch.setattr(CI, "LOTE", 1)
    monkeypatch.setattr(CI, "init_schema", lambda _c: None)
    monkeypatch.setattr(CI, "pendentes", lambda _c, _n: ["a", "b"])
    CI.coletar(Con(), 2, buscar=lambda _ce: [{"numeroItemPncp": 1}])
    assert [x[0] for x in Con.gravados] == ["a", "b"]
