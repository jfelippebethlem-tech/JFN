# -*- coding: utf-8 -*-
"""C5 (pedido 47): o mapa de perícia por tipo de processo sai do código e dos dados, e diz o que ficou sem cobertura."""
import sqlite3

import pytest

from tools import mapa_pericia_sinal as S
from tools import mapa_pericia_tipo as M


@pytest.mark.parametrize("sinais,esperado", [
    (dict(tac=True, modalidades=["Pregão Eletrônico - Lei 8.666"]), "TAC"),
    (dict(naturezas=["339014"]), "Diária"),
    (dict(naturezas=["334041"]), "Convênio, parceria e repasse"),
    (dict(naturezas=["335043"], modalidades=["07 - Não Aplicável"]), "Convênio, parceria e repasse"),
    (dict(naturezas=["319011"]), "Folha, encargos e auxílios"),
    (dict(modalidades=["Dispensa - Especial"], fundamentos=["Em conformidade com o Inciso IV, do Art. 24 da lei 8666/93"]), "Emergencial"),
    (dict(modalidades=["Dispensa - Especial"], fundamentos=["Lei nº 14.133/2021, Art. 75º, VIII"]), "Emergencial"),
    (dict(modalidades=["Dispensa - Especial"], fundamentos=["Lei nº 14.133/2021, Art. 75º, II"]), "Dispensa"),
    (dict(modalidades=["Dispensa de Licitação"], fundamentos=["art. 24, inciso XXII da lei 8.666/93"]), "Dispensa"),
    (dict(modalidades=["10 - Adesão ao Registro de Preços Interno - Pregão"], naturezas=["339039"]), "Adesão a ata"),
    (dict(modalidades=["Aditivo de Contrato", "09 - Pregão Eletrônico"]), "Aditivo e renovação"),
    (dict(modalidades=["09 - Pregão"]), "Pregão"),
    (dict(modalidades=["Concorrência"]), "Outras licitações"),
    (dict(modalidades=["06 - Inexigibilidade"]), "Inexigibilidade"),
    (dict(naturezas=["339093"]), "Indenização e exercício anterior"),
    (dict(naturezas=["339091", "339093"]), "Indenização e exercício anterior"),
    (dict(naturezas=["339091"]), "Precatório, RPV e depósito judicial"),
    (dict(naturezas=["339039"], modalidades=["07 - Não Aplicável"]), "Sem tipo identificado"),
    (dict(), "Sem tipo identificado")])
def test_tipo_do_processo(sinais, esperado):
    assert M.tipo(**sinais) == esperado


def test_tabela_do_que_nao_se_aplica_so_fala_de_tipo_e_ponto_que_existem():
    assert set(M.NAO_SE_APLICA) <= set(M.TIPOS)
    assert {p for v in M.NAO_SE_APLICA.values() for p in v} <= set(M.pontos())
    assert "O4" not in M.NAO_SE_APLICA["TAC"], "serviço sem contrato é o ponto central do TAC"


def test_cobertura_separa_regra_que_acende_da_muda_e_do_ponto_sem_regra():
    assunto = {"P1": ("r1", "r2"), "P2": ("r3",)}
    tipos = {"1": "Pregão", "2": "Pregão", "3": "Dispensa"}
    c = M.cobertura("Pregão", tipos, {"1": {"r1"}, "2": {"r1"}, "3": {"r3"}}, assunto, ["P1", "P2", "C1"], {("2", "C1"), ("3", "C1")})
    assert c == {"P1": {"estado": "acende", "regras": {"r1": 2, "r2": 0}, "graves_sem_regra": 0},
                 "P2": {"estado": "calada", "regras": {"r3": 0}, "graves_sem_regra": 0},
                 "C1": {"estado": "sem regra", "regras": {}, "graves_sem_regra": 1}}


def test_processo_que_paga_herda_o_tipo_do_processo_do_empenho():
    con = sqlite3.connect(":memory:")
    con.executescript("""
      CREATE TABLE ne_siafe(numero, ug_emitente, processo, natureza); CREATE TABLE nl_siafe(numero, ug_emitente, ne);
      CREATE TABLE ob_orcamentaria_siafe(nl, ug_emitente, processo);
      CREATE TABLE siga_contratos(processo, modalidade, fundamento); CREATE TABLE doerj_tac(processo);
      INSERT INTO ne_siafe VALUES('NE1', '1', 'SEI-080001/000001/2025', '339039'); INSERT INTO nl_siafe VALUES('NL1', '1', 'NE1');
      INSERT INTO ob_orcamentaria_siafe VALUES('NL1', '1', 'SEI-080001/000002/25');
      INSERT INTO siga_contratos VALUES('SEI-080001/000001/2025', 'Pregão Eletrônico - Lei 8.666', NULL);
      INSERT INTO doerj_tac VALUES('SEI-080001/000003/2025');""")
    t = M.classificar(con, {"080001/000004/2025"}, {"080001_000005_2025": {"mod": "12 - Adesão ao"}})
    assert {k[7:13]: v for k, v in t.items()} == {"000001": "Pregão", "000002": "Pregão", "000003": "TAC", "000004": "TAC", "000005": "Adesão a ata"}


