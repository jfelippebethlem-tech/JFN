# -*- coding: utf-8 -*-
"""tac_em_curso — termo de ajuste de contas assinado nos autos que `pago_por_tac` não vê (sem extrato no Diário Oficial ou sem OB)."""
import re
import sqlite3

from compliance_agent.padroes import tac_em_curso as T

UE = "Documento assinado eletronicamente por Fulana, Diretora, em 30/12/2026, às 10:00. Documento assinado eletronicamente por Beltrano, Usuário Externo, em 30/12/2026, às 11:00."
FSERJ = ("Diretoria Administrativa Financeira {cab} TERMO DE AJUSTE DE CONTAS Nº 2790/2026 PROCESSO SEI-080002/027407/2026 TERMO DE AJUSTE DE CONTAS, QUE ENTRE SI FIRMAM A FUNDAÇÃO "
         "SAÚDE DO ESTADO DO RIO DE JANEIRO E A EMPRESA ALFA SERVIÇOS MÉDICOS LTDA, NA FORMA ABAIXO: A FUNDAÇÃO SAÚDE CLÁUSULA PRIMEIRA (Do Objeto): O presente Termo de Ajuste de "
         "Contas tem por objeto a indenização referente a prestação de serviços de apoio assistencial EMPRESA UNIDADE NOTA FISCAL COMPETÊNCIA VALOR ALFA UPA Bangu 19/2026 01/11/2026 à "
         "30/11/2026 R$ 1.005.044,08 CLÁUSULA SEGUNDA (Do Valor): O valor referente a este Termo é de R$ 1.005. 044,08 (um milhão cinco mil e quarenta e quatro reais e oito centavos), "
         "conforme demonstrado. CLÁUSULA TERCEIRA (Do Pagamento) Referência: Processo nº SEI-080002/027407/2026 ").format
PROC = "080002/027407/2026"


def test_positivo_le_numero_valor_periodo_e_empresa_do_termo_assinado():
    r = T.ler_termo("Termo de Ajuste de Contas (149627722)", FSERJ(cab="") + UE, PROC)
    assert (r["numero"], r["valor"], r["empresa"], r["periodo"]) == ("2790/2026", 1005044.08, "ALFA SERVIÇOS MÉDICOS LTDA", "11/2026")
    assert r["assinado_em"].isoformat() == "2026-12-30"


def test_negativo_minuta_sem_assinatura_da_empresa_outro_processo_e_conduta():
    um = UE.split(". Documento")[0]
    assert T.ler_termo("Termo de Ajuste de Contas - Minuta (1)", FSERJ(cab="") + UE, PROC) is None
    assert T.ler_termo("Termo de Ajuste de Contas (1)", FSERJ(cab="MINUTA") + um, PROC) is None                   # a minuta com título de termo leva uma assinatura só
    assert T.ler_termo("Termo de Ajuste de Contas (1)", FSERJ(cab="") + um, PROC) is None
    assert T.ler_termo("Termo de Ajuste de Contas (1)", FSERJ(cab="MINUTA") + UE, PROC)                           # o cabeçalho esquecido não desfaz a assinatura das partes
    assert T.ler_termo("Termo de Ajuste de Contas (1)", FSERJ(cab="") + UE, "080002/000001/2026") is None         # cópia do termo de outro processo
    assert T.ler_termo("Termo de Ajustamento de Conduta (1)", FSERJ(cab="") + UE, PROC) is None
    for tit in ("Publicação do Termo de Ajuste de Contas 021/2026 (1)", "Extrato do Termo de Ajuste de Contas (1)", "Anexo 4 - CHECKLIST - TERMO DE AJUSTE DE CONTAS (1)",
                "Termo DE AJUSTE DE CONTAS NO SISTEMA SIGA (1)", "Anexo Tabela do TAC 08/2024 (1)", "Correspondência Interna - NA 2120 Termo de Ajuste de Contas Contrato 03 (1)"):
        assert T.ler_termo(tit, FSERJ(cab="") + UE, PROC) is None, tit


def test_repasse_do_piso_da_enfermagem_nao_e_servico_sem_contrato():
    t = FSERJ(cab="").replace("prestação de serviços de apoio assistencial", "assistência financeira complementar da União para o piso")
    assert T.ler_termo("Termo de Ajuste de Contas (1)", t + UE, PROC) is None


def test_termo_escaneado_com_assinatura_digital_lida_pelo_ocr():
    selo = " HUMANI SAUDE Assinado de forma digital ' por HUMANI SAUDE LTDA:12478252 Dados: 2024.09.24 09:49:00"
    assert T.ler_termo("Termo de Ajuste de Contas n° 842/2024 HUMANI (81634765)", FSERJ(cab="") + selo, PROC)
    assert T.ler_termo("Anexo Termo de Ajuste de Contas (1)", FSERJ(cab="") + "Bocumento assinado digitalmente subr THIAGO", PROC)


