# -*- coding: utf-8 -*-
"""Testes do detector determinístico RF-TAC (pagamento fora de contrato regular via TAC/indenização).

Puros (medir_tac sobre linhas, sem DB) + integração contra um DB tmp descartável (tac_por_cnpj/por_ug/
red_flag_tac). Cobrem a regex, o cálculo do %, a honestidade do INDISPONÍVEL e as faixas de severidade.
"""
import sqlite3

from compliance_agent.reporting.detector_tac import (
    medir_emergencial, medir_tac, red_flag_tac, tac_por_cnpj, tac_por_ug,
    worklist_tac_por_ug, _RX_TAC, _severidade, e_tac,
)


# ───────────────────────── regex ─────────────────────────

def test_regex_casa_variantes():
    assert _RX_TAC.search("PG DO TERMO DE AJUSTE DE CONTAS - INDENIZAÇÃO")
    assert _RX_TAC.search("indenizacao dos servicos")
    assert _RX_TAC.search("RECONHECIMENTO DE DIVIDA")
    assert _RX_TAC.search("reconhec. de dívida")
    assert not _RX_TAC.search("pagamento de contrato regular 123/2024")
    assert not _RX_TAC.search("nota fiscal de servico continuo")


# ───────────────────────── núcleo puro ─────────────────────────

def test_medir_tac_percentual():
    m = medir_tac([(100.0, "PG TERMO DE AJUSTE DE CONTAS"),
                   (100.0, "contrato 123"),
                   (50.0, "indenizacao")])
    assert m["total"] == 250.0
    assert m["total_tac"] == 150.0
    assert m["pct"] == 60.0
    assert m["n_tac"] == 2


def test_medir_tac_aceita_dict():
    m = medir_tac([{"valor": 10.0, "observacao": "INDENIZ"}, {"valor": 90.0, "observacao": "contrato"}])
    assert m["pct"] == 10.0


def test_medir_tac_indisponivel_sem_observacao():
    # nenhuma OB com texto → pct 0 MAS cobertura INDISPONIVEL (≠ "limpo")
    m = medir_tac([(10.0, None), (20.0, "")])
    assert m["pct"] == 0.0
    assert "INDISPONIVEL" in m["cobertura"]


def test_medir_tac_vazio():
    m = medir_tac([])
    assert m["pct"] == 0.0 and m["n"] == 0
    assert "INDISPONIVEL" in m["cobertura"]


def test_medir_tac_parcial_sem_obs_conta_no_denominador():
    # OB sem texto entra no total (denominador) mas não pode virar TAC — honesto
    m = medir_tac([(100.0, "INDENIZACAO"), (100.0, None)])
    assert m["total"] == 200.0
    assert m["total_tac"] == 100.0
    assert m["pct"] == 50.0
    assert m["n_sem_obs"] == 1


# ───────────────────────── severidade ─────────────────────────

def test_severidade_faixas():
    assert _severidade(60.0, 1_000_000)[0] == "🔴"
    assert _severidade(35.0, 200_000_000)[0] == "🔴"      # %médio mas valor enorme
    assert _severidade(35.0, 1_000_000)[1] == "MEDIO"
    assert _severidade(12.0, 1_000_000)[1] == "BAIXO"


# ───────────────────────── integração com DB tmp ─────────────────────────

def _mkdb(path, linhas):
    # VALOR vem do SIAFE (OB paga, régua `_ob_paga`); a OBSERVAÇÃO vem da MESMA OB no espelho (número + UG) — por
    # isso cada linha vira uma OB nos dois lados. favorecido_nome NULL no espelho e nome_credor NULL no SIAFE: a
    # worklist (MAX(nome)) lê NULL → "—", como no DB real quando o nome falta.
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE ordens_bancarias (numero_ob TEXT, data_emissao TEXT, favorecido_cpf TEXT, "
                "ug_codigo TEXT, ug_nome TEXT, valor REAL, observacao TEXT, favorecido_nome TEXT DEFAULT NULL)")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, data_emissao TEXT, "
                "status TEXT, credor TEXT, nome_credor TEXT, valor REAL)")
    for i, (cpf, ug, ug_nome, valor, obs) in enumerate(linhas):
        n = f"2024OB{i:05d}"
        con.execute("INSERT INTO ordens_bancarias (numero_ob, data_emissao, favorecido_cpf, ug_codigo, ug_nome, "
                    "valor, observacao) VALUES (?,?,?,?,?,?,?)", (n, "2024-03-10", cpf, ug, ug_nome, valor, obs))
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?)",
                    (n, ug, "10/03/2024", "Contabilizado", cpf, None, valor))
    con.commit()
    con.close()


