# -*- coding: utf-8 -*-
"""Aposentado que a folha chama de «EFETIVO» não vira impedimento do art. 9º (caso ENEX × DER, 24/12/2026)."""
import sqlite3

import pytest

from compliance_agent.detectores.c8_servidor_socio import C8ServidorSocio
from compliance_agent.inatividade import aposentado_desde


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.executescript("CREATE TABLE publicacoes_doerj(id INTEGER PRIMARY KEY, data_publicacao TEXT, texto TEXT);"
                    "CREATE VIRTUAL TABLE fts_doerj USING fts5(texto);"
                    "CREATE TABLE registros_folha(matricula TEXT, vinculo TEXT);")
    return c


def _pub(c, data, texto):
    i = c.execute("INSERT INTO publicacoes_doerj(data_publicacao, texto) VALUES (?,?)", (data, texto)).lastrowid
    c.execute("INSERT INTO fts_doerj(rowid, texto) VALUES (?,?)", (i, texto))


LISTA = "estabeleceu que o segurado inativo ou pensionista que não comparecer terá o pagamento suspenso. BELTRANA(11111111);FULANO DE\nTAL(28354451);"


def test_lista_do_rioprevidencia_prova_mas_pensionista_nao(con):
    _pub(con, "2022-02-10", LISTA)
    assert aposentado_desde(con, "28354451-1", vinculo="EFETIVO")["desde"] == "2022-02-10"
    con.execute("INSERT INTO registros_folha VALUES ('28354451-2', 'PENSÃO')")
    assert aposentado_desde(con, "28354451-1", vinculo="EFETIVO") is None


@pytest.mark.parametrize("texto", [
    "APOSENTA FULANO DE TAL, Professor, ID Funcional nº 2835445-1, nos termos do art. 6º",
    "PROCESSO Nº 1 - FULANO, Professor, Identidade funcional nº 28354451, vínculo 01, matrícula 1. FIXADOS os proventos mensais",
    "FIXADOS, os proventos mensais de inatividade de FULANO, identidade funcional nº 2.835.445-1, matrícula 2",
    "vacância gerada pelo servidor FULANO, matr: 1, ID: 28354451, conforme APOSENTADORIA no DOERJ",
])
def test_ato_que_aposenta(con, texto):
    _pub(con, "2023-01-02", texto)
    assert aposentado_desde(con, "28354451-1", vinculo="EFETIVO")


@pytest.mark.parametrize("texto", [
    "APOSENTA BELTRANA, ID Funcional nº 11111111/1. PROCESSO Nº 2 - DESIGNA FULANO, ID Funcional nº 28354451/1, para fiscal",
    "AVERBE-SE o tempo de contribuição para fins de aposentadoria: FULANO, ID Funcional nº 28354451/1",
    "APOSENTA FULANO, ID Funcional nº 28354451/2, nos termos",                       # outro vínculo da mesma pessoa
])
def test_o_que_nao_prova(con, texto):
    _pub(con, "2023-01-02", texto)
    assert aposentado_desde(con, "28354451-1", vinculo="EFETIVO") is None


def test_dois_vinculos_sem_dizer_qual_e_comissionado_nao_provam(con):
    _pub(con, "2022-02-10", LISTA)
    assert aposentado_desde(con, "28354451-1", vinculo="CARGO COMISSAO") is None      # aposentado nomeado está na ativa
    con.executemany("INSERT INTO registros_folha VALUES (?, 'EFETIVO')", [("28354451-1",), ("28354451-2",)])
    assert aposentado_desde(con, "28354451-1", vinculo="EFETIVO") is None
    assert aposentado_desde(sqlite3.connect(":memory:"), "28354451-1", vinculo="EFETIVO") is None   # sem Diário: não sei


def _c8(aposentado, primeira):
    return C8ServidorSocio().avaliar({
        "processo": "x", "orgao_contratante": "DER", "pagamentos": {"primeira_data": primeira, "ultima_data": "2026-06-01"},
        "socios": [{"nome": "FULANO DE TAL", "doc": "***026477**", "qualificacao": "Sócio-Administrador"}],
        "servidores": [{"nome": "FULANO DE TAL", "cpf": "XX026477XXX", "orgao": "DER", "cargo": "ENGENHEIRO",
                        "vinculo": "EFETIVO", "fonte": "gesperj_estado", "competencia": "2026-05", "desde": "2026-05",
                        "aposentado": aposentado}]})


def test_c8_aposentado_antes_do_primeiro_pagamento_sai():
    ap = {"desde": "2022-02-10", "prova": "lista de inativos do Rioprevidência no DOERJ de 2022-02-10"}
    fora = _c8(ap, "2023-11-14")
    assert fora.status == "descartado" and "aposentados" in fora.motivo_refutacao
    durante = _c8(ap, "2021-05-01")
    assert durante.status == "confirmado" and durante.valores["teste_objetivo"] == "nao_aferivel"
    ativo = _c8(None, "2023-11-14")
    assert ativo.valores["teste_objetivo"] == "violado" and "conferir o vínculo" in ativo.evidencia[0]