def test_periodo_em_mes_por_extenso_e_empresa_sem_a_palavra_empresa():
    t = ("TERMO DE AJUSTE DE CONTAS Nº 044/2026 QUE ENTRE SI FAZEM O ESTADO DO RIO DE JANEIRO, ATRAVÉS DA SECRETARIA DE ESTADO DE SAÚDE E PLANETA ITABORAÍ LTDA. Aos três dias "
         "CLÁUSULA PRIMEIRA – reconhece que a REQUERENTE prestou o serviço de limpeza no período de março a maio de 2026, no Valor Total de R$ 291.155,65 (duzentos e noventa e um mil) "
         "CLÁUSULA SEGUNDA – valor de R$ 291.155,65 (duzentos) Processo nº SEI-080002/027407/2026 ")
    r = T.ler_termo("Termo de Ajuste de Contas NI 044/2026 (1)", t + UE, PROC)
    assert (r["numero"], r["valor"], r["periodo"], r["empresa"]) == ("044/2026", 291155.65, "03/2026 a 05/2026", "PLANETA ITABORAÍ LTDA")


def test_ilegivel_nao_vira_numero():
    r = T.ler_termo("Termo de Ajuste de Contas (1)", "TERMO DE AJUSTE DE CONTAS CLÁUSULA PRIMEIRA serviço prestado. Processo nº SEI-080002/027407/2026 " + UE, PROC)
    assert (r["numero"], r["valor"], r["periodo"], r["empresa"]) == (None, None, None, None)


def _termo(**k):
    return {"numero": "2790/2026", "valor": 1000.0, "periodo": "11/2026", "empresa": "ALFA LTDA", "assinado_em": T.date(2026, 12, 30), "doc": "doc 9 (1)", **k}


def test_sem_ob_diz_ate_quando_se_olhou_e_nunca_diz_pago():
    a = T.achado("SEI-" + PROC, [_termo()], [], T.date(2026, 12, 31))
    assert a["grau"] == "medio" and a["sinal"] == "assinado_sem_ob" and a["valor_do_termo"] == 1000.0
    assert "sem OB localizada até 31/12/2026" in a["prova"] and not re.search(r"\bpag[oa]s?\b", a["prova"])
    for trecho in ("nº 2790/2026", "R$ 1.000,00", "11/2026", "ALFA LTDA", "30/12/2026"):
        assert trecho in a["prova"]
    velho = T.achado("SEI-" + PROC, [_termo(assinado_em=T.date(2021, 9, 1))], [], T.date(2026, 12, 31))
    assert "até 2023 a OB não traz o número do processo" in velho["prova"]                                   # lá a falta de OB não diz nada


def test_com_ob_que_bate_com_o_termo_e_forte_e_ob_de_outro_valor_nao_e_dele():
    ob = {"numero_ob": "2026OB1", "valor": 890.0, "data_emissao": "31/12/2026", "credor": "1", "nome_credor": "ALFA LTDA"}
    a = T.achado("SEI-" + PROC, [_termo()], [ob], T.date(2026, 12, 31))
    assert a["grau"] == "forte" and a["sinal"] == "pago_sem_extrato_no_diario" and "R$ 890,00 em 1 OB" in a["prova"] and "sem OB" not in a["prova"]
    b = T.achado("SEI-" + PROC, [_termo()], [{**ob, "valor": 300.0}], T.date(2026, 12, 31))
    assert b["grau"] == "medio" and b["sinal"] == "ob_de_outro_valor" and "R$ 300,00" in b["prova"] and "não bate" in b["prova"]


def test_termo_refeito_conta_uma_vez_e_termos_diferentes_somam():
    assert T.distintos([_termo(valor=900.0), _termo()]) == [_termo()]
    assert len(T.distintos([_termo(), _termo(numero="2791/2026")])) == 2
    assert len(T.distintos([_termo(numero=None), _termo(numero=None, empresa="BETA SA")])) == 2


def test_motivo_inocente_chega_a_pericia_no_formato_que_sinais_regras_le():
    from compliance_agent import sinais_regras as SR
    a = T.achado("SEI-" + PROC, [_termo()], [], T.date(2026, 12, 31))
    assert "não podia parar" in SR._RX_INOCENTE.search(a["porque"]).group(1)


def test_varrer_nao_repete_o_que_pago_por_tac_ja_diz(tmp_path, monkeypatch):
    con = sqlite3.connect(tmp_path / "c.db")
    con.execute("CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, data_emissao, nl, credor, nome_credor, valor, competencia, processo, status)")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES('1','1','31/12/2026','','1','X',1,'','SEI-999999/000001/2026','Contabilizado')")
    con.commit()
    brutos = [{"processo": "SEI-" + PROC, "termos": [_termo()]}, {"processo": "SEI-080002/000002/2026", "termos": [_termo()]}]
    monkeypatch.setattr(T.C, "varrer_acervo", lambda *a, **k: (brutos, {"pastas": 2}, 2))
    monkeypatch.setattr(T.C, "con_ro", lambda: con)
    monkeypatch.setattr(T, "ja_apontados", lambda c: {"0800020274072026"})
    monkeypatch.setattr(T.C, "obs_pagas", lambda c, ps: {})
    r = T.varrer()
    assert [a["processo"] for a in r["achados"]] == ["SEI-080002/000002/2026"] and r["cobertura"]["ja_em_pago_por_tac"] == 1
    assert "até 31/12/2026" in r["achados"][0]["prova"]


