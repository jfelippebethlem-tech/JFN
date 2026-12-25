# -*- coding: utf-8 -*-
"""25/12/2026: a rescisão que só o Diário Oficial registra tem de cortar o prazo do contrato no cadastro, e só com prova de que é ele."""
import sqlite3
from datetime import date

import pytest

from compliance_agent import rescisoes_doerj as R
from compliance_agent.vigencia import janelas_contratuais

EXTRATO = ("INSTRUMENTO: Contrato n° 510/2024. Processo Eletrônico de Dis- pensa nº 02313/2024. PA R T E S : Fundação Saúde e ENGE SERVICE "
           "ENGENHARIA E SERVIÇOS LT- DA. O B J E TO : apoio técnico assistencial (lote 5) no Pronto Socorro Hamilton Agostinho (SEAP). "
           "VALOR TOTAL: R$ 12.162.329,40 (doze milhões). DATA DA ASSINATURA: 01/01/2025. Id: 2618000 ")
AVISO = ("AV I S O FICA, a empresa ENGE SERVICE ENGENHARIA E SERVIÇOS LT- DA, NOTIFICADA da decisão de rescisão unilateral, a contar de 30/06/2025, "
         "dos Con- tratos nº. 385/2024 e 510/2024, com fundamento no artigo 137. Id: 2658231 ")
OUTRO = "Contrato nº 004/2024. PARTES: DEGASE e K8.COM. DATA DA ASSINATURA: 01/05/2025. Id: 2658232"


@pytest.fixture
def base(tmp_path):
    def montar(*textos, contratos=(("2024010508", "ENGE SERVICE ENGENHARIA E SERVIÇOS LTDA ME", 12162329.40),)):
        p = tmp_path / "b.db"
        con = sqlite3.connect(p)
        con.executescript("CREATE TABLE publicacoes_doerj (id INTEGER PRIMARY KEY, data_publicacao, texto);"
                          "CREATE VIRTUAL TABLE fts_doerj USING fts5(texto, content=publicacoes_doerj, content_rowid=id);"
                          "CREATE TABLE contratos_siga (contratacao, fornecedor, valor_contrato REAL, cnpj, regime, tipo_aquisicao, data_contratacao, "
                          "data_assinatura, vig_inicio, vig_fim);")
        for i, t in enumerate(textos, 1):
            con.execute("INSERT INTO publicacoes_doerj VALUES (?, '2025-06-30', ?)", (i, t))
            con.execute("INSERT INTO fts_doerj(rowid, texto) VALUES (?, ?)", (i, t))
        for n, f, v in contratos:
            con.execute("INSERT INTO contratos_siga VALUES (?,?,?,'11676676000116','Lei 14.133/2021','Dispensa de Licitação','2024-12-20','2025-01-01',"
                        "'2025-01-01','2026-01-01')", (n, f, v))
        con.commit()
        con.close()
        return p
    return montar


def test_rescisao_do_diario_corta_o_prazo(base):
    p = base(EXTRATO, AVISO + OUTRO)
    assert janelas_contratuais(sqlite3.connect(p))["2024010508"][1] == date(2026, 1, 1)      # sem a tabela, vale o cadastro
    assert R.gravar(p) == 1 and R.gravar(p) == 1                                             # refazer não duplica
    assert janelas_contratuais(sqlite3.connect(p))["2024010508"] == (date(2025, 1, 1), date(2025, 6, 30))


@pytest.mark.parametrize("textos, contratos", [
    ((AVISO,), None),                                                                        # sem extrato não há ponte entre os números
    ((EXTRATO.replace("12.162.329,40", "12.162.329,41"), AVISO), None),                      # valor diferente
    ((EXTRATO, AVISO.replace("ENGE SERVICE", "OUTRA FIRMA")), None),                         # número igual, empresa diferente
    ((EXTRATO, AVISO.replace("NOTIFICADA da decisão de", "notificada para defesa prévia sobre")), None),
    ((EXTRATO, AVISO.replace("NOTIFICADA da decisão de", "e torna sem efeito a")), None),
    ((EXTRATO, AVISO), (("1", "ENGE SERVICE LTDA", 12162329.40), ("2", "ENGE SERVICE LTDA", 12162329.40))),   # dois do mesmo valor
])
def test_sem_prova_nao_corta(base, textos, contratos):
    p = base(*textos, **({"contratos": contratos} if contratos else {}))
    assert R.gravar(p) == 0


