# -*- coding: utf-8 -*-
"""Quem assina pelo órgão, ou é fiscal do contrato, é sócio da contratada. Trechos das peças citadas; nomes de pessoas inventados."""
from __future__ import annotations

import sqlite3
from datetime import date
from types import SimpleNamespace

import pytest

from compliance_agent.padroes import signatario_do_orgao_e_socio as S

P = "BELTRANO INVENTADO NOGUEIRA"
NOMES = {P: []}
SOCIO = {"raiz": "31591910", "empresa": "CASA DE SAUDE E MATERNIDADE SANTA MONICA LTDA", "de": date(2023, 3, 2), "ate": None, "unico": True}
# SEI-350208/001164/2026, 147243990, e o boletim 146201501 (SEI-350208/001081/2026): vários contratos, os mesmos fiscais em cada um
ATO = ("INSTRUMENTO: Termo de Contrato nº {n}/2023 PARTES: Secretaria de Estado de Polícia Militar e a empresa {e}, CNPJ sob o n° {c}. OBJETO: Prestação de "
       "Serviços Especializados na Assistência Médico-hospitalar. GESTORES: MAJ PM MED RG 76.650 OUTRA PESSOA (DC), ID: 32290446. FISCAIS: CAP MED RG 76.775 "
       "TERCEIRA PESSOA QUALQUER - PPM/CAMPOS - ID: 24478849 CAP MED RG 89.304 Beltrano Inventado Nogueira - PPM/CAMPOS - ID: 4398451 PRAZO: 12(doze) meses. "
       "DATA DA ASSINATURA: {d}. ")
SANTA = ATO.format(n="555", e="CASA DE SAÚDE E MATERNIDADE SANTA MÔNICA LTDA", c="31.591.910/0001-10", d="29/08/2023")
OUTRA = ATO.format(n="370", e="CLIMAGEM LTDA", c="01.814.019/0002-15", d="29/06/2023")
# SEI-080002/017327/2024, 80460558
OFICIO = ("Considerando que os serviços foram prestados a contendo, tendo sido analisada toda a documentação da empresa. Encaminhamos o presente para análise "
          "visando a execução do pagamento. Documento assinado eletronicamente por Beltrano Inventado Nogueira, {}, em 07/08/2024, às 13:50, conforme horário")


def _atos(texto, socio=SOCIO):
    t = " ".join(texto.split())
    return [(S.data_da_designacao(t, p), S.do_mesmo_ato(t, p, socio)) for _n, p in S.designados(t, NOMES)]


def test_positivo_pmerj_fiscal_do_contrato_da_propria_empresa():
    assert _atos(SANTA) == [(date(2023, 8, 29), True)]
    assert _atos(OUTRA + SANTA) == [(date(2023, 6, 29), False), (date(2023, 8, 29), True)]
    assert _atos(SANTA + OUTRA) == [(date(2023, 8, 29), True), (date(2023, 6, 29), False)]


def test_positivo_fserj_direcao_que_pede_o_pagamento_da_propria_empresa():
    (a,) = S.assinaturas(OFICIO.format("Diretoria Geral"), NOMES)
    assert (a["papel"], a["em"]) == ("atestou", date(2024, 8, 7))
    s = {**SOCIO, "de": date(2024, 7, 17), "ate": date(2025, 5, 28)}
    assert S.na_sociedade(a["em"], s) == "durante" and S._grau(a, "durante", s) == "forte"
    assert S._grau(a, "durante", {**s, "unico": False}) == "medio", "nome repetido na folha: pode ser o homônimo"


@pytest.mark.parametrize("cargo", ["Usuário Externo", "Representante Legal", "Sócio Administrador", "CPF: 000.000.000-00", "Advogado", ""])
def test_negativo_quem_assina_pela_empresa(cargo):
    assert S.assinaturas(OFICIO.format(cargo), NOMES) == []


def test_negativo_o_socio_no_papel_da_empresa_nao_e_fiscal():
    assert S.designados("Gestora/fiscal do CONTRATO Beltrano Inventado Nogueira:00000000000 Assinado de forma digital", NOMES) == []
    assert S.designados("fiscal do contrato. CONTRATADA, representada neste ato por Beltrano Inventado Nogueira, ID 123", NOMES) == []


