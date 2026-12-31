# -*- coding: utf-8 -*-
"""Concorrentes com o mesmo contato. Trechos no formato das peças citadas; pessoas, telefones e e-mails inventados."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from compliance_agent.padroes import concorrentes_mesmo_contato as K

A, B = "36366620", "61591459"          # raízes de CNPJ com dígito válido
CNPJ = {A: "36.366.620/0001-96", B: "61.591.459/0001-00"}
NOMES = {A: ("ALFA SOLUCOES LTDA", "2062"), B: ("BETA VEICULOS LTDA", "2062")}


def bloco(raiz, contato="Tel.: (21) 3777-1234"):
    return f"{NOMES[raiz][0]} CNPJ {CNPJ[raiz]} Inscrição Estadual: isenta {contato} "


@pytest.fixture
def roda(monkeypatch):
    """Roda `_do_processo` com documentos avulsos e devolve os achados."""
    monkeypatch.setattr(K, "_NATUREZA", dict(NOMES))

    def f(*docs):
        sel = [{"titulo": t, "texto": x, "n": i} for i, (t, x) in enumerate(docs)]
        monkeypatch.setattr(K.C, "ler", lambda _p, _m, d, *_a: d["texto"])
        monkeypatch.setattr(K.C, "numero_doc", lambda d: f"doc {d['n']}")
        brutos, _cob = K._do_processo(SimpleNamespace(name="260007_015998_2025"), {}, sel)
        out = []
        for x in brutos:
            casas = {}
            for c, r in x["usos"]:
                casas.setdefault(c, set()).add(r)
            for c, a, b, oa, ob in x["pares"]:
                out.append(K.achado("P", a, b, [{"contato": c, "timbre": "", "docs": f"{oa[0]} e {ob[0]}"}], casas))
            for c, b, a, onde in x["timbres"]:
                out.append(K.achado("P", *sorted((a, b)), [{"contato": c, "timbre": a, "docs": onde[0]}], casas))
        return [z for z in out if z]
    return f


def test_positivo_duas_cotacoes_com_o_mesmo_telefone(roda):
    """SEI-210001/057529/2025: cotação de uma e habilitação da outra, com o mesmo telefone."""
    (z,) = roda(("Proposta (1)", bloco(A) + "valor R$ 10,00"), ("Proposta (2)", bloco(B) + "valor R$ 11,00"))
    assert z["grau"] == "forte" and {z["cnpj_raiz"], z["outra_raiz"]} == {A, B}
    assert "3777" not in z["prova"] and "1234" in z["prova"], "o contato sai mascarado"


def test_positivo_declaracao_de_uma_no_timbre_da_outra(roda):
    """SEI-260007/015998/2025, 127036487."""
    decl = (bloco(A, "alfa@alfasolucoes.com.br") + "DECLARAÇÃO DE ELABORAÇÃO INDEPENDENTE DE PROPOSTA. A empresa BETA VEICULOS LTDA, inscrita no CNPJ "
            + CNPJ[B] + ", declara, sob as penas da lei")
    achados = roda(("Declaração (3)", decl), ("Proposta (4)", bloco(B, "beta@betaveiculos.com.br")))
    assert [z["grau"] for z in achados] == ["forte"] and "papel timbrado de ALFA" in achados[0]["prova"]


def test_negativo_contatos_diferentes(roda):
    assert roda(("Proposta (1)", bloco(A)), ("Proposta (2)", bloco(B, "Tel.: (21) 3888-9876"))) == []


def test_negativo_empresa_que_nunca_aparece_sem_a_outra(roda):
    """SEI-080002/005173/2024 (dois CNPJ da mesma empresa na mesma proposta) e SEI-080002/008997/2024 (contador no balanço)."""
    um, dois = "=== a.pdf ===\n", "\n=== b.pdf ===\n"
    junto = um + bloco(A) + dois + bloco(B) + "x" * 400 + bloco(A, "")
    assert roda(("Proposta (1)", junto), ("Proposta (2)", bloco(A))) == []


@pytest.mark.parametrize("emissor", ["CARTÓRIO DO 2º OFÍCIO DE NOTAS ", "Tribunal de Justiça ", "ASSESSORIA CONTÁBIL ", "Secretaria de Fazenda "])
def test_negativo_telefone_de_quem_emitiu_o_papel(roda, emissor):
    """SEI-170026/000495/2022 (cartório) e SEI-080001/026311/2022 (Fazenda municipal)."""
    t = lambda r: f"{NOMES[r][0]} CNPJ {CNPJ[r]} {emissor} Tel.: (21) 3777-1234"
    assert roda(("Habilitação (1)", t(A)), ("Habilitação (2)", t(B))) == []


def test_negativo_emails_de_varios_fornecedores_impressos_juntos(roda):
    """SEI-270114/000421/2021, 24123565."""
    t = f"{NOMES[B][0]} CNPJ {CNPJ[B]} Page 1 Gmail - RE: HANGARAGEM Fulano <fulano@alfa.com.br>"
    assert roda(("Proposta (1)", t), ("Documento da empresa (2)", bloco(A, "fulano@alfa.com.br"))) == []


def test_negativo_comprador_citado_na_proposta(roda):
    """SEI-080002/023077/2025: a Fundação Saúde é a cliente."""
    assert K._comercial("10834118", "FUNDAÇÃO SAÚDE LTDA") is False


def test_mesmo_contato_em_muitas_empresas_nao_acende():
    casas = {"2137771234": {str(i) for i in range(6)}}
    assert K.achado("P", A, B, [{"contato": "2137771234", "timbre": "", "docs": "doc 1"}], casas) is None