def test_nota_avisa_que_o_aditivo_corre_no_processo_da_contratacao():
    """Sem o aviso, «Aditivo e renovação» com 14 processos parece falta de aditivo, e não o lugar onde ele corre."""
    t = M.texto({}, {}, {}, set(), set(), {}, set(), {})
    assert "aditivo costuma correr no processo da própria contratação" in t and "P3, J4 e J5" in t


@pytest.mark.parametrize("ob,esperado", [
    (dict(credor="CG0004700", nome="FOLHA DE PAGAMENTOS"), S.FOLHA),
    (dict(credor="CG0012842", nome="CT SUCADP nº 12.1.204"), S.DIVIDA),
    (dict(credor="CG0004122", nome="UERJ-AC/BOLSISTAS"), S.BOLSA),
    (dict(credor="CG9990010", nome="DARJ Execução Fiscal Dívida Ativa"), S.TRIBUTO),
    (dict(credor="CG3802931", nome="SIG SAUER INC."), S.FORNECEDOR),
    (dict(credor="CG0012855", nome="DRA SUL FLUMINENSE", natureza="339039"), S.UNIDADE),
    (dict(credor="CG0006387", nome="FEMPO"), None),
    (dict(credor="PR2005518", nome="2020.05518-4"), S.SENTENCA),
    (dict(credor="123400", nome="FUNDO UNICO DE PREVIDENCIA"), S.FOLHA),
    (dict(credor="294200", nome="FUNDACAO SAUDE", natureza="339139"), S.ORGAO),
    (dict(credor="1" * 11, finalidade="6", observacao="Concessão de diária, destino Brasília"), S.DIARIA),
    (dict(credor="1" * 11, finalidade="6", observacao="Adiantamento para pronto pagamento"), S.UNIDADE),
    (dict(credor="1" * 11, finalidade="6", observacao="despesas miúdas de pronto pagamento"), S.UNIDADE),
    (dict(credor="1" * 11, finalidade="6", valor=8800.0), None),
    (dict(credor="1" * 11, observacao="férias e licenças prêmio não gozadas"), S.FOLHA),
    (dict(credor="1" * 11, observacao="LOCAÇÃO DO IMÓVEL situado na avenida"), S.FORNECEDOR),
    (dict(credor="1" * 11), None),
    (dict(credor="00394460010880", nome="MINISTÉRIO DA FAZENDA"), S.TRIBUTO),
    (dict(credor="60444437000146", nome="Light", natureza="339039"), S.TARIFA),
    (dict(credor="09127934000163", nome="Riocard", observacao="subsídio do Bilhete Único"), S.TRANSPORTE),
    (dict(credor="28126597000134", nome="Aae Do Iesk", juridica="3999"), S.REPASSE),
    (dict(credor="24006302000488", nome="IDEAS", natureza="339039", observacao="7º T.A. ao Contrato de Gestão 001/2022", juridica="3999"), S.REPASSE),
    (dict(credor="01606604000149", nome="Fundo Municipal De Saude", observacao="repasse fundo a fundo", juridica="1333"), S.REPASSE),
    (dict(credor="01606604000149", nome="Fundo Municipal De Saude", observacao="ressarcimento de remuneração pela cessão de servidor", juridica="1333"), S.FOLHA),
    (dict(credor="33663683000116", nome="UFRJ", observacao="Ressarcimento pela Cessão com ônus do servidor", juridica="1104"), S.FOLHA),
    (dict(credor="42713671000140", nome="ASSOCIACAO DE APOIO DO COLEGIO ESTADUAL", juridica="3999"), S.REPASSE),
    (dict(credor="05090293000169", nome="PRZ", observacao="NF 3482, sistema de gestão dos contratos de gestão e termo de fomento", juridica="2062"), S.FORNECEDOR),
    (dict(credor="1" * 11, observacao="Pagamento de resíduos de pensão"), S.FOLHA),
    (dict(credor="28715167000158", nome="Liesa", observacao="concessão de incentivo financeiro cultural", juridica="3999"), S.REPASSE),
    (dict(credor="05422000000101", nome="Agevap", juridica="3999"), None),
    (dict(credor="26906424000103", nome="SELETA", observacao="REFEIÇÕES - LOTE 06 DO PREGÃO ELETRÔNICO Nº 15/2022"), "Pregão"),
    (dict(credor="26906424000103", nome="SELETA", observacao="Termo de Ajuste de Contas nº 3"), "TAC"),
    (dict(credor="10324624000118", nome="MetrôRio", observacao="Termo de Ajustamento de Conduta - TAC Gávea"), S.TRANSPORTE),
    (dict(credor="26906424000103", nome="SELETA", observacao="NF 561"), S.FORNECEDOR)])
