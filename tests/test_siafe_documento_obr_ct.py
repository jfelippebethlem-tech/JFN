# -*- coding: utf-8 -*-
"""OB de Retenção e Contrato: cabeçalho e linha reais da sonda de 19/11/2026 entram nas tabelas certas."""
import sqlite3

from compliance_agent.siafe_documento import ingerir

H_OBR = ["Número", "UG Emitente", "UG Pagadora", "Data Emissão", "Status", "Tipo", "Finalidade", "Tipo de Retenção",
         "Credor", "Nome do Credor", "UG Liquidante", "Valor", "Competência", "Status de Envio", "GD", "Processo",
         "RE", "PD", "Tipo de Regularização", "Qtd. Impressões", "Assinatura Digital", "Vinculação de Pagamento"]
L_OBR = ["2026OB42387", "294200", "294200", "19/11/2026", "Contabilizado", "13", "3", "144 - IRRF TERCEIROS",
         "999900", "TESOURO DO ESTADO DO RIO DE JANEIRO", "294200", "5.592,00", "08/2026", "Enviado ao Banco", "",
         "SEI-080002/031570/2026", "2026RE03203", "2026PD42359", "", "0", "Não Solicitado", ""]
H_CT = ["Número Automático", "Número da Licitação", "Número Original", "Natureza", "Objeto", "Cód. Contratante",
        "Nome Contratante", "Cod. Contratado", "Modalidade de Licitação", "Nome do Contratado", "Situação",
        "Valor do Contrato", "Qtd. Aditivos", "Qtd. Reajustes", "Qtd. Anexos"]
L_CT = ["26049896", "", "", "Despesa", "Manutenção da frota", "261100", "SECRETARIA DE ESTADO DE POLÍCIA MILITAR",
        "48626534000154", "06 - Inexigibilidade", "48626534000154 - X", "Vigente", "1.234,56", "2", "0", "1"]


def test_obr(tmp_path):
    db = tmp_path / "t.db"
    assert ingerir(2026, H_OBR, [L_OBR], db=db, tipo="OBR")["ingeridas"] == 1
    r = sqlite3.connect(db).execute("SELECT ug_emitente, valor, pd, tipo_retencao, ano_ob FROM ob_retencao_siafe").fetchone()
    assert r == ("294200", 5592.0, "2026PD42359", "144 - IRRF TERCEIROS", 2026)


def test_contrato(tmp_path):
    db = tmp_path / "t.db"
    assert ingerir(2026, H_CT, [L_CT], db=db, tipo="CT")["ingeridas"] == 1
    r = sqlite3.connect(db).execute("SELECT ug_emitente, contratado, valor, qtd_aditivos FROM contrato_siafe").fetchone()
    assert r == ("261100", "48626534000154", 1234.56, "2")


def test_contrato_com_100_linhas_e_teto_e_subdivide():
    """27/12/2026: a tela de Contratos corta em 100 e as 9 combinações UG/ano foram dadas como completas."""
    from compliance_agent import siafe_documento as D
    assert D._subdividir("25", 100, 2, D._plato("CT")) == [f"25{d}" for d in range(10)]
    assert len(D._subdividir("250", 94, 2, D._plato("CT"))) == 10       # teto de 100 com 6 perdidas na rolagem
    assert D._subdividir("250", 40, 2, D._plato("CT")) == []
    assert len(D._subdividir("25040", 63, 2, D._plato("CT"))) == 10     # 28/12/2026: parava aqui, no teto
    assert D._subdividir("2504012", 60, 2, D._plato("CT")) == []        # 10 números possíveis: não há o que dividir
    assert D._plato("NL") == D._PLATO and D._subdividir("2025NL0", 100, 6, D._plato("NL")) == []


def test_fatia_de_contrato_no_teto_fica_registrada(tmp_path):
    import sqlite3
    from compliance_agent import siafe_documento as D
    db = tmp_path / "x.db"
    D.registrar_fatia("CT", "294200", 2025, "25042", 100, db=db)
    D.registrar_fatia("NL", "294200", 2025, "2025NL0", 100, db=db)
    con = sqlite3.connect(db)
    assert dict(con.execute("SELECT tipo, no_teto FROM siafe_documento_fatia")) == {"CT": 1, "NL": 0}


def test_contrato_antigo_ainda_vigente_entra_nas_fatias():
    """28/12/2026: fatiando só os números do próprio ano, a UG grande perdia os contratos dos anos anteriores."""
    from compliance_agent import siafe_documento as D
    ini = D.TIPOS["CT"]["inicio"](2025)
    assert ini[:3] == ["25", "24", "23"] and ini[-1] == "16"
    assert D._subdividir("24", 60, 2, D._PLATO_CT)[0] == "240"


def test_numero_visto_que_nenhuma_fatia_trouxe_reprova_a_ug():
    from compliance_agent import siafe_documento as D
    assert D.nao_voltaram({"24000001", "25000002"}, set(), set()) == ["24000001", "25000002"]
    assert D.nao_voltaram({"24000001", "25000002"}, {"25000002"}, {"240"}) == []
