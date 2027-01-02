# -*- coding: utf-8 -*-
"""OB paga antes da competência que ela quita: antecipação (art. 145 L.14.133) ou registro errado."""
import sqlite3

from compliance_agent.pagamento_competencia_futura import pagamento_competencia_futura


CONFIRMA = [("OB1", "036100", "11111111000101", "serviço de junho/2024")]


def _bases(tmp_path, historicos=CONFIRMA):
    db, est = tmp_path / "c.db", tmp_path / "e.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE ob_orcamentaria_siafe(numero_ob,ug_emitente,credor,nome_credor,status,valor,"
              "data_emissao,competencia,processo)")
    c.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?)", [
        ("OB1", "036100", "11111111000101", "CONSTRUTORA X", "Contabilizado", 1000.0, "10/03/2024", "06/2024", "SEI-1"),
        ("OB2", "036100", "11111111000101", "CONSTRUTORA X", "Contabilizado", 500.0, "10/03/2024", "05/2024", "SEI-1"),
        ("OB3", "294200", "22222222000101", "MEDICOS Y", "Contabilizado", 6e6, "01/11/2024", "08/2027", "SEI-2"),
        ("OB4", "036100", "33333333000101", "EMPRESA 1M", "Contabilizado", 10.0, "10/03/2024", "04/2024", ""),
        ("OB5", "296100", "44444444000101", "OS SAUDE", "Contabilizado", 9e6, "27/03/2025", "04/2025", ""),
        ("OB6", "036100", "55555555000101", "LIGHT", "Contabilizado", 70.0, "10/03/2024", "09/2024", ""),
        ("OB7", "036100", "66666666000101", "SECRETARIA", "Contabilizado", 80.0, "10/03/2024", "09/2024", ""),
        ("OB8", "036100", "11111111000101", "CONSTRUTORA X", "Anulado", 9e9, "10/03/2024", "09/2024", ""),
        ("OB9", "036100", "11111111000101", "CONSTRUTORA X", "Contabilizado", 7.0, "10/03/2024", "03/2024", ""),
        ("OBA", "036100", "123400", "UG PUBLICA", "Contabilizado", 7.0, "10/03/2024", "09/2024", ""),
        # pago em fev/2025 com competência 12/2025: RP de 12/2024 com o ano trocado, não antecipação
        ("OBB", "036100", "77777777000101", "RP ANO TROCADO", "Contabilizado", 900.0, "10/02/2025", "12/2025", ""),
    ])
    c.execute("CREATE TABLE ordens_bancarias(numero_ob,ug_codigo,favorecido_cpf,observacao)")
    c.executemany("INSERT INTO ordens_bancarias VALUES (?,?,?,?)", historicos)
    c.commit()
    c.close()
    e = sqlite3.connect(est)
    e.execute("CREATE TABLE empresas(cnpj_basico,razao_social,natureza_cod,capital_social,porte_cod,fonte_mes)")
    e.execute("CREATE TABLE estabelecimentos(cnpj_basico,matriz_filial,cnae_principal)")
    e.executemany("INSERT INTO empresas VALUES (?,?,?,0,0,'')", [
        ("11111111", "CONSTRUTORA X", "2062"), ("22222222", "MEDICOS Y", "2062"), ("33333333", "EMPRESA 1M", "2062"),
        ("44444444", "OS SAUDE", "3999"), ("55555555", "LIGHT", "2054"), ("66666666", "SECRETARIA", "1031"),
        ("77777777", "RP ANO TROCADO", "2062")])
    e.executemany("INSERT INTO estabelecimentos VALUES (?,'1',?)", [
        ("11111111", "4120400"), ("22222222", "8621601"), ("33333333", "4751201"), ("44444444", "8610101"),
        ("55555555", "3514000"), ("66666666", "8411600"), ("77777777", "4120400")])
    e.commit()
    e.close()
    return db, est


def test_classifica_por_antecedencia_e_exclui_o_que_nao_e_fornecedor(tmp_path):
    db, est = _bases(tmp_path)
    r = pagamento_competencia_futura(db, est)
    por = {a["credor_cnpj"][:8]: a for a in r["achados"]}
    assert por["11111111"]["forca"] == "forte"           # 3 meses à frente
    assert por["11111111"]["valor"] == 1500.0             # OB2 (2 meses) soma; anulada e mesma competência não
    assert por["11111111"]["meses_max"] == 3
    assert por["22222222"]["forca"] == "medio"           # 33 meses: implausível — registro ou antecipação
    assert por["33333333"]["forca"] == "fraco"           # 1 mês
    assert "44444444" not in por                         # OS a 1 mês: repasse do contrato de gestão
    assert "55555555" not in por                         # concessionária (CNAE 35): exceção do Dec. 49.134 art. 9º
    assert "66666666" not in por                         # ente público
    assert r["achados"][0]["forca"] == "forte"
    assert "indício" in r["nota"].lower()


