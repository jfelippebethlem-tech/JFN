# -*- coding: utf-8 -*-
"""Extrato de TAC no texto de PDF do DOERJ: hífen de quebra ('Con- tas'), letras espaçadas ('PA R T E S')."""
from __future__ import annotations

from tools.doerj_tac_recorrente import extrair_tacs, normalizar

_TX = ("VALOR TOTAL: R$ 782.492,44 (setecentos e oitenta e dois mil). FUNDAMENTO: Decidido no processo "
       "administrativo SEI-080002/013873/2026. DATA DA ASSI- NATURA: 10/07/2026. INSTRUMENTO: Termo de "
       "Apostilamento - Termo de Ajuste de Con- tas nº 604/2026. Processo SEI Nº: SEI-080002/001820/2026 "
       "PA R T E S : Fundação Saúde do Estado do Rio de Janeiro e a empresa INSTI- TUTO DE DESENVOLVIMENTO "
       "PARA EDUCAÇÃO, SAÚDE E INTE- GRAÇÃO SOCIAL - IDESI. OBJETO: retificação do objeto. DATA DE ASSINATURA: "
       "09/07/2026 Id: 2748451")


def test_normaliza_hifen_de_quebra():
    t = normalizar(_TX)
    assert "Ajuste de Contas" in t and "INSTITUTO DE DESENVOLVIMENTO" in t


def test_extrato_da_ses_com_rotulos_partidos_e_NI():
    tx = ("EXTRATO DE TERMO INSTRUMEN TO : Termo de Ajuste de Contas NI 040/2026 PA RTES : Estado do Rio de "
          "Janeiro, através da Secretaria de Estado de Saúde, e Planeta de Itaboraí Ltda. OBJE TO : Prestação "
          "contínua de serviços de limpeza. VA LOR : R$ 149.488.863,38 (cento). PROCESSO Nº SEI - 0 8 0 0 0 1 / "
          "0 11 0 0 3 / 2 0 2 6 Id: 2738859")
    (r,) = extrair_tacs(tx)
    assert r["numero_tac"] == "040/2026"
    assert r["orgao"].startswith("Secretaria de Estado de Saúde")
    assert r["fornecedor"].startswith("Planeta de Itaboraí")
    assert r["valor"] == 149488863.38
    assert r["processo"] == "SEI-080001/011003/2026"


def test_extrai_numero_valor_partes_processo():
    (r,) = extrair_tacs(_TX)
    assert r["numero_tac"] == "604/2026"
    assert r["valor"] is None, "o VALOR antes do INSTRUMENTO é do extrato ANTERIOR — apostilamento não tem valor"
    assert r["orgao"].startswith("Fundação Saúde")
    assert "IDESI" in r["fornecedor"]
    assert r["processo"] == "SEI-080002/001820/2026"


# Página real do D.O. (pub 10100, 30/07/2026): três TACs em sequência. A janela de ±900 dava à CMP o nº e o
# valor da GUERREIRO (2194/2026, R$ 481.505,76) e o processo da PANTHER (017978/2026) — e o sweep SEI foi ler
# o processo errado. Cada extrato só pode enxergar o que vem DEPOIS do seu próprio INSTRUMENTO.
_TRES = ("INSTRUMENTO: Termo de Ajuste de Contas nº 2089/2026. PA R T E S : Fundação Saúde do Estado do Rio de "
         "Janeiro e a empresa PAN- THER HEALTHCARE DO BRASIL LTDA. OBJETO: indenização OPME. VALOR TOTAL: R$ "
         "329.105,00 (trezentos). FUNDAMENTO: Decidido no processo administrativo SEI-080002/017978/2026. DATA DA "
         "ASSINATURA: 27/07/2026. INSTRUMENTO: Termo de Ajuste de Contas nº 2175/2026. PA R T E S : Fundação Saúde "
         "do Estado do Rio de Janeiro e a empresa CMP - CAMPOS CLÍNICA MÉDICA E PEDIÁTRICA LTDA. OBJETO: Te m por "
         "objeto a indenização pela prestação de serviços médicos, para UPA 24h Campos dos Goytacazes. VA - LOR "
         "TOTAL: R$ 534.678,80 (quinhentos). FUNDAMENTO: De- cidido no processo administrativo SEI-080002/018591/2026. "
         "DATA DA ASSINATURA: 27/07/2026. INSTRUMENTO: Termo de Ajuste de Contas nº 2194/2026. PA R T E S : Fundação "
         "Saúde do Estado do Rio de Janeiro e a empresa GUER- REIRO SERVIÇOS MÉDICOS LTDA. OBJETO: serviços médicos, "
         "para UPA 24h Marechal Hermes. VALOR TOTAL: R$ 481.505,76 (quatrocentos). FUNDAMENTO: Decidido no processo "
         "administrativo SEI-080002/018602/2026. DATA DA ASSINATURA: 27/07/2026. Id: 2760001")