def test_c8_quem_virou_socio_depois_do_ultimo_pagamento_sai():
    """26/12/2026: engenheiro do DER entrou na Multicon em 08/05/2025; o DER pagou a empresa de 2021 a 2023."""
    def roda(entrada):
        return C8ServidorSocio().avaliar({
            "processo": "x", "orgao_contratante": "DER", "pagamentos": {"primeira_data": "2021-08-09", "ultima_data": "2023-09-14"},
            "socios": [{"nome": "FULANO DE TAL", "doc": "***026477**", "qualificacao": "Sócio-Administrador", "entrada": entrada}],
            "servidores": [{"nome": "FULANO DE TAL", "cpf": "XX026477XXX", "orgao": "DER", "cargo": "ENGENHEIRO",
                            "vinculo": "EFETIVO", "fonte": "gesperj_estado", "competencia": "2026-06"}]})
    fora = roda("2025-05-08")
    assert fora.status == "descartado" and "depois do último pagamento" in fora.motivo_refutacao
    assert roda("2023-09-14").status == roda("1992-01-21").status == roda("").status == "confirmado"


@pytest.mark.parametrize("cargo, fonte, cita", [("ENGENHEIRO", "gesperj_estado", True), ("CAPITÃO BM", "gesperj_estado", False),
                                                ("ANALISTA", "tjrj_anexo8", False)])
def test_c8_gerencia_em_outro_orgao_cita_o_estatuto_do_estado(cargo, fonte, cita):
    r = C8ServidorSocio().avaliar({
        "processo": "x", "orgao_contratante": "SECRETARIA DE SAUDE",
        "socios": [{"nome": "FULANO DE TAL", "doc": "***026477**", "qualificacao": "Sócio-Administrador"}],
        "servidores": [{"nome": "FULANO DE TAL", "cpf": "XX026477XXX", "orgao": "DER", "cargo": cargo, "vinculo": "EFETIVO",
                        "fonte": fonte, "competencia": "2026-05"}]})
    if r.status == "confirmado":
        assert ("Decreto-Lei RJ 220/1975" in r.evidencia[0]) is cita and "8.112" not in r.evidencia[0]
    else:
        assert not cita


@pytest.mark.parametrize("texto, cargo, sim", [
    ("REFORMA os militares abaixo relacionados, a saber: BELTRANO CORONEL 00/1 FULANO DE TAL CAPITÃO 00/2", "CAPITÃO BM", True),
    ("TRANSFERE para a Reserva Remunerada os seguintes: FULANO DE TAL, Capitão PM, RG 1", "CAPITÃO PM", True),
    ("FIXADOS os proventos de FULANO DE TAL, SUBTENENTE BM RG 1", "CORONEL PM", False),                     # homônimo
    ("TRANSFERE para a Reserva Remunerada BELTRANO, Major PM. PROMOVE FULANO DE TAL, Capitão PM", "CAPITÃO PM", False),
    ("torna pública a EXONERAÇÃO do Policial Militar FULANO DE TAL, SUBTEN PM RR, RG 1", "SUBTENENTE PM", True),
    ("CONCEDO ao Subtenente BM RR FULANO DE TAL, RG 12.268", "SUBTENENTE BM", True),
    ("CONCEDO ao Subtenente BM RR FULANO DE TAL, RG 12.268", "SUBTENENTE PM", False),                       # outra corporação
    ("do extinto SUBTEN PM RR RG 65.340 BELTRANO. PROMOVE FULANO DE TAL, SUBTEN PM", "SUBTENENTE PM", False),
])
def test_militar_na_reserva_ou_reformado(con, texto, cargo, sim):
    _pub(con, "2022-01-11", texto)
    assert bool(aposentado_desde(con, "8881839-1", "FULANO DE TAL", cargo, "EFETIVO")) is sim


def test_c8_cotista_entre_dezenas_nao_e_critico_mas_diretor_e():
    socios = [{"nome": f"MEDICO {i} SILVA", "doc": f"***1{i:05d}**", "qualificacao": "Sócio"} for i in range(30)]
    socios.append({"nome": "FULANO DE TAL", "doc": "***026477**", "qualificacao": "Sócio"})

    def roda(cargo):
        return C8ServidorSocio().avaliar({
            "processo": "x", "orgao_contratante": "FUNDACAO SAUDE", "socios": socios,
            "servidores": [{"nome": "FULANO DE TAL", "cpf": "XX026477XXX", "orgao": "FUNDACAO SAUDE", "cargo": cargo,
                            "vinculo": "EFETIVO", "fonte": "gesperj_estado", "competencia": "2026-05", "desde": "2026-05"}]})
    medico, diretor = roda("MÉDICO"), roda("DIRETOR GERAL")
    assert medico.score < diretor.score and "31 sócios" in medico.evidencia[0] and "31 sócios" not in diretor.evidencia[0]