def test_objeto_publicado_diz_a_unidade_do_lote(base):
    con = sqlite3.connect(base(EXTRATO + OUTRO))
    assert "HAMILTON AGOSTINHO" in R.objeto_publicado(con, "ENGE SERVICE ENGENHARIA", 12162329.40)
    assert R.objeto_publicado(con, "OUTRA FIRMA", 12162329.40) == ""
    assert R.objeto_publicado(con, "ENGE SERVICE ENGENHARIA", 5.0) == ""


def test_sigla_de_duas_letras_faz_parte_do_nome():
    """«VB Serviços Comércio e Administração» virava só ADMINISTRACAO, que casa com qualquer secretaria."""
    assert R._nome("VB SERVIÇOS COMERCIO E ADMINISTRAÇÃO LTDA") == ["VB", "ADMINISTRACAO"]
    assert R._nome("ENGE SERVICE ENGENHARIA E SERVIÇOS LTDA ME") == ["ENGE", "SERVICE"]


def test_numero_do_contrato_nao_casa_em_data():
    assert not R.re.compile(r"contrato[^/]{0,15}?(?<!\d)0*1/2024", R.re.I).search("contrato assinado em 11/01/2024")


def test_dois_extratos_no_mesmo_id_nao_se_misturam():
    ato = R._limpo("INSTRUMENTO: Contrato nº 170/2021. PARTES: SEPM e E. TAMUSSINO & CIA LTDA. OBJETO: aquisição. "
                   "INSTRUMENTO: Termo de Rescisão ao Contrato nº 111/2021. PARTES: SEPM e a empresa NOVA LINEA COMERCIO LTDA. OBJETO: rescisão.")
    trechos = list(R._trechos(ato))
    assert len(trechos) == 1
    assert "NOVA LINEA" in trechos[0][0] and "TAMUSSINO" not in trechos[0][0] and "170/2021" not in trechos[0][0]


def test_cancelar_um_item_nao_encerra_o_contrato():
    assert R._RX_NAO_ENCERRA.search("RESCISAO UNILATERAL REFERENTE AO CANCELAMENTO DA AQUISICAO DO ITEM 01 DO OBJETO DO CONTRATO")


@pytest.mark.parametrize("texto,encerra", [("TERMO DE RESCISAO UNILATERAL PARCIAL AO CONTRATO NO 241/2026/HUPE", False),
                                           ("RESCISAO UNILATERAL DO CONTRATO NO 61/2022, PELA INEXECUCAO PARCIAL DO CONTRATO", True)])
def test_rescisao_parcial_nao_encerra_mas_inexecucao_parcial_sim(texto, encerra):
    assert bool(R._RX_NAO_ENCERRA.search(texto)) is not encerra


def test_processo_vem_antes_do_instrumento(base):
    """O número do processo abre o extrato dele, e não fecha o do vizinho."""
    con = base("PROCESSO Nº SEI-080007/001111/2023. INSTRUMENTO: 1º Termo ao Contrato nº 001/2024. PARTES: Fundação Saúde e BETA SERVIÇOS LTDA. OBJETO: limpeza na UPA Penha. "
               "PROCESSO Nº SEI-080007/002700/2023. INSTRUMENTO: 4º Termo Aditivo ao Contrato nº 011/2024. PARTES: Fundação Saúde e a SALUS SERVIÇOS MÉDICOS LTDA. OBJETO: plantões no HECC. ")
    con = con if isinstance(con, sqlite3.Connection) else sqlite3.connect(con)
    achado = R.objeto_do_processo(con, "SALUS SERVIÇOS MÉDICOS LTDA", "SEI-080007/002700-A/2023, SEI-080007/002700-B/2023")
    assert "HECC" in achado and "PENHA" not in achado
    assert R.objeto_do_processo(con, "BETA SERVIÇOS LTDA", "SEI-080007/002700-A/2023") == ""
