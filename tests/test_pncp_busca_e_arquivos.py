# -*- coding: utf-8 -*-
"""Busca filtrada no servidor, todas as páginas e «não baixei» separado de «não tem texto» (25/12/2026)."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import date
from types import SimpleNamespace

import pytest

from compliance_agent import radar
from compliance_agent.collectors import atas_julgamento as AJ
from compliance_agent.collectors import pncp
from compliance_agent.collectors import pncp_resultados as PR
from tools import sweep_integra_contratos_pcrj as SI


def _compra(n, unidade="133100", cnpj=pncp.CNPJ_ESTADO_RJ, objeto="obra"):
    return {"numeroControlePNCP": f"{cnpj}-1-{n:06d}/2026", "objetoCompra": objeto, "orgaoEntidade": {"cnpj": cnpj},
            "unidadeOrgao": {"codigoUnidade": unidade}}


@pytest.fixture()
def api(monkeypatch):
    chamadas, paginas = [], {}

    async def fake(endpoint, params, _info=None):
        chamadas.append((endpoint, params))
        lote = paginas.get(params["pagina"], [])
        return (None, "http") if lote is None else ({"data": lote, "totalPaginas": len(paginas)}, "ok")
    monkeypatch.setattr(pncp, "_get_consulta", fake)
    return SimpleNamespace(chamadas=chamadas, paginas=paginas)


def test_ug_do_estado_vira_unidade_no_servidor_e_le_todas_as_paginas(api):
    api.paginas.update({1: [_compra(1)], 2: [_compra(2, unidade="296100")], 3: [_compra(3)], 4: [_compra(4)], 5: [_compra(5)]})
    r = asyncio.run(pncp.buscar_contratacoes(abertos=True, orgao_cnpj="133100", max_paginas=1))
    assert [x["id_pncp"][-11:-5] for x in r] == ["000001", "000003", "000004", "000005"]     # a de outra UG não passa
    endpoint, p = api.chamadas[0]
    assert endpoint.endswith("/proposta") and "codigoModalidadeContratacao" not in p
    assert (p["cnpj"], p["codigoUnidadeAdministrativa"]) == (pncp.CNPJ_ESTADO_RJ, "133100")


def test_periodo_longo_e_partido_em_janelas_que_a_api_aceita(api):
    api.paginas[1] = []
    asyncio.run(pncp.buscar_contratacoes(modalidade=6, data_ini=date(2023, 1, 1), data_fim=date(2025, 6, 30)))
    assert [(p["dataInicial"], p["dataFinal"]) for _, p in api.chamadas] == [
        ("20230101", "20231231"), ("20240101", "20241230"), ("20241231", "20250630")]


def test_fonte_fora_do_ar_nao_e_lista_vazia(api):
    api.paginas[1] = None
    with pytest.raises(pncp.PncpIndisponivel):
        asyncio.run(pncp.buscar_contratacoes(abertos=True))
    api.paginas.update({1: [_compra(1)], 2: None})
    assert len(asyncio.run(pncp.buscar_contratacoes(abertos=True, max_paginas=None))) == 1


def test_radar_acha_o_alvo_fora_da_primeira_pagina_com_uma_consulta_por_ciclo(api, monkeypatch):
    api.paginas.update({1: [_compra(1)], 2: [_compra(2, objeto="Merenda escolar")]})
    monkeypatch.setattr(radar, "listar_watch", lambda: [{"alvo": "merenda", "tipo": "objeto"}, {"alvo": "obra", "tipo": "nome"}])
    lidos = []

    async def docs(ref, max_arquivos=0):
        lidos.append(ref[-11:-5])
        return []
    monkeypatch.setattr(pncp, "baixar_documentos", docs)
    asyncio.run(radar.ciclo(avisar=False))
    assert lidos == ["000002", "000001"] and len(api.chamadas) == 2


# ── arquivos ─────────────────────────────────────────────────────────────────
def _rede(monkeypatch, respostas):
    async def meta(rota, params):
        return [{"titulo": u, "url": u} for u in respostas]

    async def baixa(url, *a, **k):
        r = respostas[url]
        if r is None:
            raise pncp.requests.ConnectionError("caiu")
        return SimpleNamespace(status_code=r[0], content=r[1])
    monkeypatch.setattr(pncp, "_get_pncp", meta)
    monkeypatch.setattr(pncp.rede_segura, "obter_async", baixa)
    monkeypatch.setattr(pncp, "_extrair_texto", lambda nome, blob: blob.decode())


def test_falha_de_rede_e_diferente_de_arquivo_retirado_e_de_pdf_sem_texto(monkeypatch):
    _rede(monkeypatch, {"a": (200, b"texto"), "b": None, "c": (503, b""), "d": (404, b""), "e": (200, b" ")})
    r = asyncio.run(pncp.baixar_arquivos_contrato("42498733000148", "2026", "1"))
    assert {x["titulo"]: x["falhou"] for x in r} == {"a": False, "b": True, "c": True, "d": False, "e": False}


def test_download_que_falhou_nao_vira_contrato_digitalizado(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.execute(SI.DDL)
    con.execute("CREATE TABLE pcrj_contratos (numero_controle_pncp, fornecedor_nome, valor_global, orgao_cnpj)")
    n = "42498733000148-2-000001/2026"
    con.execute("INSERT INTO pcrj_contratos VALUES (?,'F',5,?)", (n, SI.CNPJ_MUNICIPIO))
    _rede(monkeypatch, {"a": None})
    asyncio.run(SI._uma(con, n, "F", 5))
    assert con.execute("SELECT estado FROM contrato_integra").fetchone() == ("ERRO_REDE",)
    con.execute("UPDATE contrato_integra SET estado='PDF_IMAGEM', coletado_em='2026-12-01'")    # os gravados antes do conserto
    assert [r[0] for r in SI._pendentes(con, 9)] == [n]
    _rede(monkeypatch, {"a": (200, b" ")})
    asyncio.run(SI._uma(con, n, "F", 5))
    con.execute("UPDATE contrato_integra SET coletado_em='2026-12-27'")
    assert con.execute("SELECT estado FROM contrato_integra").fetchone() == ("PDF_IMAGEM",) and SI._pendentes(con, 9) == []


def test_ata_que_falhou_nao_some_atras_da_que_foi_gravada():
    assert AJ._motivo_do_certame(["ata_gravada", "download_falhou"]) == "download_falhou"
    assert AJ._motivo_do_certame(["sem_perdedora", "ata_gravada"]) == "ata_gravada"


def test_compra_que_so_o_contrato_conhece_entra_na_fila(tmp_path):
    con = sqlite3.connect(tmp_path / "c.db")
    PR.init_schema(con)
    con.execute("CREATE TABLE pcrj_licitacoes (numero_controle_pncp, valor_estimado)")
    con.execute("CREATE TABLE pcrj_contratos (numero_compra, valor_global)")
    con.executemany("INSERT INTO pcrj_contratos VALUES (?,?)", [("42498600000171-1-000009/2025", 9.0), ("00394452000103-1-000001/2025", 99.0), (None, 1.0)])
    assert PR.certames_a_reler(con) == ["42498600000171-1-000009/2025"]


def test_contratos_do_fornecedor_saem_da_base_da_casa(tmp_path, monkeypatch):
    import sqlite3
    from datetime import date

    from compliance_agent.collectors import pncp as P
    from compliance_agent.editais import db as EDB
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE pcrj_contratos (numero_controle_pncp, orgao_nome, unidade, fornecedor_documento, fornecedor_nome, tipo, "
                "objeto, valor_inicial, valor_global, data_assinatura, vigencia_ini, vigencia_fim, num_aditivos, coletado_em)")
    for n, doc, quando in (("a", "1" * 14, "2026-03-01"), ("b", "2" * 14, "2026-03-01"), ("c", "1" * 14, "2020-01-01")):
        con.execute("INSERT INTO pcrj_contratos (numero_controle_pncp, fornecedor_documento, data_assinatura) VALUES (?,?,?)", (n, doc, quando))
    con.commit()
    con.close()
    original = EDB.conectar_ro
    monkeypatch.setattr(EDB, "conectar_ro", lambda *_: original(str(db)))
    r = asyncio.run(P.buscar_contratos_fornecedor("1" * 14, date(2026, 1, 1), date(2026, 12, 31)))
    assert [x["numero_controle_pncp"] for x in r] == ["a"]


def test_anexo_depois_do_teto_de_letras_nao_e_baixado(monkeypatch):
    """26/12/2026: com as 400 mil letras já preenchidas, os anexos seguintes eram baixados e abertos para guardar 0 letra; o
    coletor de editais passava de 1 GB e era morto."""
    _rede(monkeypatch, {"a": (200, b"%PDF"), "b": (200, b"%PDF")})
    abertos = []
    monkeypatch.setattr(pncp, "_extrair_texto", lambda nome, blob: abertos.append(nome) or "x" * 50)
    docs = asyncio.run(pncp._ler_arquivos([{"titulo": n, "url": n} for n in "ab"], 5, 40))
    assert abertos == ["a"] and [(d["n_chars"], d.get("fora_do_teto", False)) for d in docs] == [(40, False), (0, True)]