@pytest.fixture
def processo(monkeypatch):
    """Roda `_do_processo` com um só documento, sem acervo."""
    def roda(texto, titulo="Contrato (147243990)", pagas=(), com_ob=True):
        monkeypatch.setattr(S.C, "ler", lambda *a: texto)
        monkeypatch.setattr(S, "_SOCIOS", {P: [{**SOCIO, "qualificacao": "Sócio", "socios": 28, "orgao": "PM", "cargo": "MAJOR PM"}]})
        monkeypatch.setattr(S, "_PAGAS", {"p": set(pagas)} if pagas else {})
        monkeypatch.setattr(S, "_COM_OB", {"p"} if com_ob else set())
        return [[(a["papel"], a["em"], a["grau"]) for a in b["atos"]] for b in S._do_processo(SimpleNamespace(name="p"), {}, [{"titulo": titulo}])[0]]
    return roda


def test_a_empresa_tem_de_ser_a_paga_no_processo(processo):
    assert processo(OUTRA + SANTA, pagas=["31591910"]) == [[("designado fiscal ou gestor", date(2023, 8, 29), "forte")]]
    # SEI-350208/001153/2026: paga a irmandade de Macaé e só anexa a página do Diário com o contrato da Santa Mônica
    assert processo(OUTRA + SANTA) == []
    # SEI-080002/001284/2024: processo do contrato, sem OB nenhuma
    assert len(processo(SANTA, com_ob=False)) == 1
    assert processo(OUTRA, pagas=["31591910"]) == [], "fiscal do contrato de outra empresa"


def test_data_de_outra_assinatura_no_pdf_longo_nao_vale(processo):
    sem_data = SANTA.replace("DATA DA ASSINATURA: 29/08/2023.", "")
    longe = " x" * 12_000 + " Documento assinado eletronicamente por Outra Pessoa, Coordenador, em 28/11/2023, às 10:00"
    assert processo(sem_data + longe, pagas=["31591910"]) == [[("designado fiscal ou gestor", None, "medio")]]


def test_janela_da_sociedade():
    s = {**SOCIO, "de": date(2021, 6, 9), "ate": date(2024, 4, 28)}
    assert S.na_sociedade(date(2026, 6, 30), s) is None                     # SEI-080002/015155/2026: saiu dois anos antes
    assert S.na_sociedade(date(2024, 12, 1), s) == "perto" and S.na_sociedade(date(2021, 1, 9), s) == "perto"
    assert S.na_sociedade(None, s) == "sem_data"


def _banco():
    con = sqlite3.connect(":memory:")
    con.executescript("""
      CREATE TABLE empresas_min(cnpj_basico, razao_social, natureza_cod);
      CREATE TABLE socios_receita(cnpj_basico, ident, nome_norm, doc_socio, qualificacao_txt, data_entrada);
      CREATE TABLE socio_historico(cnpj_basico, nome_norm, doc_socio, qualificacao, data_entrada, visto_ate, status);
      CREATE TABLE registros_folha(nome, cpf, fonte, competencia, orgao_nome, cargo);""")
    con.executemany("INSERT INTO empresas_min VALUES(?,?,?)", [("1", "CLINICA X LTDA", "2062"), ("2", "ASSOCIACAO DE APOIO A ESCOLA Y", "3999"),
                                                              ("3", "COOPERATIVA Z", "2143"), ("4", "IMPRENSA OFICIAL", "2011")])
    con.executemany("INSERT INTO socios_receita VALUES(?,'2',?,'***123456**','Sócio','20230605')", [(r, P) for r in "1234"] + [("1", "CICRANA HOMONIMA DE TAL")])
    con.executemany("INSERT INTO registros_folha VALUES(?,?,?,'2026-06',?,?)", [
        (P, "XX123456XXX", "gesperj_estado", "FUNDACAO SAUDE", "DIRETOR"), ("CICRANA HOMONIMA DE TAL", "XX999999XXX", "gesperj_estado", "FUNDACAO SAUDE", "MEDICO")])
    return con


def test_homonimo_e_entidade_com_dirigente_por_oficio_ficam_fora():
    con = _banco()
    r = S.servidores_socios(con)
    assert list(r) == [P], "CPF diferente é homônimo"
    assert [(s["raiz"], s["unico"], s["socios"]) for s in r[P]] == [("1", True, 2)], "associação, cooperativa e estatal ficam fora"
    con.execute("UPDATE registros_folha SET orgao_nome = 'RIOPREVIDENCIA PENSÕES'")
    assert S.servidores_socios(con) == {}, "pensionista não é agente do órgão"