def test_valor_com_separador_trocado_pelo_digitador_ou_pelo_ocr():
    """080002/037261/2026 («R$ 1.085.199.96»), 080002/012592/2025 («R$ 6.819,220,49») e 080002/014613/2024 («R$532.35781»)."""
    for escrito, v in (("R$ 1.085.199.96", 1085199.96), ("R$ 6.819,220,49", 6819220.49), ("R$532.35781", 532357.81), ("R$ 16.953,24", 16953.24), ("R$57194226", None)):
        assert T.ler_termo("Termo de Ajuste de Contas (1)", FSERJ(cab="").replace("R$ 1.005. 044,08", escrito).replace("R$ 1.005.044,08", "") + UE, PROC)["valor"] == v, escrito                # sem separador nenhum não se adivinha


def test_nome_da_empresa_inteiro():
    def nome(cabeca):
        return T._empresa(cabeca)
    assert nome("FIRMAM A FUNDAÇÃO SAÚDE E A EMPRESA INSTITUTO DE DESENVOLVIMENTO PARA EDUCAÇÃO, SAÚDE E INTEGRAÇÃO SOCIAL - IDESI, NA FORMA ABAIXO") == (
        "INSTITUTO DE DESENVOLVIMENTO PARA EDUCAÇÃO, SAÚDE E INTEGRAÇÃO SOCIAL - IDESI")
    assert nome("E A EMPRESA C.W.R. CONSTRUÇÕES REFORMAS E COMÉRCIO LTDA, NA FORMA ABAIXO") == "C.W.R. CONSTRUÇÕES REFORMAS E COMÉRCIO LTDA"
    assert nome("SUSTENTABILIDADE E A EMPRESA EDITORA GLOBO S. A. O ESTADO") == "EDITORA GLOBO S. A"
    assert nome("entre si celebram a COMPANHIA ESTADUAL DE ÁGUAS E ESGOTOS (CEDAE) e a CONSTRUVERDE CONSTRUÇÕES E SERVIÇOS LTDA, na forma") == "CONSTRUVERDE CONSTRUÇÕES E SERVIÇOS LTDA"
    assert nome("E A EMPRESA SGHN - HIGIENIZACAO TÊXTIL LTDA A UNIVERSIDADE DO ESTADO DO RIO DE JANEIRO, pessoa") == "SGHN - HIGIENIZACAO TÊXTIL LTDA"
    assert nome("E A EMPRESA MASSA FALIDA DE OI S.A. - EM CONTINUAÇÃO PROVISÓRIA") == "MASSA FALIDA DE OI S.A"
    assert nome("FIRMAM A FUNDAÇÃO SAÚDE E A EMPRESA À EMPRESA RADIOLOGIA EM FOCO LTDA, NA FORMA") == "RADIOLOGIA EM FOCO LTDA"
    assert nome("E A EMPRESA RESTAURANTE | NOVA RODOVIA 2007 LTDA, NA FORMA ABAIXO") == "RESTAURANTE NOVA RODOVIA 2007 LTDA"


def test_ano_impossivel_do_ocr_nao_vira_periodo():
    t = FSERJ(cab="").replace("01/11/2026 à 30/11/2026", "01/06/2070 à 30/06/2070")
    assert T.ler_termo("Termo de Ajuste de Contas (1)", t + UE, PROC)["periodo"] is None


def test_valor_nao_lido_nao_e_valor_diferente():
    ob = {"numero_ob": "2026OB1", "valor": 890.0, "data_emissao": "31/12/2026", "credor": "1", "nome_credor": "BANCO X SA"}
    a = T.achado("SEI-" + PROC, [_termo(valor=None)], [ob], T.date(2026, 12, 31))
    assert a["sinal"] == "ob_sem_valor_do_termo" and a["grau"] == "medio" and "não bate" not in a["prova"] and a["credor"] == "ALFA LTDA"


def test_sem_numero_o_periodo_separa_os_termos():
    assert len(T.distintos([_termo(numero=None, periodo="04/2021"), _termo(numero=None, periodo="05/2021")])) == 2


def test_data_partida_pela_coluna_estreita_do_quadro():
    """080002/018367/2026 («01/06/202 6 A 30/06/202 6») e 080002/037084/2026 («01/ 11/ 202 6 à 30/ 11/ 202 6»)."""
    assert T._periodo("HEGV 231 01/06/202 6 A 30/06/202 6 R$ 1.672.602, 78") == "06/2026"
    assert T._periodo("HRZ AN 665 01/ 11/ 202 6 à 30/ 11/ 202 6 R$ 2.67 5.12 9,68") == "11/2026"