def test_rp_com_ano_trocado_nao_vira_antecipacao(tmp_path):
    """04/11/2026: 39 de 57 OBs a 10–12 meses eram pagas em jan–mar com competência out–dez do MESMO ano —
    Restos a Pagar com o ano digitado errado, não pagamento antecipado."""
    db, est = _bases(tmp_path)
    a = next(x for x in pagamento_competencia_futura(db, est)["achados"] if x["credor_cnpj"].startswith("7777"))
    assert a["forca"] == "fraco" and a["provavel_ano_trocado"] is True


def test_ob_de_ano_trocado_nao_puxa_a_forca_do_grupo(tmp_path):
    db, est = _bases(tmp_path)
    c = sqlite3.connect(db)
    c.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('OBC','036100','33333333000101','EMPRESA 1M',"
              "'Contabilizado',50.0,'16/01/2024','12/2024','')")      # 11 meses, mas é ano trocado
    c.commit()
    c.close()
    a = next(x for x in pagamento_competencia_futura(db, est)["achados"] if x["credor_cnpj"].startswith("3333"))
    assert a["forca"] == "fraco" and a["meses_max"] == 1


def test_historico_que_da_mes_ja_vencido_mostra_competencia_digitada_errada(tmp_path):
    """O histórico da OB (espelho TFE, só como texto) diz o mês do serviço: se ele já tinha vencido no pagamento, errada é a competência."""
    db, est = _bases(tmp_path, [
        ("OB1", "036100", "11111111000101", "serviço de junho/2024"),                 # confirma o mês futuro
        ("OB3", "294200", "22222222000101", "plantões de AGOSTO/2024"),               # desmente 08/2027
    ])
    por = {a["credor_cnpj"][:8]: a for a in pagamento_competencia_futura(db, est)["achados"]}
    assert por["22222222"]["forca"] == "fraco" and por["22222222"]["obs"][0]["competencia_digitada_errada"] is True
    assert por["11111111"]["forca"] == "forte" and por["11111111"]["historico_confirma"] == 1
    assert por["33333333"]["historico_confirma"] == 0


def test_vale_transporte_e_refeicao_sao_comprados_antes_do_mes(tmp_path):
    db, est = _bases(tmp_path)
    c = sqlite3.connect(db)
    c.execute("INSERT INTO ordens_bancarias VALUES ('OB4','036100','33333333000101','recarga de vale-transporte, abril/2024')")
    c.commit()
    c.close()
    e = sqlite3.connect(est)
    e.execute("UPDATE estabelecimentos SET cnae_principal='8299702' WHERE cnpj_basico='22222222'")
    e.commit()
    e.close()
    por = {a["credor_cnpj"][:8] for a in pagamento_competencia_futura(db, est)["achados"]}
    assert "33333333" not in por and "22222222" not in por and "11111111" in por


def test_dea_e_termo_de_ajuste_quitam_servico_ja_prestado(tmp_path):
    """2024OB31619 (LEFE, R$ 6.389.726,52): competência 08/2027, mas o histórico é de termo de ajuste de contas."""
    db, est = _bases(tmp_path, [
        ("OB3", "294200", "22222222000101", "Indenização de Termo de Ajuste de Contas - 01/08/2024 a 31/08/2024"),
        ("OB1", "036100", "11111111000101", "PAGAMENTO DE DEA - reajustamento da 5ª medição"),
        ("OB2", "036100", "11111111000101", "despesa de exercício anterior")])
    por = {a["credor_cnpj"][:8]: a["forca"] for a in pagamento_competencia_futura(db, est)["achados"]}
    assert por["22222222"] == por["11111111"] == "fraco"


def test_sem_o_historico_confirmar_o_mes_futuro_nao_e_forte(tmp_path):
    """SEI-070002/014759/2026: competência 12/2026 na OB e dezembro/2025 na nota. Só o campo do SIAFE não sustenta «pago antes»."""
    db, est = _bases(tmp_path, [])
    por = {a["credor_cnpj"][:8]: a["forca"] for a in pagamento_competencia_futura(db, est)["achados"]}
    assert por["11111111"] == "medio"
