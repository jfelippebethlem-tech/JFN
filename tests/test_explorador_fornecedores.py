"""Explorador de fornecedores: cada coluna nasce do dado certo, e o que falta é None (nunca 0 nem «não»)."""
import sqlite3

import pytest

from compliance_agent import cruzamentos_intel as CI
from compliance_agent import explorador_fornecedores as X

A, B, F = "11222333000181", "44555666000199", "44555666000270"


@pytest.fixture
def linhas(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.create_function("jfn_eh_publico", 2, CI._eh_publico if hasattr(CI, "_eh_publico") else lambda n, c: 0)
    con.executescript("""
CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, credor, nome_credor, data_emissao_iso, valor, processo, status, status_envio,
  tipo_regularizacao);
CREATE TABLE empresas_cadastro(cnpj_basico, porte_txt, natureza_cod, capital_social, razao_social);
CREATE TABLE empresas(cnpj, situacao, data_abertura);
CREATE TABLE endereco_fornecedor(cnpj, endereco_norm, municipio, uf);
CREATE TABLE socios_receita(cnpj_basico, nome_norm, doc_socio, data_entrada, qualificacao_txt);
CREATE TABLE doacoes_eleitorais(cpf_cnpj_doador, nome_doador);
CREATE TABLE sancoes_federais(cadastro, cpf_cnpj, nome, categoria, data_inicio, data_fim, orgao, uf, processo, fundamentacao, abrangencia,
  esfera_sancionador, data_publicacao);
CREATE TABLE siga_sancoes(doc, enquadramento, status, data_efetivacao);
CREATE TABLE socios_fornecedor(cnpj, socio_servidor, qualificacao);
CREATE TABLE verificacao_sede_real(cnpj, veredito, apuravel);
CREATE TABLE pcrj_despesa(credor_documento, pago);
CREATE TABLE contratos_siga(cnpj, tipo_aquisicao, status, valor_contrato);""")
    ob = "INSERT INTO ob_orcamentaria_siafe VALUES(?,?,?,?,?,?,?,'Contabilizado','','')"
    con.executemany(ob, [("1", "010100", A, "ALFA", "2025-12-10", 300.0, None), ("2", "010100", A, "ALFA", "2026-05-02", 100.0, None),
                         ("3", "020200", B, "BETA", "2026-05-02", 50.0, None)])
    con.execute("INSERT INTO empresas_cadastro VALUES(?, 'Microempresa', '2062', 1000, 'ALFA LTDA')", (A[:8],))
    con.executemany("INSERT INTO empresas VALUES(?,?,?)", [(A, "ATIVA", "2025-11-01"), (F, "Baixada", "2026-01-01")])
    con.executemany("INSERT INTO endereco_fornecedor VALUES(?,?,?,?)", [(A, "RUADASFLORES100SALA2CENTRO", "NITEROI", "RJ"),
                                                                        (B, "RUADASFLORES100SALA2CENTRO", "NITEROI", "RJ")])
    con.executemany("INSERT INTO socios_receita VALUES(?,?,?,?,?)", [(A[:8], "MARIA SILVA", "***111222**", "20260301", "Sócio-Administrador"),
                                                                   (A[:8], "JOSE DIAS", "***333444**", "20261201", "Diretor"),
                                                                   (B[:8], "JOSE DIAS", "***333444**", "20261201", "Diretor"),
                                                                   (B[:8], "MARIA SILVA", "***999888**", "20200101", "Sócio")])
    con.execute("INSERT INTO socios_fornecedor VALUES(?, 1, 'Diretor')", (A,))
    con.executemany("INSERT INTO contratos_siga VALUES(?,?,?,?)", [(A, "Dispensa de Licitação", "Ativo", 75.0),
                                                                   (A, "Pregão Eletrônico - Lei 8.666", "Ativo", 25.0),
                                                                   (A, "Dispensa de Licitação", "Cancelado", 9999.0)])
    san = "INSERT INTO sancoes_federais VALUES('CEIS',?,?,?,?,?,?,?,NULL,NULL,?,?,NULL)"
    con.execute(san, (A, "ALFA", "Declaração de Inidoneidade sem prazo determinado", "2026-01-01", None, "União", "DF",
                      "Todas as Esferas em todos os Poderes", "FEDERAL"))
    con.execute(san, (B, "BETA", "Multa", "2020-01-01", "2030-01-01", "Prefeitura de Santos", "SP", "No órgão sancionador", "MUNICIPAL"))
    monkeypatch.setattr("compliance_agent.dominio.pagamento.ob_paga_sql", lambda con, alias="": "status='Contabilizado'")
    d = X.montar(con, {}, {A[:8]: {"tacs": 2, "pago": 80.0}}, "2026-12-24")
    return d, {x[0]: dict(zip(d["campos"], x)) for x in d["linhas"]}


def test_dinheiro_orgao_e_dezembro(linhas):
    d, r = linhas
    a = r[A[:8]]
    assert d["anos"] == [2025, 2026] and a["anos"] == [300.0, 100.0] and a["obs"] == 2 and a["maior_ob"] == 300.0
    assert a["dezembro"] == 0.75 and a["orgaos"] == 1 and a["parte_ug"] == 1.0 and d["ugs"][a["ug"]] == "010100"
    assert d["linhas"][0][0] == A[:8]                                 # quem mais recebeu vem primeiro


def test_idade_e_da_matriz_e_o_que_falta_e_none(linhas):
    _, r = linhas
    assert r[A[:8]]["dias_1a_ob"] == 39 and r[A[:8]]["situacao"] == "Ativa"
    b = r[B[:8]]                                                      # só a filial (e outra, não a paga) está no cadastro
    assert b["abertura"] is None and b["dias_1a_ob"] is None and b["situacao"] is None
    assert b["porte"] is None and b["contratos"] is None and b["sem_licitar"] is None and b["sede"] is None


def test_endereco_socio_regiao_e_contratos(linhas):
    _, r = linhas
    a = r[A[:8]]
    assert a["vizinhas"] == 1 and a["regiao"] == "Região metropolitana" and a["socio_novo"] == "2026-03-01"
    assert a["socio_comum"] == 0                                      # mesmo nome com outro documento é homônimo
    assert a["socios"] == 1 and a["socio_servidor"] is False and a["dirigente_servidor"] is True   # diretor não é sócio
    assert a["contratos"] == 2 and a["sem_licitar"] == 0.75 and a["tacs"] == 2 and a["tac_pago"] == 80.0


def test_sancao_so_impede_se_alcanca_o_estado(linhas):
    _, r = linhas
    assert r[A[:8]]["sancao"] == "impedida hoje" and r[A[:8]]["pago_em_sancao"] == 100.0   # só o pago depois do início
    assert r[B[:8]]["sancao"] == "outra sanção" and r[B[:8]]["pago_em_sancao"] == 0


@pytest.mark.parametrize("uf,cidade,esperado", [("RJ", "Rio de Janeiro", "Capital"), ("RJ", "NITERÓI", "Região metropolitana"),
                                                ("RJ", "Campos dos Goytacazes", "Interior do estado"), ("SP", "SANTOS", "Fora do estado"),
                                                (None, None, None), ("RJ", None, None)])
def test_regiao(uf, cidade, esperado):
    assert X._regiao(uf, cidade) == esperado


def test_laudo_derrubado_na_conferencia_nao_conta_como_grave(monkeypatch):
    from compliance_agent import laudos_painel as LP
    monkeypatch.setattr(LP, "listar", lambda: [
        {"processo": f"010001/00000{i}/2024", "grau_global": g, "veredito": v}
        for i, (g, v) in enumerate([(2, "rebaixa"), (2, "diverge"), (2, "confirma"), (2, None), (1, None)])])
    assert list(X._laudos().values()) == [False, False, True, True, False]     # derrubado segue contando como laudo, não como grave
