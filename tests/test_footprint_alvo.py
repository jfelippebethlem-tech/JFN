# -*- coding: utf-8 -*-
"""Rastro digital: de quem é o domínio do e-mail declarado (Registro.br), sem acusar quem usa provedor livre."""
from __future__ import annotations

import sqlite3

import pytest

from compliance_agent.enriquecimento.footprint_alvo import (
    PROVEDORES_LIVRES,
    avaliar_footprint,
    dominio_proprio_do_cnpj,
)

_DDL = """
CREATE TABLE estabelecimentos (
  cnpj TEXT PRIMARY KEY, cnpj_basico TEXT, telefone1 TEXT, telefone2 TEXT,
  correio_eletronico TEXT);
"""


@pytest.fixture()
def base(tmp_path):
    caminho = tmp_path / "estab.db"
    con = sqlite3.connect(caminho)
    con.executescript(_DDL)
    con.commit()
    con.close()
    return str(caminho)


def _ins(caminho, cnpj, email):
    con = sqlite3.connect(caminho)
    con.execute("INSERT OR REPLACE INTO estabelecimentos VALUES (?,?,'','',?)",
                (cnpj, cnpj[:8], email))
    con.commit()
    con.close()


@pytest.mark.parametrize("email", ["x@gmail.com", "y@hotmail.com", "z@yahoo.com.br",
                                   "w@outlook.com", "v@bol.com.br"])
def test_provedor_livre_nao_vira_dominio(base, email):
    """Escanear o provedor mediria o footprint dele, não o da empresa."""
    _ins(base, "11111111000100", email)
    r = dominio_proprio_do_cnpj("11111111000100", db_estab=base)
    assert r["dominio"] == ""
    assert "provedor livre" in r["motivo"]
    assert "87,3%" in r["motivo"], "o denominador tem de viajar com a recusa"
    assert "NORMA" in r["motivo"]


def test_dominio_proprio_passa(base):
    _ins(base, "11111111000100", "contato@construtoraalfa.com.br")
    r = dominio_proprio_do_cnpj("11111111000100", db_estab=base)
    assert r["dominio"] == "construtoraalfa.com.br"
    assert r["motivo"] == ""


def test_sem_dominio_o_score_e_None_nunca_1(base):
    """A distinção que separa este módulo de um acusador de sete em cada oito empresas."""
    _ins(base, "11111111000100", "dono@gmail.com")
    r = avaliar_footprint("11111111000100", db_estab=base)
    assert r["estado"] == "INDISPONIVEL"
    assert r["vinculo"] is None, "sem domínio próprio é a norma do país, nunca alerta"


def test_sem_email_publicado_e_lacuna_nao_ausencia(base):
    _ins(base, "11111111000100", "")
    r = dominio_proprio_do_cnpj("11111111000100", db_estab=base)
    assert "INDISPONÍVEL, não ausência" in r["motivo"]


def test_cnpj_fora_do_dump_e_lacuna_de_captura(base):
    r = dominio_proprio_do_cnpj("99999999000199", db_estab=base)
    assert "lacuna de captura" in r["motivo"]


def _rdap(monkeypatch, status=200, corpo=None, erro=None):
    from compliance_agent.enriquecimento import footprint_alvo as F

    class R:
        status_code = status

        def raise_for_status(self):
            if status >= 400:
                raise F.requests.HTTPError(str(status))

        def json(self):
            return corpo

    def obter(url, uso, **k):
        assert url == "https://rdap.registro.br/domain/alfa.com.br" and uso == "registro_br"
        if erro:
            raise erro
        return R()
    monkeypatch.setattr(F.rede_segura, "obter", obter)


def _titular(tipo, doc, nome="Titular Ltda"):
    return {"entities": [{"roles": ["registrant"], "publicIds": [{"type": tipo, "identifier": doc}],
                          "vcardArray": ["vcard", [["fn", {}, "text", nome]]]}],
            "events": [{"eventAction": "registration", "eventDate": "2009-03-30T12:00:00Z"}]}


@pytest.mark.parametrize("tipo,doc,vinculo", [
    ("cnpj", "11.111.111/0002-00", "proprio"),          # filial da mesma raiz
    ("cnpj", "22.222.222/0001-00", "outra_empresa"),
    ("cpf", "***.560.250-**", "pessoa_fisica")])
def test_de_quem_e_o_dominio(base, monkeypatch, tipo, doc, vinculo):
    _ins(base, "11111111000100", "contato@alfa.com.br")
    _rdap(monkeypatch, corpo=_titular(tipo, doc))
    r = avaliar_footprint("11111111000100", db_estab=base)
    assert (r["estado"], r["vinculo"], r["registrado_em"]) == ("MEDIDO", vinculo, "2009-03-30")


def test_registro_fora_do_ar_e_indisponivel_e_404_e_nao_registrado(base, monkeypatch):
    from compliance_agent.enriquecimento import footprint_alvo as F
    _ins(base, "11111111000100", "contato@alfa.com.br")
    _rdap(monkeypatch, erro=F.requests.ConnectionError("x"))
    r = avaliar_footprint("11111111000100", db_estab=base)
    assert r["estado"] == "INDISPONIVEL" and r["vinculo"] is None
    _rdap(monkeypatch, status=404)
    assert avaliar_footprint("11111111000100", db_estab=base)["estado"] == "NAO_REGISTRADO"


def test_dominio_internacional_nao_consulta_a_rede(base, monkeypatch):
    _ins(base, "11111111000100", "contato@alfa.com")
    _rdap(monkeypatch, erro=AssertionError("não devia consultar"))
    assert "fora do .br" in avaliar_footprint("11111111000100", db_estab=base)["motivo"]


def test_a_lista_de_provedores_cobre_os_campeoes():
    for d in ("gmail.com", "hotmail.com", "yahoo.com.br", "outlook.com", "bol.com.br", "uol.com.br"):
        assert d in PROVEDORES_LIVRES, f"{d} está entre os mais usados do dump e ficou de fora"
