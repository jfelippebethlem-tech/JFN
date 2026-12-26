# -*- coding: utf-8 -*-
"""T2 — corpus de editais (parte offline)."""
import asyncio

from compliance_agent.editais import corpus


def test_material_servico_predominante():
    itens = [{"materialOuServico": "M"}, {"materialOuServico": "M"}, {"materialOuServico": "S"}]
    assert corpus._material_predominante(itens) == "M"
    assert corpus._material_predominante([]) is None


def _base(monkeypatch):
    import sqlite3

    from compliance_agent import esfera_orgao
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("create table pcrj_licitacoes (numero_controle_pncp, modalidade, objeto, valor_estimado)")
    con.execute("create table edital_documento (numero_controle_pncp, texto, valor_estimado, coletado_em)")
    con.executemany("insert into pcrj_licitacoes values (?,?,?,?)", [
        ("42498600000171-1-000001/2026", "Pregão - Eletrônico", "a", 10), ("42498600000171-1-000002/2026", "Concorrência - Eletrônica", "b", 900),
        ("42498600000171-1-000003/2026", "Dispensa", "c", 9999), ("00394502000144-1-000004/2026", "Pregão - Eletrônico", "Marinha", 9999),
        ("42498600000171-1-000005/2026", "Pregão - Eletrônico", "já lido", 9999)])
    con.execute("insert into edital_documento values ('42498600000171-1-000005/2026', 'x', 1, '2026-12-26')")
    monkeypatch.setattr(esfera_orgao, "no_rj", lambda cnpj="", nome="": cnpj.startswith("42498600"))
    return con


def test_pendentes_so_rj_com_disputa_do_maior_valor_para_o_menor(monkeypatch):
    con = _base(monkeypatch)
    assert corpus.pendentes(con) == ["42498600000171-1-000002/2026", "42498600000171-1-000001/2026"]
    assert corpus.pendentes(con, 1) == ["42498600000171-1-000002/2026"]


def test_coleta_extrai_clausula_calcula_indice_e_nao_abre_caso(monkeypatch):

    from compliance_agent.editais import clausulas, indice_certame
    con, casos, confianca = _base(monkeypatch), [], [0.4]

    async def um(c, nc):
        if nc.endswith("000001/2026"):
            raise ValueError("fonte fora")
        c.execute("insert into edital_documento values (?, 'texto', 900, '2026-12-26')", (nc,))
        return {"documento_disponivel": 1}
    monkeypatch.setattr(corpus, "coletar_um", um)
    monkeypatch.setattr(clausulas, "extrair_clausulas", lambda t, v: [{}, {}])
    monkeypatch.setattr(clausulas, "gravar", lambda c, nc, cs: len(cs))
    monkeypatch.setattr(indice_certame, "calcular", lambda nc: {"confianca": confianca[0]})
    monkeypatch.setattr(indice_certame, "calcular_e_persistir",
                        lambda nc, gravar_caso=True: casos.append((nc, gravar_caso)) or {"faixa": "ALTO"})
    r = asyncio.run(corpus.coletar_corpus(con, pausa=0))
    assert casos == [("42498600000171-1-000002/2026", False)]
    assert (r["com_documento"], r["clausulas"], r["indice_alto"], r["falhas"], r["faltam"]) == (1, 2, 1, 1, 1)
    con.execute("delete from edital_documento where texto='texto'")
    casos.clear()
    confianca[0] = 0.0                                                               # sem dado não vira «BAIXO»
    assert asyncio.run(corpus.coletar_corpus(con, pausa=0))["indice_alto"] == 0 and casos == []


def test_edital_lido_pela_metade_volta_a_fila(monkeypatch):
    con = _base(monkeypatch)
    con.execute("update edital_documento set coletado_em='2026-07-11'")
    assert corpus.pendentes(con)[0] == "42498600000171-1-000005/2026"


def test_termo_de_referencia_e_prova_de_conceito_antes_das_declaracoes():
    nomes = ["Anexo_XI_Declaracao_Reserva_de_Cargos", "Anexo_IV_Minuta_de_Contrato.pdf", "Anexo_I_C_Roteiro_de_Prova_de_Conceito.pdf",
             "Anexo_VII_Documentação_Exigida_para_Habilitação", "Anexo_I_Termo_de_Referência.pdf", "Edital_de_Licitacao.pdf", "sem nome"]
    ordem = [n for n in sorted(nomes, key=lambda n: corpus.peso_do_arquivo({"titulo": n}))]
    assert ordem[:4] == [nomes[5], nomes[4], nomes[2], nomes[3]] and set(ordem[-2:]) == set(nomes[:2])


def test_fonte_fora_do_ar_nao_vira_edital_sem_documento(monkeypatch):

    import pytest

    from compliance_agent.collectors import pncp

    async def nada(*a, **k):
        return None
    monkeypatch.setattr(pncp, "_get_pncp", nada)
    assert asyncio.run(pncp.baixar_documentos("42498600000171-1-000001/2026")) == []
    with pytest.raises(pncp.PncpIndisponivel):
        asyncio.run(pncp.baixar_documentos("42498600000171-1-000001/2026", exigir=True))


def test_pdf_do_pncp_e_lido_depois_da_pagina_12():
    import pymupdf

    from compliance_agent.collectors import pncp
    d = pymupdf.open()
    for i in range(20):
        d.new_page().insert_text((50, 72), f"pagina {i + 1} atestado")
    b = d.tobytes()
    assert "pagina 20 atestado" in pncp._texto_de_pdf(b)
    cheio = pncp._texto_de_pdf(b)
    assert pncp._cortar(cheio, None, b) == (cheio, {}) == pncp._cortar(cheio, len(cheio), b)
    t, reg = pncp._cortar(cheio, 100, b)
    assert reg["paginas"] == 20 and reg["paginas_fora"] == 20 - cheio[:100].count("atestado") and reg["letras_fora"] == len(cheio) - 100
    assert "pagina 20" not in t and f"TEXTO PARCIAL: {reg['paginas_fora']} de 20 páginas" in t


def test_edital_maior_que_400_mil_letras_e_guardado_inteiro(monkeypatch):
    import inspect

    from compliance_agent.collectors import pncp
    from compliance_agent.editais import corpus

    async def arquivos(*a, **k):
        return [{"titulo": "edital.pdf", "url": "u"}, {"titulo": "tr.pdf", "url": "v"}]

    async def rede(url, *a, **k):
        return type("R", (), {"content": b"%PDF", "status_code": 200})()
    monkeypatch.setattr(pncp, "_get_pncp", arquivos)
    monkeypatch.setattr(pncp.rede_segura, "obter_async", rede)
    monkeypatch.setattr(pncp, "_extrair_texto", lambda n, b: "x" * 450_000 + " FIM")
    assert ", None, ordem=" in inspect.getsource(corpus.coletar_um)
    d = asyncio.run(pncp.baixar_documentos("42498600000171-1-000001/2026", corpus.MAX_ARQUIVOS, None))
    assert [x["n_chars"] for x in d] == [450_004, 450_004] and all(x["texto"].endswith(" FIM") for x in d)