def test_tres_extratos_em_sequencia_nao_se_contaminam():
    rs = extrair_tacs(_TRES)
    assert [r["numero_tac"] for r in rs] == ["2089/2026", "2175/2026", "2194/2026"]
    cmp = rs[1]
    assert cmp["fornecedor"].startswith("CMP - CAMPOS")
    assert cmp["valor"] == 534678.80
    assert cmp["processo"] == "SEI-080002/018591/2026"
    assert "UPA 24h Campos" in cmp["objeto"]
    assert rs[0]["processo"] == "SEI-080002/017978/2026" and rs[0]["valor"] == 329105.00
    assert rs[2]["processo"] == "SEI-080002/018602/2026" and rs[2]["valor"] == 481505.76


def test_sem_tac_devolve_vazio():
    assert extrair_tacs("EXTRATO DE CONTRATO nº 1/2026 PARTES: A e B VALOR: R$ 1,00") == []


def test_cnpj_do_extrato_quando_publicado():
    tx = ("EXTRATO DE TERMO INSTRUMENTO: Termo de Ajuste de Contas nº 12/2026 PARTES: Fundação Saúde do Estado do "
          "Rio de Janeiro e a empresa AGILE CORP SERVIÇOS ESPECIALIZADOS LTDA., CNPJ: 00.801.512/0001- 57. "
          "OBJETO: apoio. VALOR: R$ 1,00")
    (r,) = extrair_tacs(tx)
    assert r["cnpj"] == "00801512000157"
    assert extrair_tacs("Termo de Ajuste de Contas nº 1/2026 PARTES: A e B. VALOR: R$ 1,00")[0]["cnpj"] is None


