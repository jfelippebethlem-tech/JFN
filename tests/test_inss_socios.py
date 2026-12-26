# -*- coding: utf-8 -*-
"""INSS não retido com a declaração «prestado pelos próprios sócios» (26/12/2026). Pessoas e CPFs inventados."""
import json
import os
import sqlite3
import uuid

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
    return {"processo": P, "cnpj_raiz": RAIZ, "empresa": "EMPRESA X", "bruto": 1000.0, "pago": 988.0} | k


def _roda(f=None, pecas=((P, "sei:1", "declara"),), gente=GENTE, alvo=None, peca="folha"):
    return IS.cruzar(f or _fonte(), [alvo or _alvo()], pecas, [(P, "sei:2", c, peca) for c in gente])


@pytest.mark.parametrize("texto,tipo", [(DECL, "declara"), (ACEITE, "aceite"), (SCP, "scp"),
    ("Certidão do quadro de sócios. Houve retenção do INSS de 11%.", None), ("os sócios declaram residência no Rio", None)])
def test_o_que_a_peca_diz(texto, tipo):
    assert IS.declaracao(texto) == tipo


def test_quem_trabalhou_nao_e_socio():
    x, = _roda()["itens"]
    assert (x["nivel"], x["pessoas"], x["socias"], x["docs"]) == ("forte", 20, 0, ["sei:1"])
    assert x["teto_retencao"] == 110.0 and not any(g in json.dumps(x) for g in GENTE)


def test_empresa_dos_proprios_medicos_nao_e_forte():
    assert _roda(_fonte(GENTE[:8]))["itens"][0]["nivel"] == "a_conferir"      # como Medviva e VORR
    assert _roda(_fonte([f"{n:06d}" for n in range(900001, 900012)]))["itens"][0]["nivel"] == "a_conferir"   # 11 sócios, nenhum na folha
    assert _roda(_fonte(GENTE))["itens"] == []                                # todos sócios: a dispensa vale


def test_quadro_desatualizado_conta_a_favor():
    assert _roda(_fonte(antigos=GENTE))["itens"] == []


def test_com_retencao_ou_sem_declaracao_nao_acusa():
    assert _roda(alvo=_alvo(pago=868.0))["itens"] == []                       # 1,2% de IR e 11% ficaram retidos
    assert _roda(alvo=_alvo(pago=1500.0))["nao_fecha"] == 1                   # pagou mais do que o termo: não se sabe
    assert _roda(pecas=())["itens"] == []


def test_so_escala_ou_scp_fica_dito():
    x, = _roda(pecas=((P, "sei:1", "declara"), (P, "sei:3", "scp")), peca="escala")["itens"]
    assert x["scp"] and x["presenca"] is False


def test_sem_gente_lida_ou_sem_socio_na_base_e_indisponivel():
    r = _roda(gente=GENTE[:3])
    assert r["itens"] == [] and r["sem_pessoas"] == 1
    r = _roda(_fonte(socios=()))
    assert r["itens"] == [] and r["sem_quadro"] == 1


def test_texto_do_achado_e_indicio_e_o_valor_e_teto():
    r = _roda()
    x, = r["itens"]
    assert x["texto"].startswith("Indício:") and "20 pessoas na folha de ponto, nenhuma é sócia" in x["texto"]
    assert "teto da retenção" in r["ressalva"] and "não prejuízo" in r["ressalva"]


def test_bruto_soma_os_termos_e_republicacao_conta_uma_vez():
    f = _fonte()
    f.execute("CREATE TABLE doerj_tac(processo, numero_tac, valor)")
    f.executemany("INSERT INTO doerj_tac VALUES (?,?,?)", [("SEI-" + P, "1/2026", 600.0), ("SEI-" + P, "1/2026", 600.0), (P, "2/2026", 400.0)])
    a, = IS.alvos(f, [(P, RAIZ, "EMPRESA X", 988), ("080002/000009/2026", RAIZ, "EMPRESA X", 5)])
    assert (a["bruto"], a["pago"]) == (1000.0, 988.0)


def test_chega_a_ficha_do_processo_e_nao_vaza_de_outro():
    from compliance_agent.quadro_ilicito import filtrar
    r = {"itens": [], "padroes": [], "pessoas_tac": {"itens": [], "inss_socios": _roda()["itens"]}}
    assert len(filtrar(r, processo=P)["pessoas_tac"]["inss_socios"]) == len(filtrar(r, RAIZ)["pessoas_tac"]["inss_socios"]) == 1
    assert not filtrar(r, processo="080002/000009/2026")["pessoas_tac"]["inss_socios"]
    assert not filtrar(r, "99888777")["pessoas_tac"]["inss_socios"]


@pytest.mark.skipif(not os.environ.get("JFN_EVIDENCIAS_DSN", "").startswith("postgres"), reason="sem PostgreSQL de teste")
def test_do_banco_ao_achado(monkeypatch):
    """`pessoas_tac cruzar` tira tudo do PostgreSQL: as consultas e a migração 014 rodam de verdade."""
    from compliance_agent import pessoas_tac as PT
    from compliance_agent.aplicacao.estagios import arvore as A
    esq, dsn = f"tmp_inss_{uuid.uuid4().hex[:8]}", os.environ["JFN_EVIDENCIAS_DSN"]
    A.aplicar_schema(dsn, esq)
    con = A.conectar(dsn, esq)
    try:
        con.execute("INSERT INTO tac_alvo(processo, cnpj_raiz, empresa, de, ate, pago) VALUES (%s,%s,'EMPRESA X','2026-01','2026-01',988)", (P, RAIZ))
        con.execute("INSERT INTO tac_socios VALUES (%s,'sei:1','declara')", (P,))
        for c in GENTE:
            con.execute("INSERT INTO tac_pessoa(processo, doc_id, cpf6, contexto, peca, mes) VALUES (%s,'sei:2',%s,'x','folha','')", (P, c))
        f = _fonte()
        f.execute("CREATE TABLE doerj_tac(processo, numero_tac, valor)")
        f.execute("INSERT INTO doerj_tac VALUES (?,'1/2026',1000.0)", (P,))
        x, = PT._inss(f, con)["itens"]
        assert (x["nivel"], x["pessoas"], x["teto_retencao"]) == ("forte", 20, 110.0)
    finally:
        con.execute(f'DROP SCHEMA "{esq}" CASCADE')
        con.close()