def test_classe_da_ordem_bancaria(ob, esperado):
    assert S.classe_ob(**{"nome": "", **ob}) == esperado


@pytest.mark.parametrize("obs,esperado", [
    ([(S.FOLHA, 80.0), (S.TRIBUTO, 20.0)], S.FOLHA),                      # encargo acompanha a folha
    ([(S.FORNECEDOR, 50.0), ("Pregão", 50.0)], "Pregão"),
    ([(S.FORNECEDOR, 90.0), ("Pregão", 10.0)], S.FORNECEDOR),             # processo guarda-chuva: a modalidade de um não é a dos outros
    ([("Dispensa", 50.0), ("Pregão", 50.0)], S.FORNECEDOR),               # duas modalidades ditas: não se escolhe uma
    ([(S.FORNECEDOR, 96.0), (S.TRIBUTO, 4.0)], S.FORNECEDOR),             # guia de retenção dentro do contrato
    ([(S.FORNECEDOR, 60.0), (S.FOLHA, 40.0)], None),
    ([(S.FORNECEDOR, 40.0), (None, 60.0)], None),                         # a maior parte do pago não se sabe o que é
    ([(S.TARIFA, 50.0), (S.DIVIDA, 50.0)], None), ([], None)])
def test_classe_do_processo_pede_90_por_cento(obs, esperado):
    assert S.classe_do_processo(obs) == esperado


def test_sem_tipo_le_o_siga_inteiro_a_ob_e_o_contrato_citado_e_nao_mexe_em_quem_ja_tem_tipo():
    con = sqlite3.connect(":memory:")
    con.executescript("""
      CREATE TABLE ne_siafe(numero, ug_emitente, processo, natureza); CREATE TABLE nl_siafe(numero, ug_emitente, ne);
      CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, processo, status, status_envio, tipo_regularizacao, nl, credor, nome_credor, finalidade,
                                         vinculacao_pagamento, valor);
      CREATE TABLE ordens_bancarias(numero_ob, ug_codigo, valor, observacao);
      CREATE TABLE contratos_siga(processo, tipo_aquisicao, emergencial); CREATE TABLE compras_diretas_tcerj(processo, afastamento, enquadramento_legal);
      CREATE TABLE pncp_certame_datas(processo, modalidade, amparo_legal);
      CREATE TABLE empresas_min(cnpj_basico, natureza_cod); CREATE TABLE empresas_cadastro(cnpj_basico, natureza_cod);
      INSERT INTO contratos_siga VALUES('SEI-080001/000001/2025, SEI-080001/000011/2025', 'Pregão Eletrônico - Lei 8.666', '0'),
                                       ('SEI-080001/000002/2025', 'Dispensa de Licitação', '1'), ('SEI-080001/000009/2025', 'Solicitação de Compra', '0');
      INSERT INTO ne_siafe VALUES('NE7', '1', 'SEI-080001/000007/2025', '339139'); INSERT INTO nl_siafe VALUES('NL7', '1', 'NE7');
      INSERT INTO ordens_bancarias VALUES('OB3', '1', 10, 'NF 5, contrato do processo SEI-080001/000001/2025');""")
    ob = "INSERT INTO ob_orcamentaria_siafe VALUES(?, '1', ?, 'Contabilizado', '', '', ?, ?, ?, '2', '', 10)"
    for n, p, nl, c, nome in (("OB3", "SEI-080001/3/25", "", "2" * 14, "EMPRESA"), ("OB4", "SEI-080001/000004/2025", "", "CG0004700", "FOLHA DE PAGAMENTOS"),
                              ("OB5", "SEI-080001/000005/2025", "", "2" * 14, "EMPRESA"), ("OB6", "SEI-080001/000006/2025", "", "CG0006387", "FEMPO"),
                              ("OB8", "SEI-080001/000008/2025", "NL7", "294200", "FUNDACAO SAUDE"), ("OB9", "SEI-080001/000010/2025", "", "CG0004700", "FOLHA")):
        con.execute(ob, (n, p, nl, c, nome))
    antes = {"080001/000010/2025": "Convênio, parceria e repasse", "080001/000007/2025": M.SEM_TIPO}
    t = {k[7:13]: v for k, v in M.pelo_pagamento(con, antes).items()}
    assert t == {"000001": "Pregão", "000011": "Pregão", "000002": "Emergencial", "000003": "Pregão", "000004": S.FOLHA, "000005": S.FORNECEDOR, "000006": M.SEM_TIPO,
                 "000007": S.ORGAO, "000008": S.ORGAO, "000010": "Convênio, parceria e repasse"}