def test_concordancia_processo_x_credor_siafe_mede_o_extrator():
    """O controle externo que pegou o defeito da janela: processo do TAC → credor da OB (nome por tokens)."""
    import sqlite3
    from tools.doerj_tac_recorrente import concordancia_siafe
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE doerj_tac (fornecedor TEXT, processo TEXT);
        CREATE TABLE ob_orcamentaria_siafe (processo TEXT, nome_credor TEXT);
        INSERT INTO doerj_tac VALUES ('CMP - CAMPOS CLÍNICA MÉDICA E PEDIÁTRICA LTDA', 'SEI-080002/018591/2026'),
                                     ('PANTHER HEALTHCARE DO BRASIL LTDA', 'SEI-080002/017978/2026'),
                                     ('GUERREIRO SERVIÇOS MÉDICOS LTDA', 'SEI-080002/000001/2026');
        INSERT INTO ob_orcamentaria_siafe VALUES ('SEI-080002/018591/2026', 'CMP CAMPOS CLINICA MEDICA E PEDIATRICA'),
                                                ('SEI-080002/017978/2026', 'PANTHER HEALTHCARE BRASIL DISTRIBUIDORA'),
                                                ('SEI-080002/000001/2026', 'MAIS CLEAN AMBIENTAL E CONSULTORIA LTDA');
    """)
    assert concordancia_siafe(con) == {"com_ob": 3, "batem": 2, "taxa": 0.667}
    vazio = sqlite3.connect(":memory:")
    vazio.execute("CREATE TABLE doerj_tac (fornecedor TEXT, processo TEXT)")
    assert concordancia_siafe(vazio)["taxa"] is None


# Layout da SEEDUC (pub 5929, 10/09): caixa alta, "por intermédio da", CNPJ colado ao nome e a frase
# "OBJETO: Termo de Ajuste de Contas tem por objeto…" — a menção dentro do OBJETO partia o extrato e
# fabricava uma linha fantasma sem fornecedor com o valor e o processo (R$ 15,6 mi da AGILE).
_SEEDUC = ("EXTRATO DE TERMO INSTRUMEN TO : Termo de Ajuste de Contas nº 06/2026 PA RTES : O ESTADO DO RIO DE "
           "JANEIRO, POR INTERMÉDIO DA SECRETARIA DE ESTADO DE EDUCAÇÃO, E A EMPRESA AGILE CORP SERVIÇOS "
           "ESPECIALIZADOS LTDA. CNPJ: 00.801.512/0001-57 OBJE TO : Termo de Ajuste de Contas tem por objeto "
           "regularizar pendência de valores em aberto pela prestação do serviço de limpeza. VALOR: R$ "
           "15.648.509,04 (quinze milhões). PROCESSO ADMINISTRATIVO Nº SEI-030001/040129/2026. Id: 2745992")


def test_mencao_dentro_do_objeto_nao_abre_extrato_e_caixa_alta_separa_as_partes():
    (r,) = extrair_tacs(_SEEDUC)
    assert r["numero_tac"] == "06/2026"
    assert r["orgao"] == "SECRETARIA DE ESTADO DE EDUCAÇÃO"
    assert r["fornecedor"] == "AGILE CORP SERVIÇOS ESPECIALIZADOS LTDA"
    assert r["cnpj"] == "00801512000157"
    assert r["valor"] == 15648509.04
    assert r["processo"] == "SEI-030001/040129/2026"


def test_orgao_com_e_no_nome_nao_gruda_na_empresa():
    def partes(p):
        (r,) = extrair_tacs(f"INSTRUMENTO: Termo de Ajuste de Contas nº 1/2026. PARTES: {p}. OBJETO: serviço. VALOR: R$ 1,00")
        return r["orgao"], r["fornecedor"], r["cnpj"]
    assert partes("SECRETARIA DE ESTADO DE DESENVOLVIMENTO SOCIAL E DIREITOS HUMANOS E A EMPRESA CM DISTRIBUIDORA, SERVIÇOS E LOCAÇÕES LTDA, "
                  "inscrita no CNPJ: 26.725.081/0001-80") == (
        "SECRETARIA DE ESTADO DE DESENVOLVIMENTO SOCIAL E DIREITOS HUMANOS", "CM DISTRIBUIDORA, SERVIÇOS E LOCAÇÕES LTDA", "26725081000180")
    assert partes("Secretaria de Estado de Desenvolvimento Social e Direitos Humanos (SEDSODH) e Associação Lar Santa Catarina")[1] == "Associação Lar Santa Catarina"
    # controle negativo: o " e " do nome da EMPRESA não é corte
    assert partes("Fundação Saúde do Estado do Rio de Janeiro e a CARDIOMED SERV. DE LOC. E MANUT. LTDA")[1] == "CARDIOMED SERV. DE LOC. E MANUT. LTDA"


def test_rotulo_partido_com_hifen_e_cnpj_que_e_do_orgao():
    (a,) = extrair_tacs("INSTRUMENTO: Termo de Ajuste de Contas nº 429/2022. PA R - TES:Fundação Saúde do Estado do Rio de Janeiro e a empresa "
                        "CLÍNICA DR GABRIEL MASSOT EIRELI. OBJE - TO: indenização. VA - LOR: R$ 559.680,00")
    assert (a["fornecedor"], a["objeto"], a["valor"]) == ("CLÍNICA DR GABRIEL MASSOT EIRELI", "indenização.", 559680.0)
    (b,) = extrair_tacs("INSTRUMENTO: Termo de Ajuste de Contas nº 02/2025. PA RTES Secretaria de Estado de Desenvolvimento Social e Direitos Humanos "
                        "e a empresa O UNIVERSITÁRIO RESTAURANTE LTDA, inscrita no CNPJ/MF n° 01.646.611/0003-36. OBJE TO : quentinhas")
    assert (b["fornecedor"], b["cnpj"]) == ("O UNIVERSITÁRIO RESTAURANTE LTDA", "01646611000336")
    pm = "Termo de Ajuste de Contas nº 1/2026. PARTES: Estado do Rio de Janeiro, pela Secretaria de Estado de Polícia Militar, inscrita no CNPJ 32.690.668/0001-02 e a empresa NOAH TERAPIAS LTDA"
    assert extrair_tacs(pm + ", inscrita no CNPJ sob o nº 46.133.301/0001-94. OBJETO: x")[0]["cnpj"] == "46133301000194"
    assert extrair_tacs(pm + ". OBJETO: x")[0]["cnpj"] is None
    # a palavra «partes» no meio da frase não é rótulo
    assert extrair_tacs("Termo de Ajuste de Contas nº 3/2026 acordado entre as partes para regularizar o débito. VALOR: R$ 1,00")[0]["fornecedor"] is None


def test_objeto_que_repete_o_termo_despacho_e_apuracao():
    (a,) = extrair_tacs("INSTRUMENTO: Termo de Ajuste de Contas e Quitação nº 04/2024. PARTES: O Estado do Rio de Janeiro, por intermédio da Secretaria de "
                        "Estado de Educação, e a empresa AGILE CORP LTDA., CNPJ: 00.801.512/0001-57. OBJETO: Este TERMO DE AJUSTE DE CONTAS tem por objeto "
                        "regularizar pendência. VALOR: R$ 5.611.584,09")
    assert (a["numero_tac"], a["fornecedor"], a["valor"]) == ("04/2024", "AGILE CORP LTDA", 5611584.09)
    (b,) = extrair_tacs("RECONHEÇO a dívida, via Termo de Ajuste de Contas - TAC, em favor da empresa INTELIGENCIA ARTIFICIAL LTDA, antiga INVESTIPLAN, no valor R$ 13.099.965,29")
    assert (b["fornecedor"], b["valor"]) == ("INTELIGENCIA ARTIFICIAL LTDA", 13099965.29)
    assert extrair_tacs("despesas a pagar referentes ao Termo de Ajuste de Contas (TAC) junto à empresa diversas, no valor total de R$ 108.697.340,95") == []
    assert extrair_tacs("Termo de Ajuste de Contas nº 5/2026 PARTES: justas e acordadas, assinam o presente. VALOR: R$ 1,00")[0]["fornecedor"] is None
    assert extrair_tacs("Termo de Ajuste de Contas nº 6/2026 PARTES: SES e a sociedade empresária GÉRANCE CONSULTORIA LTDA. VALOR: R$ 1,00")[0]["fornecedor"] == "GÉRANCE CONSULTORIA LTDA"


def test_nao_toma_valor_do_contrato_vizinho_quando_a_coluna_acaba():
    """25/12/2026: página do DOERJ em que o extrato do TAC é cortado no fim da coluna e o que vem é outro contrato.
    O extrator dava ao TAC da GPC os R$ 13.459.028,54 e o processo do aditivo da DUC GÁS."""
    t = ("I N S T R U M E N TO : Termo de Ajuste de Contas nº 1987/2025. PA R T E S :\nFundação Saúde do Estado do Rio de "
         "Janeiro e a empresa GPC SO-\nLUÇÕES EM SAÚDE LTDA. O B J E TO : Tem por objeto a indenização\npela prestação de "
         "serviços médicos, para o Hospital Estadual Dr. Ri-\nSECRETARIA DE ESTADO DE SAÚDE\nFUNDAÇÃO SAÚDE DO ESTADO DO RIO "
         "DE JANEIRO\nE X T R ATO S DE TERMOS ADITIVOS\nI N S T R U M E N TO : 1º Termo Aditivo ao Contrato n° 456/2024.\n"
         "PA R T E S : Fundação Saúde do Estado do Rio de Janeiro e a DUC\nGÁS GASES MEDICINAIS E INDUSTRIAIS LTDA.\n"
         "VALOR TOTAL: R$ 13.459.028,54 (treze milhões).\nDATA DA ASSINATURA: 02/12/2025.\nPROCESSO Nº SEI-080002/000801/2024.\n")
    x, = extrair_tacs(t)
    assert "GPC" in x["fornecedor"]
    assert (x["valor"], x["processo"], x["data_assinatura"]) == (None, None, None)


def test_valor_total_sem_cifrao_e_data_com_digitos_espacados():
    t = ("INSTRUMENTO: Termo de Ajuste de Contas nº 1226/2025. PA R T E S :\nFundação Saúde do Estado do Rio de Janeiro e a "
         "empresa ELMED\nHOSPITALAR LTDA. OBJETO: Tem por objeto a indenização pela\nprestação de serviços de fornecimento de "
         "OPME, no período de 01/06/2025 à 29/06/2025. VALOR TOTAL: 19.760,00\nDATA DA ASSINATURA:\n11 / 1 2 / 2 0 2 5 .\n"
         "I N S T R U M E N TO : 2° Termo Aditivo ao Contrato n° 419/2024. VALOR TOTAL: R$ 2.740.182,68\n")
    x, = extrair_tacs(t)
    assert x["valor"] == 19760.0
    assert x["data_assinatura"] in ("11/12/2025", "2025-12-11")


def test_objeto_longo_nao_perde_o_valor_que_vem_depois():
    unidades = "Hospital Estadual dos Lagos Nossa Senhora de Nazareth - HELAGOS, " * 30
    t = ("INSTRUMENTO: Termo de Ajuste de Contas nº 4217/2026. PARTES: Fundação Saúde do Estado do Rio de Janeiro e a empresa "
         f"NUTRIMED ALIMENTAÇÃO INDUSTRIAL LTDA. OBJETO: Tem por objeto a indenização pelo fornecimento de alimentação, para {unidades}"
         "no período de 01/10/2026 a 31/10/2026. VALOR TOTAL: R$ 9.859.542,63. PROCESSO Nº SEI-080002/036236/2026.\n")
    x, = extrair_tacs(t)
    assert x["valor"] == 9859542.63 and x["processo"].endswith("080002/036236/2026")


def test_valor_citado_no_objeto_nao_vira_o_valor_do_termo():
    """25/12/2026: três meses num termo só; ficava o primeiro valor, e os outros meses saíam como «pagos sem termo»."""
    from tools.doerj_tac_recorrente import extrair_tacs
    base = ("INSTRUMENTO: Termo de Ajuste de Contas nº 36/2024. PARTES: SECRETARIA DE ESTADO DE SAÚDE e a empresa MENDES REFEIÇÕES LTDA. "
            "OBJETO: Preparo de quentinhas, no período de 01/03/2024 à 31/03/2024, NF 27099 no valor de R$ 314.960,00 (trezentos), e no período "
            "de 01/04/2024 à 30/04/2024, NF 27556 no valor de R$ 304.800,00 (trezentos), conforme processo de origem. {} "
            "DATA DE ASSINATURA: 12/09/2024. PROCESSO Nº SEI-310001/001769/2024. Id: 1")
    for rotulo in ("VALOR TOTAL: R$ 619.760,00 (seiscentos).", "VA LOR : R$ 619.760,00.",
                   "VA LOR : Dá-se a este Termo de Ajuste o valor total de R$ 619.760,00 (seiscentos)."):
        t = extrair_tacs(base.format(rotulo))[0]
        assert t["valor"] == 619760.0, rotulo
        assert "30/04/2024" in t["objeto"] and t["objeto"].endswith("conforme processo de origem."), t["objeto"]
        assert (t["processo"], t["data_assinatura"]) == ("SEI-310001/001769/2024", "12/09/2024")
    assert extrair_tacs(base.format(""))[0]["valor"] == 314960.0            # sem rótulo, vale o citado


# 26/12/2026: o termo pago por DUAS notas fiscais. O leitor ficava com o valor da primeira e o termo saía pela metade
# (extratos reais, publicações 135506 e 134790).
_LOCASEM = ("INSTRUMENTO: Termo de Ajuste de Contas nº 25/2024. PA R T E S : SECRETARIA DE ESTADO DE DESENVOLVIMENTO SO- CIAL E "
            "DIREITOS HUMANOS e a empresa LOCASEM SERVIÇOS DE LIMPEZA MANUTENÇÃO E ALIMENTAÇÃO LTDA, inscrita no CNPJ/MF nº "
            "28.165.513/0001/71. OBJETO: Aquisição de insumos (cesta básica). VA L O R : Nota Fiscal n° 0000755 (documento SEI ID "
            "70027374), no valor de R$ 603.738,42 (seiscentos e três mil) e a Nota Fiscal nº 0000756 (documento SEI ID 70027377), no "
            "valor de R$ 603.894,91 (seiscentos e três mil). DATA DE ASSINATURA: 18/07/2024. FUNDAMENTO LEGAL: Decreto 47.283. "
            "PROCESSO Nº SEI-310001/000626/2024. Id: 2580986")
_SAN_MARINO = ("Termo de Ajuste de Contas nº 27/2024.PA R T E S : SECRETARIA DE ESTADO DE DESENVOLVIMENTO SOCIAL E DIREITOS HUMANOS e a "
               "empresa SAN MARINO COMÉRCIO E SER- VIÇOS LTDA, inscrita no CNPJ/MF nº 44.548.400/0001-01. OBJETO: Aquisição de insumos "
               "(kit higiene). DATA DE ASSINATURA: 23/07/2024. VALOR : Nota Fiscal n° 000.000.055 (documento SEI ID 70252109), no valor "
               "de R$ 390.000,00 (trezentos) e Nota Fis- cal n° 000.000.056 (documento SEI ID 70250932 ), no valor de R$ 395.700,00 "
               "(trezentos). FUNDAMENTO LEGAL: Decreto. PROCESSO Nº SEI-310001/000627/2024. Id: 2581893")


def _com_valor(campo: str) -> str:
    return ("INSTRUMENTO: Termo de Ajuste de Contas nº 1/2024. PARTES: Fundação Saúde do Estado do Rio de Janeiro e a empresa ALFA LTDA. "
            f"OBJETO: serviço. {campo} FUNDAMENTO: SEI-080002/000001/2024. DATA DA ASSINATURA: 01/07/2024. Id: 1")


def _valor(campo: str):
    (r,) = extrair_tacs(_com_valor(campo))
    return r["valor"]


def test_duas_notas_fiscais_somam():
    assert extrair_tacs(_LOCASEM)[0]["valor"] == 1207633.33
    assert extrair_tacs(_SAN_MARINO)[0]["valor"] == 785700.00


def test_valor_unico_fica_como_estava():
    assert _valor("VALOR: R$ 1.483.101,71 (um milhão).") == 1483101.71


def test_total_seguido_das_notas_nao_soma_de_novo():
    assert _valor("VALOR: R$ 300,00 (trezentos), sendo Nota Fiscal nº 1 no valor de R$ 100,00 e Nota Fiscal nº 2 no valor de R$ 200,00.") == 300.0


def test_notas_seguidas_do_total_valem_o_total():
    assert _valor("VALOR: Nota Fiscal nº 1 no valor de R$ 100,00 e Nota Fiscal nº 2 no valor de R$ 200,00, totalizando R$ 300,00.") == 300.0


def test_glosa_e_retencao_nao_somam():
    assert _valor("VALOR: R$ 1.000,00 (mil reais), já deduzida a glosa de R$ 50,00.") == 1000.0


def test_total_declarado_no_fim_e_soma_dos_anteriores():
    # publicação 228172 (real): exercício de 2022 + exercício de 2021 «perfazendo ao valor total de»
    assert _valor("VALOR DOS SERVIÇOS: R$ 4.402,94 decorrentes do exercício 2022 (TAC) e o valor de R$ 2.357,04 decorrentes do exercício "
                  "2021 (DEA), perfazendo ao valor total de R$ 6.759,98.") == 6759.98


def test_valor_de_outro_ato_no_mesmo_campo_nao_soma():
    # publicação 176070 (real): o PDF colou o fim de um registro de preços depois do valor do termo
    assert _valor("VALOR TOTAL: R$ 12.029,90 (doze mil). trumento no DOERJ. VALOR TOTAL REGISTRADO R$ 2.070.000,00 (dois milhões).") == 12029.90


def test_errata_vale_o_leia_se():
    # publicações 201863 e 226104 (reais): saía o valor que a própria errata corrige
    (r,) = extrair_tacs("Termo de Ajuste de Contas nº 011/2023 Onde Se Lê: \"..VALOR: Dá-se a este Termo de Ajuste o valor de R$ 541.660,80 "
                        "(quinhentos)...\" Leia-Se: \".... VALOR: Dá-se a este Termo de Ajuste o valor de R$ 35.280,00 (trinta)...\" Processo nº "
                        "SEI-310003/001096/2022. Id: 1")
    assert r["valor"] == 35280.0
    (r,) = extrair_tacs("Termo de Ajuste de Contas nº 001/2022. Onde se lê: VALOR: R$ 276.886,23 (duzentos). Leia-se: VALOR: 276.882,32 "
                        "(duzentos). Id: 1")
    assert r["valor"] == 276882.32


def test_cifrao_repetido_e_acento_solto_do_pdf():
    # publicações 48616, 112689 e 40206 (reais): o termo ficava sem valor; na 175799 valia a primeira nota do objeto
    assert _valor("VALOR TOTAL: R$ R$ 1.394.457,46 (um milhão).") == 1394457.46
    assert _valor("VALOR TOTAL: R$ Á 51.000,00 (cinquenta).") == 51000.0
    assert _valor("VA - Á LOR TOTAL: R$ 777.939,70 (setecentos).") == 777939.70
    assert _valor("Documento de Cobrança nº 13070, no valor de R$ 243.449,89, e nº 13083, no valor de R$ 243.603,02. VA LOR : Dá-se a este "
                  "Termo de Ajuste o valor total de R$ R$ 487.052,91 (quatrocentos).") == 487052.91
