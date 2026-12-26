"""26/12/2026: edital com mais arquivos que o limite, PDF que estoura a memória e fila dos cortados."""
import asyncio
import sqlite3

import pymupdf

from compliance_agent.collectors import pdf_isolado, pncp
from compliance_agent.editais import corpus


def _pdf() -> bytes:
    with pymupdf.open() as d:
        for k in (1, 2):
            d.new_page().insert_text((50, 72), f"folha {k}")
        return d.tobytes()


def test_arquivo_alem_do_limite_sai_declarado_e_a_declaracao_e_a_ultima(monkeypatch):
    arqs = [{"titulo": "declaracao.pdf", "url": "u"}] + [{"titulo": f"edital {i}", "url": "u"} for i in range(corpus.MAX_ARQUIVOS)]

    async def meta(*a, **k):
        return arqs

    async def ler(lista, n, teto):
        return [{"titulo": a["titulo"], "texto": "teor", "falhou": False} for a in lista[:n]]

    async def itens(_):
        return []
    monkeypatch.setattr(pncp, "_get_pncp", meta)
    monkeypatch.setattr(pncp, "_ler_arquivos", ler)
    monkeypatch.setattr(corpus, "_itens_crus", itens)
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("create table pcrj_licitacoes (numero_controle_pncp, ano, orgao_cnpj, objeto, valor_estimado)")
    con.execute("create table edital_documento (numero_controle_pncp primary key, ano, orgao_cnpj, objeto, material_servico, valor_estimado, "
                "texto, itens_json, documento_disponivel, coletado_em)")
    asyncio.run(corpus.coletar_um(con, "42498600000171-1-000001/2026"))
    t = con.execute("select texto from edital_documento").fetchone()[0]
    assert f"EDITAL PARCIAL: 1 de {corpus.MAX_ARQUIVOS + 1} arquivos" in t and "declaracao.pdf" in t


def test_pdf_pesado_e_lido_a_parte_e_estouro_nao_vira_texto_vazio(monkeypatch):
    b = _pdf()
    assert [p.strip() for p in pdf_isolado.paginas(b)] == ["folha 1", "folha 2"]
    assert pdf_isolado.paginas(b, memoria=30 * 1024 * 1024) is None
    monkeypatch.setattr(pdf_isolado, "PESADO_BYTES", 10)
    assert "folha 2" in pncp._texto_de_pdf(b)
    monkeypatch.setattr(pdf_isolado, "paginas", lambda blob: None)
    assert "ARQUIVO NÃO LIDO" in pncp._texto_de_pdf(b)


def test_fila_dos_cortados_por_valor():
    con = sqlite3.connect(":memory:")
    con.execute("create table edital_documento (numero_controle_pncp, texto, valor_estimado)")
    con.executemany("insert into edital_documento values (?,?,?)", [("a", "x" * 400000, 1), ("b", "x" * 400001, 9), ("c", "x" * 400000, 5)])
    assert corpus.cortados(con) == ["c", "a"] and corpus.cortados(con, 1) == ["c"]