def test_tac_por_cnpj_db(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db, [
        ("12345678000199", "294200", "FUNDO X", 100.0, "PG TERMO DE AJUSTE DE CONTAS"),
        ("12345678000199", "294200", "FUNDO X", 300.0, "contrato regular 1/2024"),
        ("99999999000100", "294200", "FUNDO X", 1000.0, "indenizacao"),
    ])
    m = tac_por_cnpj("12345678000199", db_path=db)
    assert m["pct"] == 25.0
    assert m["raiz"] == "12345678"


def test_tac_por_ug_db(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db, [
        ("11111111000111", "294200", "FUNDO X", 500.0, "INDENIZACAO"),
        ("22222222000122", "294200", "FUNDO X", 500.0, "contrato"),
    ])
    u = tac_por_ug("294200", db_path=db)
    assert u["pct"] == 50.0
    assert u["ug_nome"].startswith("Fundação Saúde")      # nome da tabela da casa, não o da OB


def test_red_flag_tac_dispara_e_nao_dispara(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db, [
        ("33333333000133", "100100", "ORG", 5_000_000.0, "PG TERMO DE AJUSTE DE CONTAS - INDENIZACAO"),
        ("33333333000133", "100100", "ORG", 5_000_000.0, "contrato regular"),
        # fornecedor limpo
        ("44444444000144", "100100", "ORG", 1_000_000.0, "contrato regular 2/2024"),
    ])
    rf = red_flag_tac("33333333000133", db_path=db)
    assert rf is not None
    assert rf["codigo"] == "RF-TAC"
    assert rf["pct"] == 50.0
    assert rf["grau"] == "🔴"
    # limpo (e a UG não passa o limiar isolada) → None
    assert red_flag_tac("44444444000144", db_path=db, com_ug=False) is None


def test_red_flag_tac_db_ausente_degrada(tmp_path):
    # DB inexistente → não quebra, retorna None
    assert red_flag_tac("33333333000133", db_path=tmp_path / "nao_existe.db") is None


# ───────────────────────── worklist por UG (nível órgão) ─────────────────────────

def test_worklist_tac_por_ug_ranqueia_por_valor(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db, [
        # fornecedor A: TAC alto e valor alto (deve liderar a worklist)
        ("11111111000111", "294200", "FSERJ", 2_000_000.0, "TERMO DE AJUSTE DE CONTAS"),
        ("11111111000111", "294200", "FSERJ", 1_000_000.0, "contrato regular"),
        # fornecedor B: 100% TAC mas valor pequeno (abaixo do min_total → fora)
        ("22222222000122", "294200", "FSERJ", 500_000.0, "INDENIZACAO"),
        # fornecedor C: sem TAC (limpo → não entra)
        ("33333333000133", "294200", "FSERJ", 5_000_000.0, "contrato 1/2024"),
    ])
    w = worklist_tac_por_ug("294200", db_path=db, min_total=1_000_000.0)
    assert w["ok"] is True
    assert w["ug_nome"].startswith("Fundação Saúde")
    cnpjs = [f["cnpj"] for f in w["fornecedores"]]
    assert "11111111000111" in cnpjs           # alto valor + alto TAC entra
    assert "33333333000133" not in cnpjs        # limpo não entra
    a = next(f for f in w["fornecedores"] if f["cnpj"] == "11111111000111")
    assert a["pct"] == round(100.0 * 2 / 3, 1)  # 2M de 3M
    assert a["sede_status"] == "INDISPONIVEL"   # sem tabela verificacao_sede → honesto


def test_worklist_tac_por_ug_db_ausente_degrada(tmp_path):
    w = worklist_tac_por_ug("294200", db_path=tmp_path / "nao_existe.db")
    assert w["ok"] is False and w["fornecedores"] == []


# ───────────────────────── emergencial / dispensa ─────────────────────────

def test_medir_emergencial(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db, [
        ("11111111000111", "294200", "FSERJ", 100.0, "CONTRATACAO EMERGENCIAL"),
        ("22222222000122", "294200", "FSERJ", 50.0, "DISPENSA DE LICITACAO"),
        ("33333333000133", "294200", "FSERJ", 350.0, "contrato regular 1/2024"),
    ])
    e = medir_emergencial("294200", db_path=db)
    assert e["ok"] is True
    assert e["n_emerg"] == 2
    assert e["total_emerg"] == 150.0
    assert e["pct"] == 30.0  # 150 de 500


def test_medir_emergencial_indisponivel_sem_obs(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db, [("11111111000111", "294200", "FSERJ", 100.0, None)])
    e = medir_emergencial("294200", db_path=db)
    assert e["n_emerg"] == 0
    assert "INDISPONIVEL" in e["cobertura"]


