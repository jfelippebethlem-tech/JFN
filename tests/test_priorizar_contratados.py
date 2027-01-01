# -*- coding: utf-8 -*-
"""28/12/2026: a leitura de fatos começa pelo que foi pago a quem o Estado contrata, não por folha, dívida e repasse."""
import pytest

from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import priorizar_couto_pericia as P


@pytest.mark.parametrize("nome", ["HYDRA ENGENHARIA E SANEAMENTO LTDA", "CONSORCIO APOIO TECNICO DIRRAM", "BARCAS RIO",
                                  "UNIAO NORTE FLUMINENSE ENG. E COMERCIO", "Instituto Bras.de Adm.publ.e Apoio Univ.do Rj"])
def test_empresa_entidade_e_consorcio_contam(nome):
    assert P.tem_contrato_a_fiscalizar(nome)


@pytest.mark.parametrize("nome", ["FOLHA DE PAGAMENTOS", "Fundo Municipal De Saude De Mage", "FUNDO MUN.DE SAUDE DE BOM JESUS", "S.C.P. - 12.1.157",
                                  "EC 37 PRECATÓRIOS", "DRA SERRANA II", "MINISTÉRIO DA FAZENDA", "UERJ-AC/BOLSISTAS", "", None])
def test_folha_divida_e_orgao_nao_contam(nome):
    assert not P.tem_contrato_a_fiscalizar(nome)


def test_faixas():
    assert [P.faixa_fatos(v) for v in (60e6, 1e6, 999_999.99, 0)] == [12, 17, None, None]


@precisa_pg
def test_adianta_so_fatos_e_nunca_atrasa(con):
    for tipo, proc, prio in (("fatos", "A", 44), ("fatos", "URGENTE", 1), ("fatos", "FOLHA", 20), ("periciar", "A", 36)):
        fila.enfileirar(con, tipo, f"{tipo}:{proc}", {"processo": proc}, prioridade=prio)
    assert P.adiantar_fatos(con, {"A": 30e6, "URGENTE": 90e6}, lambda p: p) == 1
    assert dict(con.execute("SELECT chave, prioridade FROM jobs").fetchall()) == {
        "fatos:A": 13, "fatos:URGENTE": 1, "fatos:FOLHA": 20, "periciar:A": 36}
    assert P.adiantar_fatos(con, {"A": 30e6}, lambda p: p) == 0


@precisa_pg
def test_o_texto_que_falta_sobe_junto(con):
    fila.enfileirar(con, "fatos", "fatos:A", {"processo": "A"}, prioridade=13)
    fila.enfileirar(con, "fatos", "fatos:B", {"processo": "B"}, prioridade=45)
    for proc, n in (("A", 3), ("B", 2)):
        for i in range(n):
            fila.enfileirar(con, "texto", f"texto:{proc}:{i}", {"processo": proc}, prioridade=59)
    fila.enfileirar(con, "arquivar", "arquivar:A", {"processo": "A"}, prioridade=59)
    assert P.adiantar_o_que_falta(con) == 3
    assert sorted(con.execute("SELECT chave, prioridade FROM jobs WHERE tipo <> 'fatos'").fetchall()) == [
        ("arquivar:A", 59), ("texto:A:0", 28), ("texto:A:1", 28), ("texto:A:2", 28), ("texto:B:0", 59), ("texto:B:1", 59)]
    assert P.adiantar_o_que_falta(con) == 0


@precisa_pg
def test_o_que_falta_conta_as_paginas_do_ocr(con):
    for p, n in (("UMA", 1), ("MUITAS", 300), ("DEMAIS", 5000)):
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=13)
        fila.enfileirar(con, "ocr", f"ocr:{p}", {"processo": p, "paginas_ocr": n}, prioridade=55)
    assert P.adiantar_o_que_falta(con) == 2
    assert dict(con.execute("SELECT chave, prioridade FROM jobs WHERE tipo = 'ocr'").fetchall()) == {
        "ocr:UMA": 28, "ocr:MUITAS": 32, "ocr:DEMAIS": 55}
