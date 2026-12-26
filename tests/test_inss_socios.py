# -*- coding: utf-8 -*-
"""INSS não retido com a declaração «prestado pelos próprios sócios» (26/12/2026). Pessoas e CPFs inventados."""
import json
import sqlite3

import pytest

from compliance_agent import inss_socios as IS

P, RAIZ = "080002/000001/2026", "11222333"
DECL = "DECLARA para os devidos fins, que os serviços são prestados pelos próprios só-\ncios, isento de retenção do INSS, conforme artigo 115, inciso III da IN / RFB nº 2110/2022."
ACEITE = "Considerando a Declaração de Sócios apresentada pela empresa, quanto a não retenção do INSS na fonte, conforme artigo 115, inciso III"
SCP = "os profissionais atuam na condição de Sócios Participantes de projeto estruturado sob a forma de Sociedade em Conta de Participação (SCP)"
GENTE = [f"{n:06d}" for n in range(100001, 100021)]       # vinte profissionais


def _fonte(socios=("900001",), antigos=()):
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE socios_receita(cnpj_basico, ident, doc_socio)")
    f.execute("CREATE TABLE socio_historico(cnpj_basico, doc_socio)")
    f.executemany("INSERT INTO socios_receita VALUES (?, '2', ?)", [(RAIZ, f"***{s}**") for s in socios])
    f.executemany("INSERT INTO socio_historico VALUES (?, ?)", [(RAIZ, f"***{s}**") for s in antigos])
    return f


def _alvo(**k):
    return {"processo": P, "cnpj_raiz": RAIZ, "empresa": "EMPRESA X", "bruto": 1000.0, "pago": 988.0, "inss": 0.0} | k


def _roda(f=None, pecas=((P, "sei:1", DECL),), gente=GENTE, alvo=None, peca="folha"):
    return IS.cruzar(f or _fonte(), [alvo or _alvo()], pecas, [(P, "sei:2", c, peca) for c in gente])


@pytest.mark.parametrize("texto,tipo", [(DECL, "declara"), (ACEITE, "aceite"), (SCP, "scp"),
    ("Certidão do quadro de sócios. Houve retenção do INSS de 11%.", None), ("os sócios declaram residência no Rio", None)])
def test_o_que_a_peca_diz(texto, tipo):
    assert IS.declaracao(texto) == tipo


def test_quem_trabalhou_nao_e_socio():
    x, = _roda()["itens"]
    assert (x["nivel"], x["pessoas"], x["socias"], x["docs"]) == ("forte", 20, 0, ["sei:1"])
    assert x["base_11"] == 110.0 and not any(g in json.dumps(x) for g in GENTE)


def test_empresa_dos_proprios_medicos_nao_e_forte():
    assert _roda(_fonte(GENTE[:8]))["itens"][0]["nivel"] == "a_conferir"      # como Medviva e VORR
    assert _roda(_fonte(GENTE))["itens"] == []                                # todos sócios: a dispensa vale


def test_quadro_desatualizado_conta_a_favor():
    assert _roda(_fonte(antigos=GENTE))["itens"] == []


def test_com_retencao_ou_sem_declaracao_nao_acusa():
    assert _roda(alvo=_alvo(pago=868.0))["itens"] == []                       # 1,2% de IR e 11% ficaram retidos
    assert _roda(alvo=_alvo(inss=110.0))["itens"] == []                       # a retenção saiu em OB própria
    assert _roda(pecas=())["itens"] == []


def test_so_escala_ou_scp_fica_dito():
    x, = _roda(pecas=((P, "sei:1", DECL), (P, "sei:3", SCP)), peca="escala")["itens"]
    assert x["scp"] and x["presenca"] is False


def test_sem_gente_lida_ou_sem_socio_na_base_e_indisponivel():
    r = _roda(gente=GENTE[:3])
    assert r["itens"] == [] and r["sem_pessoas"] == 1
    r = _roda(_fonte(socios=()))
    assert r["itens"] == [] and r["sem_quadro"] == 1