def test_indenizacao_que_nao_e_servico_sem_contrato_fica_de_fora():
    """24/12/2026: textos reais de OB. A primeira sozinha punha R$ 1,5 bi na conta de TAC."""
    for nao in ("1ª parcela de indenização pelos ativos não amortizados da CEDAE",
                "INDENIZAÇÃO REFERENTE AOS CUSTOS DO 3º QUINQUÊNIO DA CONCESSÃO DO SERVIÇO DE TRANSPORTE AQUAVIÁRIO",
                "INDENIZAÇÃO EM AÇÃO DE DESAPROPRIAÇÃO", "INDENIZAÇÃO DE FÉRIAS", "INDENIZAÇÃO DE BENFEITORIA, COM VISTAS À EXECUÇÃO DAS OBRAS",
                "Despesas com sentenças judiciais - Erro Médico / Indenização por Dano Material",
                "conversão em pecúnia de licença prêmio não gozada, indenização"):
        assert _RX_TAC.search(nao) and not e_tac(nao), nao
    for sim in ("indenização de serviço sem cobertura contratual, 05/2024", "INDENIZAÇÃO PELA PRESTAÇÃO DE SERVIÇOS MÉDICOS",
                "TAC - indenização dos serviços de transporte, contrato encerrado por sentença",
                "OI S.A. EM RECUPERAÇÃO JUDICIAL - INDENIZAÇÃO REFERENTE A PRESTAÇÃO DE SERVIÇOS DE TELEFONIA",
                "Indenização referente às férias concedidas aos colaboradores alocados na UPA",
                "TAC REFERENTE A INDENIZAÇÃO DE LICENÇA DE USO"):
        assert e_tac(sim), sim
    assert not e_tac(None) and not e_tac("")


def test_e_tac_le_a_sigla_e_o_plural_sem_confundir_com_ajuste_de_conduta():
    """24/12/2026: a régua só via «ajuste de contas» por extenso, no singular. Textos reais de OBs pagas."""
    for sim in ("CONFORME PROCESSO PRESTAÇÃO DE SERVIÇOS MEDICOS - TAC - COMPETENCIA 17/03 A 31/03/2024 - UNIDADE HEGV",
                "TERMO DE AJUSTES DE CONTAS (TAC) N° 045/2023, REFERENTE A HOSPEDAGEM",
                "IDENIZAÇAO DE DESPESA VISANDO DAR COBERTURA AO TERMO DE AJUSTE CONTRATUAL DE CONTAS",
                "serviços de limpeza de prédios escolares, realizada sem cobertura contratual",
                "SUPORTE AO DETRAN, AUSÊNCIA DE COBERTURA CONTRATUAL VÁLIDA",
                "Termo de Ajuste de Conduta- TAC nº 02/2026, limpeza de prédio fora do período vigente do contrato",
                "DESPESAS COM A PRESTAÇÃO DE SERVIÇOS DE VIGIA. - TAC INEA Nº 07/2026"):
        assert e_tac(sim), sim
    for nao in ("CLÁUSULA 4.1.6.2 DO TERMO DE AJUSTAMENTO DE CONDUTA (TAC), CELEBRADO COM A CONCESSIONÁRIA METRÔRIO",
                "ACOMPANHAMENTO DO TERMO ADITIVO N° 04/2024 AO TAC.INEA N° 07/2018 - VISTORIA PARA ACOMPANHAMENTO",
                "CONTRATO DE GESTÃO Nº 02/2017. RECURSOS TAC FUNDRHI: CUTE. COMPETÊNCIA: 10/2021",
                "TAC N° 005/2020, 3º TERMO ADITIVO DO TERMO DE COLABORAÇÃO N° 005/2020",
                "PAGAMENTO DE SENTENÇA JUDICIAL, CONFORME GUIA - TAC: 009/2019", "CONTATO TACOGRAFO"):
        assert not e_tac(nao), nao


def test_piso_da_enfermagem_por_apostilamento_e_contrato_por_ajuste_de_contas_e_tac():
    """24/12/2026: 7 OBs (R$ 921.051,36) do piso pago por apostilamento de contrato vigente contavam como TAC."""
    from compliance_agent.reporting.detector_tac import e_tac
    assert not e_tac("PAGAMENTO DO TERMO DE APOSTILAMENTO - INDENIZAÇÃO DO PISO NACIONAL DE ENFERMAGEM, REFERENTE AO CONTRATO 276/2024")
    assert e_tac("TERMO DE AJUSTE DE CONTAS -- INDENIZAÇÃO REFERENTE AO PISO NACIONAL DE ENFERMAGEM AOS PROFISSIONAIS TERCEIRIZADOS")
