# -*- coding: utf-8 -*-
"""Cada regra com um caso que acende e outro que não pode acender (25/12/2026)."""
import sqlite3
from datetime import date

import pytest

from compliance_agent import tac_irregularidades as T

OBJ = "Tem por objeto a indenização pela prestação de serviços de {s}, para o {u}, no período de 01/{m}/{a} a 28/{m}/{a}, conforme solicitado"


@pytest.fixture()
def con():
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE doerj_tac(data_doe, numero_tac, orgao, fornecedor, cnpj, valor REAL, processo, objeto, data_assinatura);
      CREATE TABLE ob_orcamentaria_siafe(processo, numero_ob, data_emissao, valor REAL, credor, nome_credor, competencia, ug_emitente,
        status, status_envio, tipo_regularizacao);
      CREATE TABLE contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo, fornecedor, valor_contrato);
      CREATE TABLE receita_credor(cnpj, abertura_empresa);
      CREATE TABLE sancoes_federais(cadastro, cpf_cnpj, nome, categoria, data_inicio, data_fim, orgao, uf, fundamentacao, abrangencia,
        esfera_sancionador, data_publicacao);""")
    return c


def tac(c, n, valor, *, emp="ALFA SERVICOS LTDA", cnpj="11111111000191", s="informática", u="Hospital Estadual Getúlio Vargas - HEGV", m="04", a="2026",
        doe="2026-06-10", ass="01/06/2026", obj=None, num=None):
    c.execute("INSERT INTO doerj_tac VALUES (?,?,?,?,?,?,?,?,?)", (doe, num or f"{n}/2026", "Fundação Saúde do Estado do Rio de Janeiro", emp, cnpj, valor,
                                                                 f"SEI-080002/{n:06d}/2026", obj or OBJ.format(s=s, u=u, m=m, a=a), ass))


def ob(c, n, valor, dia="10/06/2026", *, num="2026OB1", cnpj="11111111000191", nome="ALFA SERVICOS LTDA", comp="04/2026", envio="Processado e Pago"):
    c.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (f"SEI-080002/{n:06d}/2026", num, dia, valor, cnpj, nome, comp, "294200", "Contabilizado", envio, ""))


def regras(c):
    ts = T.termos(c)
    p = T.pagamentos(c, {t["processo"] for t in ts})
    return {a["regra"]: a for a in T.repetidos(ts, p) + T.do_processo(ts, p) + T.divida_antiga(ts) + T.contrato_vigente(c, ts) + T.da_empresa(c, ts)}


def test_mesmo_valor_em_dois_processos_pagos(con):
    tac(con, 1, 59425.0)
    tac(con, 2, 59425.0)
    ob(con, 1, 59425.0)
    assert "pago_em_dobro" not in regras(con)                       # o segundo ainda não foi pago
    ob(con, 2, 59425.0, num="2026OB2", envio="Erro no Pagamento")
    assert "pago_em_dobro" not in regras(con)                       # devolvida pelo banco não é paga
    ob(con, 2, 59425.0, num="2026OB3")
    assert regras(con)["pago_em_dobro"]["valor"] == 59425.0


_COM_DIAS = ("Tem por objeto a indenização pela prestação de serviços de informática, para o Hospital Estadual Getúlio Vargas - HEGV, "
             "no período de {} {} {}, conforme solicitado e comprovado")


@pytest.mark.parametrize("p1, p2, acusa", [
    (("01/04/2026", "a", "05/04/2026"), ("06/04/2026", "a", "30/04/2026"), False),      # 4ID no Hemorio: um segue o outro
    (("01/04/2026", "à", "12/04/2026"), ("01/04/2026", "a", "30/04/2026"), True),       # Conserv em Queimados: 12 dias em comum
    (("01/04/2026", "a", "15/04/2026"), ("15/04/2026", "a", "30/04/2026"), True),       # um dia em comum basta
])
def test_dias_que_nao_se_cruzam_nao_sao_dois_termos(con, p1, p2, acusa):
    tac(con, 1, 1000.0, obj=_COM_DIAS.format(*p1))
    tac(con, 2, 3000.0, obj=_COM_DIAS.format(*p2))
    assert ("dois_termos_no_mes" in regras(con)) is acusa


def test_dias_separados_de_mesmo_valor_nao_sao_pagamento_em_dobro(con):
    for n, dias in ((1, ("01/04/2026", "a", "15/04/2026")), (2, ("16/04/2026", "a", "30/04/2026"))):
        tac(con, n, 59425.0, obj=_COM_DIAS.format(*dias))
        ob(con, n, 59425.0, num=f"2026OB{n}")
    assert "pago_em_dobro" not in regras(con)


def test_meses_ou_unidades_diferentes_nao_repetem(con):
    tac(con, 1, 59425.0)
    tac(con, 2, 59425.0, m="05")
    tac(con, 3, 59425.0, u="Hospital Estadual Carlos Chagas - HECC")
    for n in (1, 2, 3):
        ob(con, n, 59425.0)
    assert not {"pago_em_dobro", "dois_termos_no_mes"} & set(regras(con))


def test_republicacao_do_mesmo_termo_conta_uma_vez(con):
    tac(con, 1, 59425.0)
    tac(con, 1, 59425.0, doe="2026-06-20")
    assert len(T.termos(con)) == 1


def test_republicacao_com_outro_numero_conta_uma_vez(con):
    tac(con, 1, 178052.94, num="026/2025", emp="MEDSUR COMÉRCIO LTDA")
    tac(con, 1, 178052.94, num="567/2025", emp="MED-SUR COM. LTDA", doe="2026-07-20")
    assert len(T.termos(con)) == 1
    tac(con, 1, 178052.94, num="568/2025", emp="MEDSUR COMÉRCIO LTDA", m="05")                             # outro mês é outro termo
    tac(con, 1, 178052.94, num="569/2025", emp="BETA LTDA")
    assert len(T.termos(con)) == 3


def test_meses_pagos_sem_termo(con):
    tac(con, 1, 300000.0)
    ob(con, 1, 300000.0)
    ob(con, 1, 900000.0, num="2026OB2", cnpj="22222222000191", nome="OUTRA LTDA", comp="05/2026")     # outra empresa: não conta
    assert "meses_sem_termo" not in regras(con)
    ob(con, 1, 310000.0, num="2026OB3", comp="05/2026")
    a = regras(con)["meses_sem_termo"]
    assert a["valor"] == 310000.0 and "05/2026" in a["texto"]


def test_pago_antes_de_assinar(con):
    tac(con, 1, 1000.0)
    ob(con, 1, 1000.0, "31/05/2026")
    assert "pago_sem_assinatura" in regras(con)
    con.execute("UPDATE ob_orcamentaria_siafe SET data_emissao = '01/06/2026'")
    assert "pago_sem_assinatura" not in regras(con)


def test_divida_com_mais_de_cinco_anos(con):
    tac(con, 1, 14e6, obj="Reconhecimento de que a empresa prestou os serviços nos períodos de 01 a 31/01/2019 e de 01 a 28/02/2019", ass="23/07/2025")
    a = regras(con)["divida_antiga"]
    assert "02/2019" in a["texto"]
    con.execute("UPDATE doerj_tac SET data_assinatura = '10/01/2024'")
    assert "divida_antiga" not in regras(con)


def _serie(con, valores):
    for i, v in enumerate(valores, 1):
        tac(con, i, v, m=f"{i:02d}")
    return T.valor_saltou(T.termos(con))


def test_mensalidade_que_sobe_de_patamar(con):
    (a,) = _serie(con, [1000.0, 1000.0, 1010.0, 1600.0, 1600.0, 1600.0, 1600.0])
    assert a["valor"] == 2400.0 and len(a["termos"]) == 5 and "aumento de 60%" in a["texto"] and a["nivel"] == "medio"


@pytest.mark.parametrize("valores", [
    [1000.0, 1000.0, 1000.0, 1080.0, 1080.0, 1080.0],          # reajuste anual
    [1000.0, 1400.0, 900.0, 1600.0, 1300.0, 1700.0],           # serviço por produção
    [1600.0, 1600.0, 1600.0, 1000.0, 1000.0, 1000.0],          # caiu
    [1000.0, 1000.0, 1000.0, 1600.0, 1000.0, 1000.0]])         # um mês fora da curva
def test_mensalidade_que_nao_mudou_de_patamar(con, valores):
    assert _serie(con, valores) == []


def test_contrato_so_e_vigente_quando_cita_a_unidade(con):
    tac(con, 1, 1000.0, s="limpeza hospitalar")
    con.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','LIMPEZA HOSPITALAR NAS UNIDADES','01/01/2026','31/12/2026','Ativo','1','p')")
    r = regras(con)
    assert "contrato_paralelo" in r and "contrato_vigente" not in r
    con.execute("UPDATE contratos_tcerj SET objeto = 'LIMPEZA HOSPITALAR NO HOSPITAL ESTADUAL GETULIO VARGAS'")
    assert "contrato_vigente" in regras(con)
    con.execute("UPDATE contratos_tcerj SET vig_fim = '10/04/2026'")
    assert not {"contrato_paralelo", "contrato_vigente"} & set(regras(con))


def test_upa_i_nao_e_a_upa_ii(con):
    tac(con, 1, 1000.0, s="apoio assistencial", u="UPA 24h Campo Grande I")
    con.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','APOIO ASSISTENCIAL - UPA CAMPO GRANDE II','01/01/2026','31/12/2026','Ativo','1','p')")
    assert "contrato_vigente" not in regras(con)
    con.execute("UPDATE contratos_tcerj SET objeto = 'APOIO ASSISTENCIAL - UPA CAMPO GRANDE I'")
    assert "contrato_vigente" in regras(con)


def test_nome_da_unidade_tem_de_vir_inteiro(con):
    tac(con, 1, 1000.0, s="limpeza", u="Hospital Estadual Ricardo Cruz")
    con.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','LIMPEZA NAS UPAS DE SANTA CRUZ, IRAJÁ E RICARDO DE ALBUQUERQUE','01/01/2026','31/12/2026','Ativo','1','p')")
    assert "contrato_vigente" not in regras(con)
    con.execute("UPDATE contratos_tcerj SET objeto = 'LIMPEZA NO HOSPITAL ESTADUAL DR. RICARDO CRUZ'")
    assert "contrato_vigente" in regras(con)


def test_fundacao_saude_nao_e_unidade():
    assert T._rx_unidade("FUNDACAO SAUDE") is None
    assert T._rx_unidade("UPA 24H CAMPO GRANDE I").search("UPA CAMPO GRANDE I, IRAJA")


def test_sancao_so_quando_alcanca_o_estado(con):
    tac(con, 1, 1000.0)
    con.execute("INSERT INTO sancoes_federais VALUES ('CNEP','11111111000191','ALFA','Publicação extraordinária da decisão condenatória','2021-01-01',NULL,"
                "'Petróleo Brasileiro S.A.','','LEI 12846',NULL,'FEDERAL',NULL)")
    assert "sancionada" not in regras(con)                          # publicação não impede contratar
    con.execute("INSERT INTO sancoes_federais VALUES ('CEIS','11111111000191','ALFA','Declaração de Inidoneidade sem prazo determinado','2022-10-07',NULL,"
                "'Controladoria Geral do Estado do Rio de Janeiro - CGE-RJ','RJ','LEI 8666 - ART. 88, II','Na Esfera e no Poder do órgão sancionador','ESTADUAL','2022-10-07')")
    assert "CGE-RJ" in regras(con)["sancionada"]["texto"]


def test_empresa_nova(con):
    tac(con, 1, 1000.0)
    con.execute("INSERT INTO receita_credor VALUES ('11111111000191','2025-12-01')")
    assert "empresa_nova" in regras(con)
    con.execute("UPDATE receita_credor SET abertura_empresa = '2020-12-01'")
    assert "empresa_nova" not in regras(con)


def test_datas():
    assert T._dia("05/03/2026") == T._dia("2026-03-05") == date(2026, 3, 5) and T._dia("") is None


def test_rota_sem_arquivo_diz_indisponivel_e_com_arquivo_da_rotulo(tmp_path, monkeypatch, con):
    import json

    from rotas import achados as R
    monkeypatch.setattr(R, "RAIZ", tmp_path)
    vazio = json.loads(R.api_doerj_tac_irregularidades().body)
    assert vazio["estado"] == "INDISPONIVEL" and vazio["itens"] == []
    from compliance_agent.tac_irregularidades import FORCA, NIVEL, ROTULO, apurar
    monkeypatch.setattr(T, "com_cnpj", lambda c, ts: None)            # o cadastro da Receita não existe nesta base de teste
    assert set(ROTULO) == set(NIVEL) and set(NIVEL.values()) == set(FORCA)
    tac(con, 1, 9000.0)
    tac(con, 2, 9000.0)
    ob(con, 1, 9000.0)
    ob(con, 2, 9000.0)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "tac_irregularidades.json").write_text(json.dumps(apurar(con)))
    d = json.loads(R.api_doerj_tac_irregularidades().body)
    x = next(i for i in d["itens"] if i["irregularidade"] == "Pago duas vezes")
    assert x["forca"] == "Forte" and x["n"] == 2 and len(x["processos"].split(", ")) == 2 and d["total"] == len(d["itens"])


@pytest.mark.parametrize("obj", [
    "limpeza escolar após o termo da vigência do Contrato SEEDUC nº 10/2018",                                      # AGILE CORP, 030029/010781/2023
    "obras emergenciais em janeiro de 2021, calamidade declarada pelo Decreto Estadual nº 12/2011",                # Habittare, 170002/002054/2022
    "após o termo da vigência dos contratos SEEDUC nº 09/2018 (lote 02), 10/2018 (lote 03) e 32/2019 (lote 04)",      # 030029/015396/2023
    "serviço prestado na forma do Contrato 09/2018 e do Termo Aditivo n° 03/2017"])
def test_numero_de_contrato_ou_decreto_nao_e_data_do_servico(con, obj):
    tac(con, 1, 2e6, obj=obj, ass="24/11/2023")
    assert "divida_antiga" not in regras(con)


def test_datas_do_servico_por_extenso_e_da_nota():
    assert T._meses_citados("serviço em janeiro de 2021") == [2021 * 12]
    assert T._meses_citados("Nota Fiscal 423 de 28/08/2017") == [2017 * 12 + 7]                                   # Granrio, 490002/001752/2024
    assert T._meses_citados("competência 08/2017") == [2017 * 12 + 7]


def test_competencia_posterior_ao_pagamento_e_ano_digitado_errado(con):
    """SIAFE, 2025OB00452: paga em 01/04/2025 com competência 11/2025; o termo é de 10/2024."""
    tac(con, 1, 300000.0, m="10", a="2024", ass="10/03/2025")
    ob(con, 1, 300000.0, "01/04/2025", comp="10/2025")
    assert "meses_sem_termo" not in regras(con)
    ob(con, 1, 310000.0, "01/04/2025", num="2025OB452", comp="11/2025")
    assert "11/2024" in regras(con)["meses_sem_termo"]["texto"]


def test_a_rota_diz_que_os_valores_nao_se_somam(monkeypatch, tmp_path):
    """25/12/2026: o painel somava os tipos e mostrava R$ 1,08 bilhão, com termo repetido e caso ainda a conferir."""
    import json

    import rotas.achados as R
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "tac_irregularidades.json").write_text(json.dumps(
        {"gerado_em": "x", "cobertura": {}, "por_regra": {"pago_em_dobro": {"casos": 1, "valor": 5.0}}, "achados": []}))
    monkeypatch.setattr(R, "RAIZ", tmp_path)
    d = json.loads(R.api_doerj_tac_irregularidades().body)
    assert d["nao_somar"] == ["valor"] and "não se somam" in d["nota"]


def test_punicao_posterior_ao_servico_nao_e_forte(con):
    """25/12/2026: a punição que começa depois do serviço não o alcança; a que já valia antes dele, sim (Judkal e IASE)."""
    tac(con, 1, 1000.0)
    ini = T.termos(con)[0]["periodo"][1] + 1
    con.execute("INSERT INTO sancoes_federais VALUES ('CEIS','11111111000191','ALFA','Declaração de Inidoneidade sem prazo determinado',?,NULL,"
                "'Controladoria-Geral da União','DF','LEI 8666 - ART. 87, IV','Todas as Esferas em todos os Poderes','FEDERAL',NULL)",
                (f"{ini // 12}-{ini % 12 + 1:02d}-01",))
    r = regras(con)
    assert "sancionada" not in r and r["sancionada_depois"]["nivel"] == "a_conferir"
    # IASE: havia um impedimento anterior, e a regra parava na punição mais nova, que era a primeira da lista
    con.execute("INSERT INTO sancoes_federais VALUES ('CEIS','11111111000191','ALFA','Declaração de Inidoneidade sem prazo determinado','2022-10-07',NULL,"
                "'Controladoria-Geral da União','DF','LEI 8666 - ART. 87, IV','Todas as Esferas em todos os Poderes','FEDERAL',NULL)")
    assert "sancionada" in regras(con)


@pytest.mark.parametrize("texto,esperado", [
    ("LOCACAO DE VAN. PERIODO: 01 A 28 DE FEVEREIRO DE 2026.", (2026 * 12 + 1, 2026 * 12 + 1)),
    ("PERIODO: 01 A 30 DE ABRIL DE 2026 E 01 A 31 DE MAIO DE 2026.", (2026 * 12 + 3, 2026 * 12 + 4)),
    ("PARA UPA 24H MESQUITA, NO PERIODO DE JANEIRO/2022, CONFORME SOLICITADO", (2022 * 12, 2022 * 12)),
    ("NOS MESES DE FEVEREIRO A JUNHO/2024.", (2024 * 12 + 1, 2024 * 12 + 5)),
    ("NO PERIODO DE 18 DE DEZEMBRO DE 2020 A 17 DE JANEIRO DE 2021", (2020 * 12 + 11, 2021 * 12)),
    ("NO PERIODO DE 01/05/2026 A 31//07/2026, CONFORME", (2026 * 12 + 4, 2026 * 12 + 6)),
    ("AOS MESES DE JANEIRO, FEVEREIRO E JUNHO DE 2023", None),                    # houve buraco: não inventar os meses do meio
    ("NO PERIODO DE MARCO E MAIO/2026.", None),
    ("NOS TERMOS DA PORTARIA GM/MS 1.135/2023", None),
    ("NO PERIODO DE 1O A 28 DE FEVEREIRO/2025, APOS O FIM DA VIGENCIA CONTRATUAL, " + "X" * 200, (2025 * 12 + 1, 2025 * 12 + 1)),
])
def test_periodo_por_extenso(texto, esperado):
    from compliance_agent import tac_pago as TP
    assert TP._periodo(texto) == esperado


def test_ano_errado_no_extrato_nao_e_atraso(con):
    tac(con, 1, 1000.0, m="01", a="2025", doe="2026-03-10", ass="01/03/2026")
    ob(con, 1, 1000.0, "07/04/2026", comp="01/2026")
    assert "pago_com_atraso" not in regras(con)
    con.execute("UPDATE ob_orcamentaria_siafe SET competencia = '04/2026'")
    assert "pago_com_atraso" in regras(con)


def test_data_do_material_descartado_nao_e_a_do_servico(con):
    """PVAX, 080001/019310/2025: material de 2020 descartado em março de 2025."""
    tac(con, 1, 25452.69, obj="Prestação de serviço de descarte de inservíveis gerados no período de julho a agosto de 2020", ass="06/03/2026")
    assert "divida_antiga" not in regras(con)
    assert T.termos(con)[0]["periodo"] is None


def test_contrato_de_outra_unidade_nao_e_paralelo(con):
    """25/12/2026: contrato da UPA Realengo contava contra 29 termos de outros lugares."""
    tac(con, 1, 1000.0, s="apoio assistencial", u="Hospital Estadual Getúlio Vargas - HEGV")
    tac(con, 2, 1000.0, s="apoio assistencial", u="Hospital Estadual Getúlio Vargas - HEGV", m="05")
    con.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','APOIO ASSISTENCIAL - UPA REALENGO','01/01/2026','31/12/2026','Ativo','1','p')")
    assert not {"contrato_paralelo", "contrato_vigente"} & set(regras(con))
    for obj, regra in (("APOIO ASSISTENCIAL - HEGV", "contrato_vigente"),                                   # só a sigla: é a mesma
                       ("APOIO ASSISTENCIAL NA UPA REALENGO E DEMAIS UNIDADES", "contrato_paralelo"),       # vale para todas
                       ("APOIO ASSISTENCIAL NO HOSPITAL VARGAS", "contrato_paralelo"),                      # nome parecido: a conferir
                       ("APOIO ASSISTENCIAL", "contrato_paralelo")):
        con.execute("UPDATE contratos_tcerj SET objeto = ?", (obj,))
        assert {"contrato_paralelo", "contrato_vigente"} & set(regras(con)) == {regra}, obj


def test_termo_de_varias_unidades_conta_se_uma_e_do_contrato(con):
    tac(con, 1, 1000.0, s="limpeza", u="Hospital Estadual Carlos Chagas - HECC, Hospital Estadual Santa Maria - HESM")
    con.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','LIMPEZA NO HOSPITAL ESTADUAL SANTA MARIA','01/01/2026','31/12/2026','Ativo','1','p')")
    assert "contrato_paralelo" in regras(con)


def test_nome_inteiro_de_outra_unidade_nao_empresta_palavra(con):
    """O Ricardo Cruz ficava preso a um contrato das UPAs Ricardo de Albuquerque e Santa Cruz."""
    for n, u in enumerate(("UPA 24h Ricardo de Albuquerque", "UPA 24h Santa Cruz", "Hospital Estadual Ricardo Cruz - HERCRUZ") * 2, 1):
        tac(con, n, 1000.0 + n, s="limpeza", u=u)
    con.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','LIMPEZA NAS UPAS DE SANTA CRUZ, IRAJÁ E RICARDO DE ALBUQUERQUE','01/01/2026','31/12/2026','Ativo','1','p')")
    a = T.contrato_vigente(con, T.termos(con))
    assert len([x for x in a if x["regra"] == "contrato_vigente"]) == 4 and not [x for x in a if x["regra"] == "contrato_paralelo"]


def test_mes_com_termo_em_outro_processo_da_mesma_empresa_nao_e_mes_sem_termo(con):
    """Betel (Vital Brazil): a OB de dez/2024 cita o processo de setembro, mas o termo de dezembro existe em outro processo."""
    tac(con, 1, 300000.0)
    ob(con, 1, 300000.0)
    ob(con, 1, 310000.0, num="2026OB3", comp="05/2026")
    assert "meses_sem_termo" in regras(con)
    tac(con, 2, 500000.0, m="05")                            # termo do mês, valor de outra coisa: não explica
    assert "meses_sem_termo" in regras(con)
    tac(con, 3, 310000.0, obj="Indenização por serviços de informática, período de 01/03/2026 a 31/03/2026, NF 1, e no período de 01/05/2026 a 31/05/2026, NF 2")
    assert "meses_sem_termo" not in regras(con)              # o segundo período do objeto também conta (Engesan, 360017/002231/2025)


def _siga(c, *, assin, ini, fim, tipo="Dispensa de Licitação", regime="Lei 14.133/2021"):
    c.execute("INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES ('11111111000191','FUNDAÇÃO SAÚDE','LIMPEZA HOSPITALAR NO HOSPITAL ESTADUAL GETULIO VARGAS',?,?,'Ativo','7','p')", (ini, fim))
    c.execute("CREATE TABLE contratos_siga(contratacao, cnpj, valor_contrato, regime, tipo_aquisicao, data_contratacao, data_assinatura, vig_inicio, vig_fim)")
    c.execute("INSERT INTO contratos_siga VALUES ('7','11111111000191',1000.0,?,?,?,?,?,?)", (regime, tipo, assin, assin, ini, fim))


@pytest.mark.parametrize("assin, ini, fim, tipo, regime, tinha", [
    ("2025-04-10", "2025-12-01", "2026-12-01", "Dispensa de Licitação", "Lei 14.133/2021", False),      # apostilamento reiniciou a conta (Palmar, WF, FH)
    ("2025-04-10", "2025-05-02", "2026-05-02", "Dispensa de Licitação", "Lei 14.133/2021", False),      # publicado 22 dias depois de assinado
    ("2025-05-10", "2025-05-20", "2026-05-20", "Dispensa de Licitação", "Lei 14.133/2021", True),       # ainda valia em abril
    ("2025-04-10", "2025-05-02", "2026-05-02", "Pregão Eletrônico", "Lei 14.133/2021", True),           # pregão: conta da divulgação
    ("2025-04-10", "2025-05-02", "2026-05-02", "Pregão Eletrônico", "Lei 8.666/1993", True),            # lei antiga: conta da publicação
    ("2025-04-10", "2026-04-10", "2027-04-10", "Dispensa de Licitação", "Lei 14.133/2021", True),       # prorrogado: a janela é uma só
])
def test_prazo_da_dispensa_conta_da_assinatura(con, assin, ini, fim, tipo, regime, tinha):
    tac(con, 1, 100000.0, s="limpeza hospitalar")
    _siga(con, assin=assin, ini=ini, fim=fim, tipo=tipo, regime=regime)
    assert ("contrato_vigente" in regras(con)) is tinha


def test_contrato_rescindido_nao_prova_cobertura(con):
    tac(con, 1, 100000.0, s="limpeza hospitalar")
    _siga(con, assin="2026-01-05", ini="2026-01-05", fim="2027-01-04")
    con.execute("CREATE TABLE pcrj_contratos(numero_controle_pncp, fornecedor_documento, valor_global, data_assinatura)")
    con.execute("CREATE TABLE contrato_aditivo(numero_controle_pncp, tipo_termo, data_assinatura)")
    con.execute("INSERT INTO pcrj_contratos VALUES ('c1','11111111000191',1000.0,'2026-01-05')")
    assert "contrato_vigente" in regras(con)
    con.execute("INSERT INTO contrato_aditivo VALUES ('c1','Termo de Rescisão','2026-07-01')")
    assert "contrato_vigente" in regras(con)                                                             # rescindido depois do serviço
    con.execute("UPDATE contrato_aditivo SET data_assinatura = '2026-01-05'")
    assert "contrato_vigente" not in regras(con)                                                         # fim real desconhecido (JP)


def test_achado_lido_nos_autos_sai_do_total_ou_leva_a_nota():
    from datetime import date
    a = lambda regra, *ps: {"regra": regra, "texto": "x.", "termos": [{"processo": p} for p in ps]}  # noqa: E731
    lidos = [{"regra": "dois_termos_no_mes", "processos": ["1", "2"], "resultado": "explicado", "em": date(2026, 12, 25), "nota": "equipes"},
             {"regra": "pago_sem_assinatura", "processos": ["3"], "resultado": "confirmado", "em": date(2026, 12, 25), "nota": "OB antes"}]
    ficam, fora = T.conferidos([a("dois_termos_no_mes", "1", "2"), a("dois_termos_no_mes", "1", "2", "9"), a("pago_sem_assinatura", "3"),
                                a("pago_em_dobro", "1", "2")], lidos)
    assert [len(x["termos"]) for x in fora] == [2]
    assert [x["texto"] for x in ficam] == ["x.", "x. Lido nos autos em 25/12/2026: OB antes", "x."]     # processo novo reabre


def test_registro_das_conferencias_e_valido():
    import yaml
    for x in yaml.safe_load((T.RAIZ / "config" / "tac_conferidos.yaml").read_text(encoding="utf-8")):
        assert x["regra"] in T.NIVEL and x["resultado"] in ("explicado", "confirmado") and x["nota"] and f"{x['em']:%Y}"
        assert all(isinstance(p, str) and p.count("/") == 2 for p in x["processos"])


@pytest.mark.parametrize("objeto, valor, cnpj, acusa", [
    ("LOCACAO DE MONITOR MULTIPARAMETRICO PARA O HOSPITAL ESTADUAL GETULIO VARGAS", 1189981.44, "22222222000191", True),      # VLS x MTB
    ("LOCACAO DE MONITOR MULTIPARAMETRICO PARA O HOSPITAL ESTADUAL GETULIO VARGAS", 1189981.44, "11111111000191", False),     # é dela mesma
    ("LOCACAO DE VENTILADOR PARA O HOSPITAL ESTADUAL GETULIO VARGAS", 1189981.44, "22222222000191", False),                   # outro serviço
    ("LOCACAO DE MONITOR MULTIPARAMETRICO PARA O HOSPITAL ESTADUAL CARLOS CHAGAS", 1189981.44, "22222222000191", False),      # outra unidade
    ("LOCACAO DE MONITOR MULTIPARAMETRICO PARA OS HOSPITAIS CARLOS CHAGAS E GETULIO VARGAS", 1189981.44, "22222222000191", False),   # um lote só
    ("LOCACAO DE MONITOR MULTIPARAMETRICO PARA A UPA NOVA IGUACU II (GETULIO VARGAS)", 1189981.44, "22222222000191", False),   # é o bairro
    ("AQUISICAO DE MONITOR MULTIPARAMETRICO PARA O HOSPITAL ESTADUAL GETULIO VARGAS", 1189981.44, "22222222000191", False),
    ("LOCACAO DE MONITOR MULTIPARAMETRICO PARA O HOSPITAL ESTADUAL GETULIO VARGAS", 33999.60, "22222222000191", False)])      # lote pequeno
def test_servico_contratado_com_outra_empresa(con, objeto, valor, cnpj, acusa):
    for n in (1, 2):                                                       # o nome da unidade só vale se dois processos o citam
        tac(con, 90 + n, 1000.0, s="limpeza", u="Hospital Estadual Carlos Chagas - HECC", m="01")
    tac(con, 1, 196000.0, s="locação de monitor multiparamétrico")
    con.execute("INSERT INTO contratos_tcerj VALUES (?,'FUNDAÇÃO SAÚDE',?,'01/01/2026','31/12/2026','Ativo','2024008291','p','MTB',?)",
                (cnpj, objeto, valor))
    r = T.contrato_de_outra(con, T.termos(con))
    assert bool(r) is acusa
    if acusa:
        assert r[0]["valor"] == 196000.0 and "R$ 99.165,12 por mês" in r[0]["texto"]
    con.execute("UPDATE contratos_tcerj SET vig_fim = '10/04/2026'")       # acabou no meio do mês: não cobre
    assert not T.contrato_de_outra(con, T.termos(con))


def test_unidade_sem_numero_nao_e_a_numerada():
    rx = T._rx_unidade("UPA 24H NOVA IGUACU")
    assert not rx.search("APOIO NA UPA DE NOVA IGUACU II, UNIDADE APOIADA") and rx.search("APOIO NA UPA DE NOVA IGUACU, UNIDADE")
    assert T._rx_unidade("UPA 24H NOVA IGUACU II").search("APOIO NA UPA DE NOVA IGUACU II, UNIDADE")


def test_lote_que_lista_varias_unidades_nao_diz_de_qual_e(con):
    """SEI-080002/000749/2024: dez contratos com o mesmo objeto, que lista onze UPAs, e cada um vale para uma só."""
    obj = "APOIO OPERACIONAL NAS UPAS DE BANGU, REALENGO E SANTA CRUZ"
    for n, u in enumerate(("Bangu", "Realengo", "Santa Cruz", "Realengo, Bangu") * 2, 1):
        tac(con, n, 1000.0 + n, s="apoio operacional", u=f"UPA 24h {u}", m=f"{n:02d}")
    sql = "INSERT INTO contratos_tcerj(cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo) VALUES (?,'FUNDAÇÃO SAÚDE',?,'01/01/2026','31/12/2026','Ativo',?,?)"
    con.execute(sql, ("11111111000191", obj, "7850", "SEI-080002/000749/H/2024"))
    assert "contrato_vigente" in regras(con)                               # contrato único: vale para as três
    con.execute(sql, ("22222222000191", obj, "5438", "SEI-080002/000749/C/2024"))
    r = regras(con)
    assert "contrato_vigente" not in r and "contrato_paralelo" in r
    con.execute("UPDATE contratos_tcerj SET objeto = 'APOIO OPERACIONAL NA UPA DE BANGU'")
    assert "contrato_vigente" in regras(con)                               # lote de uma unidade só: não há dúvida


def _contrato(con, obj, num="7850", proc="SEI-080002/000749/H/2024"):
    con.execute("INSERT INTO contratos_tcerj VALUES ('11111111000191','FUNDAÇÃO SAÚDE',?,'01/01/2026','31/12/2026','Ativo',?,?,'ALFA',1000)", (obj, num, proc))


@pytest.mark.parametrize("extrato,regra", [("APOIO OPERACIONAL NA UPA REALENGO (LOTE 9)", "contrato_vigente"),
                                           ("APOIO OPERACIONAL NA UPA REALENGO APOIO OPERACIONAL NA UPA DE BANGU", "contrato_paralelo"),
                                           ("", "contrato_paralelo")])
def test_extrato_do_diario_diz_a_unidade_do_lote(con, monkeypatch, extrato, regra):
    """Dois lotes de mesmo valor trazem dois extratos (IDESI, Realengo e Marechal Hermes): não prova qual é o do contrato."""
    monkeypatch.setattr(T, "objeto_publicado", lambda *a: extrato)
    for n in (1, 2):
        tac(con, n, 1000.0 + n, s="apoio operacional", u="UPA 24h Realengo", m=f"{n:02d}")
        tac(con, n + 5, 1000.0 + n, s="apoio operacional", u="UPA 24h Bangu", m=f"{n:02d}", cnpj="33333333000191")
        tac(con, n + 8, 1000.0 + n, s="apoio operacional", u="UPA 24h Irajá", m=f"{n:02d}", cnpj="33333333000191")
    obj = "APOIO OPERACIONAL NAS UPAS DE BANGU, REALENGO E IRAJÁ"
    _contrato(con, obj)
    _contrato(con, obj, "5438", "SEI-080002/000749/C/2024")
    r = regras(con)
    assert regra in r and ({"contrato_vigente", "contrato_paralelo"} - {regra}).isdisjoint(r)


@pytest.mark.parametrize("servico,esperado", [("locação de monitor multiparamétrico", set()),
                                              ("locação de equipamentos médicos hospitalares", {"contrato_paralelo"}),
                                              ("locação de ventilador mecânico", {"contrato_vigente"})])
def test_contrato_so_de_ventilador_nao_cobre_o_monitor(con, monkeypatch, servico, esperado):
    """SEI-080002/001792/2025: o cadastro lista todos os equipamentos do edital; o extrato do contrato, só o ventilador."""
    monkeypatch.setattr(T, "objeto_publicado", lambda *a: "LOCACAO DE EQUIPAMENTO VENTILADOR MECANICO, LOTE 01, PARA O HOSPITAL ESTADUAL GETULIO VARGAS")
    tac(con, 1, 1000.0, s=servico, u="Hospital Estadual Getúlio Vargas", m="02")
    _contrato(con, "LOCACAO DE EQUIPAMENTOS MEDICOS HOSPITALARES VENTILADOR MECANICO, MONITOR MULTIPARAMETRICO, NO HOSPITAL ESTADUAL GETULIO VARGAS")
    assert {"contrato_vigente", "contrato_paralelo"} & set(regras(con)) == esperado


@pytest.mark.parametrize("fim_contrato,esperado", [("29/01/2026", False), ("31/01/2026", True)])
def test_periodo_do_termo_vale_pelos_dias(con, fim_contrato, esperado):
    """UPA Irajá, 001897/2026: termo de 30 e 31/01, contrato até 29/01. Lido como o mês inteiro, virava contrato em vigor."""
    con.execute("INSERT INTO doerj_tac VALUES ('2026-03-25','1','FUNDAÇÃO SAÚDE','ALFA','11111111000191',1000.0,'080002/001897/2026',"
                "'indenização pela prestação de serviços de apoio assistencial, para UPA 24h Irajá, no período de 30/01/2026 à 31/01/2026, conforme','23/03/2026')")
    _contrato(con, "APOIO ASSISTENCIAL NA UPA IRAJA")
    con.execute("UPDATE contratos_tcerj SET vig_fim = ?", (fim_contrato,))
    assert ("contrato_vigente" in regras(con)) is esperado


@pytest.mark.parametrize("contrato,lugar,outra", [
    ("SERVICOS MEDICOS NO HOSPITAL DONA LINDU E ATENDER A DEMANDA DAS UNIDADES POR UM ANO", "UPA 24H IRAJA", True),
    ("MANUTENCAO PREDIAL NA UPA PENHA, SOB GESTAO DA FUNDACAO SAUDE", "UPA 24H IRAJA", True),
    ("MANUTENCAO PREDIAL NAS UNIDADES SOB GESTAO DA FUNDACAO SAUDE", "UPA 24H IRAJA", False),
    ("APOIO NA UPA ILHA DO GOVERNADOR", "CENTRO PSIQUIATRICO DO RIO DE JANEIRO - CPRJ", True),
    ("APOIO NA UPA ILHA DO GOVERNADOR", "CAMARA DE RESOLUCAO DE LITIGIOS EM SAUDE - CRLS", True),
    ("APOIO NAS UPAS DE CAMPOS DOS GOYTACAZES E QUEIMADOS", "FUNDACAO SAUDE - SEDE", True),
    ("APOIO NA SEDE DA FUNDACAO SAUDE E NA UPA QUEIMADOS", "FUNDACAO SAUDE - SEDE", False)])
def test_quando_o_contrato_e_de_outro_lugar(contrato, lugar, outra):
    assert T._outra_unidade(lugar, contrato, {"CPRJ", "CRLS"}) is outra


def test_equipamento_entre_parenteses_decide(con, monkeypatch):
    """VLS, HEAL: «locação de equipamentos (videolaparoscopia)» contra contrato de endoscópio: os dois são «locação de equipamentos»."""
    monkeypatch.setattr(T, "objeto_publicado", lambda *a: "LOCACAO DE EQUIPAMENTOS VIDEOENDOSCOPIO PARA O HOSPITAL ESTADUAL AZEVEDO LIMA")
    _contrato(con, "LOCACAO DE EQUIPAMENTOS NO HOSPITAL ESTADUAL AZEVEDO LIMA")
    tac(con, 1, 1000.0, s="locação de equipamentos (videolaparoscopia)", u="Hospital Estadual Azevedo Lima", m="05")
    assert not {"contrato_vigente", "contrato_paralelo"} & set(regras(con))
    tac(con, 2, 1000.0, s="locação de equipamentos (videoendoscopia)", u="Hospital Estadual Azevedo Lima", m="06")
    assert "contrato_vigente" in regras(con)


def test_paralelo_solta_so_o_termo_ja_lido():
    a = {"regra": "contrato_paralelo", "valor": 30.0, "texto": "a empresa teve 2 termo(s)", "termos": [{"processo": "A", "valor": 10.0}, {"processo": "B", "valor": 20.0}]}
    lido = {"regra": "contrato_paralelo", "processos": ["A"], "resultado": "explicado", "nota": "outra unidade", "em": date(2026, 12, 25)}
    ficam, saem = T.conferidos([a], [lido])
    assert [(x["valor"], len(x["termos"])) for x in ficam] == [(20.0, 1)] and "1 termo(s)" in ficam[0]["texto"]
    assert [(x["valor"], x["termos"][0]["processo"]) for x in saem] == [(10.0, "A")]


def test_competencias_diferentes_nao_sao_pagamento_em_dobro():
    """Air Liquide: o extrato repetiu o período, e as ordens são de 05/2024 e de 07/2024."""
    g = [{"processo": p, "objeto": "no período de 01/07/2024 a 31/07/2024"} for p in "AB"]
    assert T._se_cruzam(g, {"A": [{"mes": 5}], "B": [{"mes": 7}]}) == []
    assert T._se_cruzam(g, {"A": [{"mes": 7}], "B": []}) == g


@pytest.mark.parametrize("cru,limpo", [
    ("Á Ç Fundação Saúde do Estado do Rio de Janeiro", "Fundação Saúde do Estado do Rio de Janeiro"),
    ("A Secretaria de Estado de Polícia Civil", "Secretaria de Estado de Polícia Civil"), ("SEPOL", "Secretaria de Estado de Polícia Civil"),
    ("SECRETARIA DE ESTADO DE POLÍCIA MILITAR - SEPM", "Secretaria de Estado de Polícia Militar"), ("CEHAB-RJ", "CEHAB-RJ"),
    ("INSTITUTO VITAL BRAZIL S/A", "Instituto Vital Brazil S/A"), ("DETRAN/RJ", "DETRAN/RJ"), ("UERJ", "UERJ"), (None, "")])
def test_o_mesmo_orgao_sai_com_um_nome_so(cru, limpo):
    from rotas.achados import orgao_na_tela
    assert orgao_na_tela(cru) == limpo


def test_texto_longo_nao_corta_palavra_nem_processo():
    proc = "SEI-080007/007826-1/2021, SEI-080007/007826-2/2021, SEI-080007/007826-3/2021"
    assert T._ate(proc, 60) == "SEI-080007/007826-1/2021, SEI-080007/007826-2/2021…"
    assert T._ate("EXAMES DE  RADIOLOGIA.", 60) == "EXAMES DE RADIOLOGIA"
    assert T._ate(None, 60) == "" and T._ate("A" * 70, 60) == "A" * 60 + "…"


@pytest.mark.parametrize("trecho, contrato, outra", [
    # 25/12/2026, Bravo: o contrato diz a unidade no fim do objeto, e o termo é de lugar que não começa por «UPA» nem «Hospital»
    ("CRLS", "APOIO TECNICO ASSISTENCIAL - UPA ILHA DO GOVERNADOR", True),
    ("NAT", "APOIO TECNICO ASSISTENCIAL DA UNIDADE DE PRONTO ATENDIMENTO 24H DA MARE, UPA MARE", True),
    ("RIOFARMES", "APOIO TECNICO ASSISTENCIAL - UPA MESQUITA", True),
    ("TRANSPORTE INTRA-HOSPITALAR (TIH)", "APOIO TECNICO ASSISTENCIAL - UPA NOVA IGUACU II (BOTAFOGO)", True),
    ("AMBULATORIO MEDICO DE ESPECIALIDADES - AME", "APOIO TECNICO ASSISTENCIAL - UPA QUEIMADOS", True),
    ("INSTITUTO ESTADUAL DE CARDIOLOGIA ALOYSIO DE CASTRO - IECAC", "APOIO COM EQUIPE MULTIDISCIPLINAR - AME", True),
    ("CENTRAL ESTADUAL DE TRANSPLANTES (CET) E PROGRAMA ESTADUAL DE TRANSPLANTES (PET)", "APOIO TECNICO ASSISTENCIAL - UPA QUEIMADOS", True),
    ("TRANSPORTE INTRA-HOSPITALAR (TIH)", "SERVICO APOIO HOSPITALAR, APOIO TECNICO ASSISTENCIAL - UPA ILHA DO GOVERNADOR", True),
    ("UPA 24H SANTA CRUZ", "SERVICOS MEDICOS NAS UNIDADES DE PRONTO ATENDIMENTO (UPA'S) - UPA NITEROI", True),
    ("UPA 24H NITEROI", "SERVICOS MEDICOS NAS UNIDADES DE PRONTO ATENDIMENTO (UPA'S) - UPA NITEROI", False),
    ("UPA 24H SANTA CRUZ", "SERVICOS MEDICOS NAS UNIDADES DE PRONTO ATENDIMENTO (UPA'S)", False),
    ("AMBULATORIO MEDICO DE ESPECIALIDADES - AME", "APOIO COM EQUIPE MULTIDISCIPLINAR - AME", False),
    ("NAT", "APOIO TECNICO ASSISTENCIAL PARA O NAT E A UPA MARE", False),
    ("TRANSPORTE INTRA-HOSPITALAR (TIH)", "APOIO NA SEDE DA FUNDACAO, CET/PET E SAMU / TRANSPORTE INTER-HOSPITALAR (TIH)", False),
    ("SEDEFS E UNIDADES SOB GESTAO DA FS", "APOIO TECNICO ADMINISTRATIVO NA UPA DE NOVA IGUACU II", False),
    ("AMBULATORIO MEDICO DE ESPECIALIDADES - AME", "MANUTENCAO PREDIAL DE TODAS AS UNIDADES", False),
])
def test_outra_unidade_reconhece_lugar_que_nao_e_upa_nem_hospital(trecho, contrato, outra):
    assert T._outra_unidade(trecho, contrato, {"CRLS", "IECAC"}) is outra


def test_paralelo_confirmado_ganha_linha_propria():
    a = {"regra": "contrato_paralelo", "valor": 60.0, "texto": "a empresa teve 3 termo(s)",
         "termos": [{"processo": p, "valor": v} for p, v in (("A", 10.0), ("B", 20.0), ("C", 30.0))]}
    base = {"regra": "contrato_paralelo", "em": date(2026, 12, 26)}
    lidos = [base | {"processos": ["A"], "resultado": "explicado", "nota": "outra unidade"}, base | {"processos": ["B"], "resultado": "confirmado", "nota": "mesma UPA"}]
    ficam, explicados = T.conferidos([a], lidos)
    assert [([t["processo"] for t in x["termos"]], x["valor"]) for x in ficam] == [(["C"], 30.0), (["B"], 20.0)]
    assert "mesma UPA" in ficam[1]["texto"] and "mesma UPA" not in ficam[0]["texto"] and "1 termo(s)" in ficam[0]["texto"]
    assert [t["processo"] for x in explicados for t in x["termos"]] == ["A"]
    assert a["valor"] == 60.0 and len(a["termos"]) == 3                    # a entrada não muda


def test_paralelo_todo_explicado_por_registros_diferentes_sai_da_lista():
    """26/12/2026: 126 termos (Eco Rio, Jesban, APPA, Célere, Crown) lidos em mais de um registro continuavam na lista, R$ 73,3 milhões."""
    a = {"regra": "contrato_paralelo", "nivel": "a_conferir", "valor": 30.0, "texto": "teve 2 termo(s).",
         "termos": [{"processo": "1", "valor": 10.0}, {"processo": "2", "valor": 20.0}]}
    um = {"regra": "contrato_paralelo", "resultado": "explicado", "em": date(2026, 12, 25)}
    lidos = [um | {"processos": ["1"], "nota": "unidade A."}, um | {"processos": ["2"], "nota": "unidade B."}]
    ficam, explicados = T.conferidos([dict(a)], lidos)
    assert ficam == [] and [(x["valor"], len(x["termos"])) for x in explicados] == [(30.0, 2)]
    assert "unidade A." in explicados[0]["texto"] and "unidade B." in explicados[0]["texto"]
    ficam, explicados = T.conferidos([dict(a)], lidos[:1])            # controle: o termo não lido continua na lista
    assert [(x["valor"], len(x["termos"])) for x in ficam] == [(20.0, 1)] and len(explicados) == 1


def test_palavra_generica_nao_e_nome_de_unidade():
    """26/12/2026: «para a manutenção na UPA» ensinava MANUTENCAO como unidade, e 14 contratos de manutenção casavam entre si."""
    def nomes(*lugares):
        return [rx.pattern for rx in T._nomes([{"processo": f"{i}{j}", "objeto": OBJ.format(s="limpeza", u=u, m="04", a="2026")}
                                               for i, u in enumerate(lugares) for j in "ab"])]
    assert nomes("manutenção na UPA", "UPAs 24h") == []
    botafogo, = nomes("UPAs 24h Botafogo")
    assert "BOTAFOGO" in botafogo


def test_dois_lotes_e_duas_unidades_o_extrato_diz_de_qual_e(con, monkeypatch):
    """SEI-080007/000515/2024: dois contratos com o objeto «UPAs de Campos e Queimados». O da Conserv (135/2024) é só o de Campos."""
    obj = "APOIO ADMINISTRATIVO NAS UPAS DE CAMPOS DOS GOYTACAZES E QUEIMADOS"
    for i, u in enumerate(("Campos dos Goytacazes", "Queimados")):
        for j in (1, 2):
            tac(con, 10 * i + j, 1000.0 + j, s="apoio administrativo", u=f"UPA 24h {u}", m="01")
    for n in (1, 2):
        con.execute("INSERT INTO contratos_tcerj VALUES (?,'FUNDAÇÃO SAÚDE',?,'01/01/2026','31/12/2026','Ativo',?,?,'ALFA',12000.0)",
                    (("11111111000191", "22222222000191")[n - 1], obj, str(n), f"SEI-080007/000515-{n}/2024"))
    monkeypatch.setattr(T, "objeto_publicado", lambda *a: "APOIO ADMINISTRATIVO A SEREM PRESTADOS NA UPA DE CAMPOS DOS GOYTACAZES")
    a = T.contrato_vigente(con, T.termos(con))
    assert {t["processo"] for x in a for t in x["termos"]} == {"080002/000001/2026", "080002/000002/2026"}


def test_o_nome_do_servico_varia_de_um_extrato_para_outro(con):
    """Eco Rio, Hospital da Mulher: «apoio assistencial» até 04/2026 e «apoio técnico assistencial» desde 05/2026, R$ 4,39 mi → R$ 5,23 mi."""
    for i, v in enumerate([1000.0, 1000.0, 1000.0, 1600.0, 1600.0, 1600.0], 1):
        tac(con, i, v, m=f"{i:02d}", s="apoio assistencial" if i < 4 else "apoio técnico assistencial")
    assert [a["regra"] for a in T.valor_saltou(T.termos(con))] == ["valor_saltou"]


def test_apoio_assistencial_e_apoio_operacional_sao_servicos_diferentes(con):
    for i, s in enumerate(("apoio assistencial", "apoio administrativo e operacional"), 1):
        tac(con, i, 1000.0 * i, s=s)
    assert T.repetidos(T.termos(con), {}) == []
    tac(con, 3, 700.0, s="apoio técnico assistenciais")
    (a,) = T.repetidos(T.termos(con), {})
    assert {t["processo"] for t in a["termos"]} == {"080002/000001/2026", "080002/000003/2026"}


def test_equipes_separadas_no_mesmo_mes_nao_sao_salto(con):
    """Eco Rio, HECC: o CTI (R$ 1,0 mi) e o resto do hospital (R$ 1,5 mi) têm termos próprios; faltando um deles no mês, a série parecia subir 46%."""
    for i, v in enumerate([1000.0, 1000.0, 1000.0, 1500.0, 1500.0, 1500.0], 1):
        tac(con, i, v, m=f"{i:02d}", s="apoio assistencial")
    tac(con, 9, 1500.0, m="02", s="apoio técnico assistencial")
    tac(con, 10, 1000.0, m="07", s="apoio assistencial")
    assert T.valor_saltou(T.termos(con)) == []


def _meses(con, valores, s="apoio assistencial", n0=0, **k):
    """Um termo por mês cheio, a partir de 01/2026; None pula o mês."""
    import calendar
    for i, v in enumerate(valores):
        a, m = 2026 + i // 12, i % 12 + 1
        if v:
            tac(con, n0 + i + 1, v, obj=f"Tem por objeto a indenização pela prestação de serviços de {s}, para o Hospital Estadual Getúlio Vargas - HEGV, "
                f"no período de 01/{m:02d}/{a} a {calendar.monthrange(a, m)[1]}/{m:02d}/{a}, conforme solicitado", **k)
    return T.termos(con)


def test_servico_que_cresce_mais_de_25_por_cento_sem_contrato(con):
    """Eco Rio, HEER: R$ 993 mil em 07/2025 e R$ 1,73 mi em 06/2026, subindo mês a mês."""
    (a,) = T.cresceu_sem_contrato(_meses(con, [1000.0, 1040.0, 1060.0, 1110.0, 1200.0, 1590.0, 1720.0, 1730.0]))
    assert a["nivel"] == "medio" and "03/2026" in a["texto"] and "62%" in a["texto"]
    assert a["valor"] == (1590 + 1720 + 1730) - 3 * 1060 * 1.25        # só o que passa do limite de 25%


@pytest.mark.parametrize("valores", [
    [1000.0, 1040.0, 1060.0, 1110.0, 1200.0, 1240.0, 1250.0, 1260.0],                    # cresceu menos que o limite
    [1000.0, 1040.0, 1700.0, 1110.0, 1000.0, 1590.0, 1000.0, 1730.0],                    # varia, não cresce
    [1000.0, 1040.0, 1060.0, *[None] * 12, 1590.0, 1720.0, 1730.0],                      # mais de um ano entre as duas pontas
    [1730.0, 1720.0, 1590.0, 1100.0, 1060.0, 1000.0]])
def test_servico_que_nao_passou_do_limite(con, valores):
    assert T.cresceu_sem_contrato(_meses(con, valores)) == []


def test_termo_de_outra_equipe_no_mes_nao_e_crescimento(con):
    _meses(con, [1000.0, 1040.0, 1060.0, 1010.0, 1020.0, 1030.0])
    ts = _meses(con, [None, None, None, 800.0, 800.0, 800.0], n0=50)
    assert T.cresceu_sem_contrato(ts) == []


def test_crescimento_em_servico_por_demanda_fica_a_conferir(con):
    (a,) = T.cresceu_sem_contrato(_meses(con, [1000.0, 1040.0, 1060.0, 1590.0, 1720.0, 1730.0], s="manutenção predial preventiva"))
    assert a["nivel"] == "a_conferir"


def test_salto_de_patamar_ja_apontado_nao_sai_de_novo_como_crescimento(con):
    ts = _meses(con, [1000.0, 1000.0, 1010.0, 1600.0, 1600.0, 1600.0])
    assert len(T.valor_saltou(ts)) == 1 and T.cresceu_sem_contrato(ts) == []


REFEICAO = "fornecimento de alimentação preparada"


def test_consumo_encostado_no_mesmo_valor_em_meses_de_tamanhos_diferentes(con):
    """Nova Rodovia, HEAL: R$ 1.111.663,00 (30 dias), R$ 1.111.663,75 (28 dias) e R$ 1.111.662,59 (31 dias) de refeições servidas."""
    (a,) = T.consumo_no_teto(_meses(con, [1111662.59, 1111663.75, 1098322.64, 1111663.00, 1040000.0], s=REFEICAO))
    assert a["nivel"] == "medio" and a["valor"] == round(1111662.59 + 1111663.75 + 1111663.00, 2) and len(a["termos"]) == 3


@pytest.mark.parametrize("valores,servico", [
    ([1000.0, 1000.0, 1000.0, 1000.0], REFEICAO),                                   # preço mensal fixo
    ([100000.0, 100000.1, 100000.2, 100000.3], "apoio assistencial"),                # posto de trabalho: o valor não depende do consumo
    ([100000.0, 104000.0, 98000.0, 101000.0], REFEICAO),                            # consumo que varia
    ([100000.0, None, 100010.0, None, 100020.0], REFEICAO),                        # três meses de 31 dias
    ([100000.0, 100010.0, 100020.0, *[90000.0 + 900 * i for i in range(10)]], REFEICAO)])    # três meses em treze: acaso
def test_consumo_que_nao_encosta_no_teto(con, valores, servico):
    assert T.consumo_no_teto(_meses(con, valores, s=servico)) == []


def _contrato_da_upa(con, valor, ini, fim, num="2025003201", obj="Apoio técnico assistencial para a UPA 24h Santa Cruz", forn="OUTRA LTDA", cnpj="99888777000166"):
    con.execute("INSERT INTO contratos_tcerj (cnpj, unidade, objeto, vig_inicio, vig_fim, status, num_contratacao, processo, fornecedor, valor_contrato) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)", (cnpj, "FUNDACAO SAUDE DO ESTADO DO RIO DE JANEIRO", obj, ini, fim, "Ativo", num, "SEI-080002/000001/2025", forn, valor))


def _apoio_na_upa(con, valores, uni="UPA 24h Santa Cruz", s="apoio técnico assistencial"):
    import calendar
    for i, v in enumerate(valores, 1):
        tac(con, 300 + i, v, obj=f"Tem por objeto a indenização pela prestação de serviços de {s}, para a {uni}, no período de 01/{i:02d}/2026 a "
            f"{calendar.monthrange(2026, i)[1]}/{i:02d}/2026, conforme solicitado")
    return T.termos(con)


def test_termo_mais_caro_que_o_contrato_da_mesma_upa(con):
    """Conserv Iguaçu, UPA Santa Cruz: por termo, 1,40 vez a mensalidade do contrato 2025003201, da mesma unidade e do mesmo serviço."""
    _contrato_da_upa(con, 1200000.0, "01/05/2026", "30/04/2027")
    (a,) = T.preco_acima_do_contrato(con, _apoio_na_upa(con, [140000.0, 140000.0, 101000.0]))
    assert a["nivel"] == "medio" and len(a["termos"]) == 2 and 79000 < a["valor"] < 81000 and "2025003201" in a["texto"]


@pytest.mark.parametrize("valores,contrato,uni", [
    ([105000.0, 104000.0], {}, "UPA 24h Santa Cruz"),                                                              # mesmo preço
    ([140000.0, 100000.0], {}, "UPA 24h Santa Cruz"),                                                              # um mês só
    ([140000.0, 140000.0], {}, "UPA 24h Mesquita"),                                                                # outra unidade
    ([140000.0, 140000.0], {"obj": "Apoio técnico assistencial nas UPAs 24h Santa Cruz e Mesquita"}, "UPA 24h Santa Cruz"),    # contrato de duas
    ([140000.0, 140000.0], {"obj": "Serviços médicos para a UPA 24h Santa Cruz"}, "UPA 24h Santa Cruz"),            # outro serviço
    ([140000.0, 140000.0], {"ini": "01/05/2027", "fim": "30/04/2028"}, "UPA 24h Santa Cruz")])                      # contrato de um ano depois
def test_contrato_que_nao_serve_de_comparacao(con, valores, contrato, uni):
    _contrato_da_upa(con, 1200000.0, **{"ini": "01/05/2026", "fim": "30/04/2027"} | contrato)
    for n in (1, 2):                                    # o nome da outra UPA só é conhecido se algum termo a citar
        tac(con, n, 90000.0, s="limpeza", u="UPA 24h Mesquita", m=f"{n:02d}")
    assert T.preco_acima_do_contrato(con, _apoio_na_upa(con, valores, uni=uni)) == []


def test_volta_ao_patamar_que_ja_existia_nao_e_crescimento(con):
    """Eco Rio, HECC: R$ 1,59 mi em 06/2024, R$ 1,25 mi no começo de 2026 e R$ 1,91 mi em 06/2026: 20% acima do que já se pagava, não 53%."""
    assert T.cresceu_sem_contrato(_meses(con, [1590.0, 1580.0, 1560.0, 1250.0, 1240.0, 1220.0, 1820.0, 1910.0, 1970.0])) == []


def test_excesso_conta_do_maior_mes_anterior_e_nao_do_vale(con):
    """Eco Rio, HEER: R$ 682 mil em 06/2024, queda para R$ 310 mil e R$ 1,03 mi em 2025."""
    (a,) = T.cresceu_sem_contrato(_meses(con, [680.0, 680.0, 310.0, 460.0, 420.0, 990.0, 1030.0, 1060.0]))
    assert a["valor"] == (990 + 1030 + 1060) - 3 * 680 * 1.25
