# -*- coding: utf-8 -*-
"""C5 (pedido 47): o mapa de perícia por tipo de processo sai do código e dos dados, e diz o que ficou sem cobertura."""
import sqlite3

import pytest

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
    (dict(naturezas=["339093"]), "Indenização, exercício anterior e sentença"),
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
