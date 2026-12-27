"""Tipo de contratação da OB: a prova mais forte vence, e sem prova fica «não identificado»."""
import sqlite3

import pytest

from compliance_agent import tipo_gasto as T


@pytest.mark.parametrize("natureza,tipo", [
    ("339030", None), ("339039", None), ("339092", None), ("449051", "obras"), ("449052", "equipamentos"), ("339037", "mao_de_obra"),
    ("319011", "pessoal"), ("319034", "mao_de_obra"), ("339040", "tecnologia"), ("334041", "repasses"), ("335043", "repasses"),
    ("339093", "indenizacoes"), ("339047", "divida"), ("319091", "divida"), ("469071", "divida"), ("329021", "divida"), ("339139", "entre_orgaos"), ("", None)])
def test_natureza(natureza, tipo):
    assert T.da_natureza(natureza) == tipo


@pytest.mark.parametrize("objeto,tipo", [
    ("AQUISIÇÃO DE MEDICAMENTOS ONCOLÓGICOS", "medicamentos"), ("Locação de equipamento médico", "aluguel"),
    ("Prestação de serviços de manutenção predial", "manutencao"), ("Obras de drenagem no canal", "obras"),
    ("Preparo de refeições com manutenção dos equipamentos da cozinha", "alimentacao"), ("Vigilância patrimonial desarmada", "mao_de_obra"),
    ("Aquisição de viaturas", "equipamentos"), ("Fornecimento de energia elétrica", "agua_luz"), ("Termo de ajuste", None), (None, None)])
def test_objeto(objeto, tipo):
    assert T.do_objeto(objeto) == tipo


def test_cnae():
    assert T.do_cnae("4644301") == "medicamentos" and T.do_cnae("8411600") is None and T.do_cnae("46") is None


@pytest.fixture
def k():
    c = sqlite3.connect(":memory:")
    c.executescript("""CREATE TABLE nl_siafe (numero, ug_emitente, ne); CREATE TABLE ne_siafe (numero, ug_emitente, natureza, processo);
        CREATE TABLE contratos_siga (processo, objeto, cnpj); CREATE TABLE contratos_tcerj (processo, objeto, cnpj);
        CREATE TABLE receita_credor (cnpj, cnae);
        INSERT INTO nl_siafe VALUES ('2026NL1','180100','2026NE1'), ('2026NL2','180100','2026NE2');
        INSERT INTO ne_siafe VALUES ('2026NE1','180100','449051','SEI-180001/000001/2026'), ('2026NE2','180100','339039','SEI-180001/000002/2026');
        INSERT INTO contratos_siga VALUES ('SEI-180001/000002/2026','Locação de veículos','22222222000122'), ('SEI-180001/000009/2026','Locação de carros','22222222000122'),
            ('SEI-180001/000008/2026','Prestação de serviços','33333333000133');
        INSERT INTO receita_credor VALUES ('33333333000133','4644301'), ('22222222000122','4644301');""")
    return T.Classificador(c, 2026)


def _de(k, **x):
    base = dict(categoria="fornecedor", credor="99999999000199", nome="ALFA LTDA", ug="180100", ug_liquidante=None, nl=None, processo=None)
    t, p = k.de(**{**base, **x})
    return T.TIPOS[t][0], T.PROVAS[p]


def test_ordem_das_provas(k):
    assert _de(k, nl="2026NL1", credor="22222222000122") == ("obras", "empenho")
    assert _de(k, nl="2026NL2", processo="180001/000002/2026") == ("aluguel", "contrato")       # 339039 é larga: quem diz é o objeto
    assert _de(k, nl="2026NL2") == ("outros_servicos", "empenho")
    assert _de(k, credor="22222222000122") == ("aluguel", "credor")                              # contratos vencem o CNAE
    assert _de(k, credor="33333333000133") == ("medicamentos", "ramo")                           # contrato só diz «serviços»: o ramo diz mais
    assert _de(k, nome="RIOCARD TECNOLOGIA DA INFORMACAO SA") == ("transporte", "ramo")
    assert _de(k, categoria="ente_publico", nome="MINISTÉRIO DA FAZENDA") == ("divida", "natureza_do_credor")
    assert _de(k) == ("nao_identificado", "nenhuma")


def test_base_sem_as_tabelas_nao_quebra():
    assert _de(T.Classificador(sqlite3.connect(":memory:"), 2026)) == ("nao_identificado", "nenhuma")
