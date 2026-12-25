# -*- coding: utf-8 -*-
"""Funil da perícia (E11, `JFN_PERICIA_FUNIL`): desligado por padrão; sem sinal + valor baixo + fora do sorteio =
"SEM SINAL (código)" sem gastar IA; bandeira vai ao juízo com SÓ os documentos das bandeiras e as premissas; Sonnet
fecha o que não é grave; grau 2 / inválido / valor alto / sorteio sobem ao Opus, que prevalece. LLM sempre FALSO."""
import json

from compliance_agent.aplicacao.estagios import pericia_funil as F
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.llm import conferencia_risco as CR
from tests.test_estagio_periciar import ATESTO, DESPACHO, PROC, _acervo

OUTRO = "Ofício de encaminhamento de documentos diversos ao setor de protocolo, sem conteúdo decisório. " * 3
FATOS_BANDEIRA = [  # OB paga em 01/03 e o único atesto dos autos em 20/03: bandeira R_SEQ_PAGAMENTO
    {"doc_id": "sei:1000002", "tipo": "data", "valor": "20/03/2026", "descricao": "Data do atestado de realização",
     "citacao": "Atesto que os serviços foram prestados integralmente"},
]


def _sem_sorteio(monkeypatch):
    monkeypatch.setattr(CR, "sorteado", lambda chave: False)


def _juiz(grau, registro, nome):
    def j(sis, instr, docs):
        registro.append({"nome": nome, "instr": instr, "docs": [d.documento_id for d in docs]})
        cit = "Atesto que os serviços foram prestados integralmente"
        ach = [{"doc_id": "sei:1000002", "citacao": cit, "descricao": "pagamento antes do atesto", "grau": grau,
                "fundamento": "L4320 art. 62", "ponto": "X6", "forca_prova": "direta"}] if grau else []
        eixos = {n: {"grau": grau if n == "execucao" else 0, "pontos": {}, "achados": ach if n == "execucao" else [],
                     "lacunas": []} for n in P.eixos_pedidos()}
        return P.Julgamento(texto=json.dumps({"eixos": eixos}), motor=f"{nome}@teste")
    return j


def _docs():
    return [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO), ("Ofício (1000003)", OUTRO)]


def test_flag_desligada_por_padrao(monkeypatch):
    monkeypatch.delenv(F.ENV, raising=False)
    assert F.ativo() is False
    monkeypatch.setenv(F.ENV, "1")
    assert F.ativo() is True


def test_sem_sinal_valor_baixo_nao_chama_ia(tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, _docs())
    _sem_sorteio(monkeypatch)
    chamadas = []
    medidos = [  # as 3 regras de efeito MEDIDAS e sem sinal: contrato cobre a OB, atesto antes da OB, sem sanção
        {"doc_id": "sei:1000001", "tipo": "valor", "valor": "R$ 10.000,00", "descricao": "Valor total do contrato",
         "citacao": "Autorizo o pagamento de R$ 10.000,00"},
        {"doc_id": "sei:1000002", "tipo": "data", "valor": "20/02/2026", "descricao": "Data do atestado de realização",
         "citacao": "Atesto que os serviços foram prestados integralmente"}]
    r = F.periciar_funil(None, PROC, _juiz(0, chamadas, "sonnet"), _juiz(0, chamadas, "opus"), fatos=medidos,
                         ob_paga=5_000.0, datas_ob=["01/03/2026"], cnpj="11.222.333/0001-81", gravar=False,
                         sancoes=lambda c: [], suja=lambda c: None)
    assert chamadas == [] and r["estado_global"] == F.SEM_SINAL and r["grau_global"] is None
    assert all(e["estado"] == P.INCERTO for e in r["laudo"]["eixos"].values())     # nunca VERIFICADO/PROPOSTA


def test_valor_indisponivel_vai_ao_juizo(tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, _docs())
    _sem_sorteio(monkeypatch)
    t = F.triar([], ob_paga=None, chave=PROC)
    assert t["vai_ao_juizo"] and "valor_indisponivel" in t["motivos"]


def test_bandeira_vai_ao_juizo_so_com_os_docs_da_bandeira_e_sonnet_fecha(tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, _docs())
    _sem_sorteio(monkeypatch)
    ch = []
    r = F.periciar_funil(None, PROC, _juiz(1, ch, "sonnet"), _juiz(1, ch, "opus"), fatos=FATOS_BANDEIRA,
                         ob_paga=5_000.0, datas_ob=["01/03/2026"], cnpj=None, gravar=False)
    assert [c["nome"] for c in ch] == ["sonnet"]                       # grau 1, valor baixo: o Sonnet fecha
    assert "bandeira:R_SEQ_PAGAMENTO" in r["funil"]["triagem"]["motivos"]
    assert ch[0]["docs"] == ["sei:1000002", P.DOC_FATOS]               # só a peça da bandeira + o bloco de fatos
    assert "RESULTADOS DA CAMADA DETERMINÍSTICA" in ch[0]["instr"] and "BANDEIRA" in ch[0]["instr"]
    assert r["grau_global"] == 1 and r["laudo"]["eixos"]["execucao"]["achados"][0]["estado"] == "VERIFICADO"


def test_grau_2_do_sonnet_sobe_ao_opus_e_o_opus_prevalece(tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, _docs())
    _sem_sorteio(monkeypatch)
    ch = []
    r = F.periciar_funil(None, PROC, _juiz(2, ch, "sonnet"), _juiz(1, ch, "opus"), fatos=FATOS_BANDEIRA,
                         ob_paga=5_000.0, datas_ob=["01/03/2026"], cnpj=None, gravar=False)
    assert [c["nome"] for c in ch] == ["sonnet", "opus"]
    assert r["grau_global"] == 1 and r["julgamentos"][1]["motivos"] == ["grave"]


def test_valor_alto_sobe_ao_opus(monkeypatch):
    _sem_sorteio(monkeypatch)
    c = {"execucao": {"grau": 1}}
    assert F.sobe_ao_opus(c, ob_paga=50_000_000.0, chave=PROC) == ["valor_alto"]
    assert F.sobe_ao_opus(c, ob_paga=5_000.0, chave=PROC) == []
    assert F.sobe_ao_opus(None, ob_paga=5_000.0, chave=PROC) == ["sonnet_invalido_ou_absteve"]


def test_sem_cota_do_sonnet_nao_marca_periciado(tmp_path, monkeypatch):
    import pytest
    _acervo(tmp_path, monkeypatch, _docs())
    _sem_sorteio(monkeypatch)
    with pytest.raises(P.SemCota):
        F.periciar_funil(None, PROC, lambda *a: None, lambda *a: None, fatos=FATOS_BANDEIRA, ob_paga=5_000.0,
                         datas_ob=["01/03/2026"], cnpj=None, gravar=False)


def test_situacao_mede_o_credor_e_as_ob_pagas_a_ele():
    """29/11: o CNPJ citado nos fatos não era o credor das OB → falso positivo. A situação é do credor, com as OB dele."""
    from compliance_agent.aplicacao.estagios import pericia_funil as F
    ob = [("30/12/2025", 5801338.4)]
    por = {"30570278000165": ob, "CG0012858": [("24/03/2026", 6600.0)]}
    assert F._alvo_situacao(None, "41308762000137", por) == ("30570278000165", ob)               # credor, não o fato
    assert F._alvo_situacao("41.308.762/0001-37", None, por) == ("41308762000137", None)         # do contrato, sem OB a ele
    assert F._alvo_situacao(None, "41308762000137", {"CG0012858": [("24/03/2026", 1.0)]}) == ("41308762000137", None)
    assert F._alvo_situacao(None, None, None) == (None, None)


def test_data_abertura_e_da_empresa_nao_da_filial(tmp_path):
    """29/11: filial aberta em 2024 de empresa de 1967 parecia 'aberta às vésperas'. Idade = estabelecimento mais antigo."""
    import sqlite3
    from compliance_agent.investigacao_dd import data_abertura
    db = tmp_path / "receita_estab.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE estabelecimentos (cnpj TEXT, cnpj_basico TEXT, data_inicio_atividade TEXT)")
    c.executemany("INSERT INTO estabelecimentos VALUES (?,?,?)", [("32410037000184", "32410037", "19670621"),
                  ("32410037002047", "32410037", "20240509"), ("11111111000100", "11111111", "00000000")])
    c.commit(); c.close()
    assert str(data_abertura("32.410.037/0020-47", db)) == "1967-06-21"
    assert data_abertura("11111111000100", db) is None and data_abertura("99999999000100", db) is None


def test_ob_a_ente_publico_separada_de_pagamento_a_fornecedor():
    """350005/004838/2025: OB da UG 261100 à UG 266500 saía como «pago» num conserto de viatura."""
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE empresas_min (cnpj_basico TEXT, natureza_cod TEXT)")
    con.execute("INSERT INTO empresas_min VALUES ('42498600', '1023'), ('11222333', '2062')")
    por = {"266500": [("18/06/2026", 5387372.04)], "42498600000171": [("01/07/2026", 10.0)],
           "11222333000181": [("02/07/2026", 900.0)], "12345678901": [("02/07/2026", 7.0)]}
    assert F.pago_a_ente_publico(por, con) == 5387382.04
    assert F.pago_a_ente_publico({"11222333000181": [("02/07/2026", 900.0)]}, con) == 0.0 == F.pago_a_ente_publico(None, con)


def test_cadeia_de_empenho_sai_do_siafe():
    import sqlite3
    from datetime import date

    from compliance_agent.aplicacao.estagios import pericia_funil as F
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, credor, competencia, nl, status, status_envio, valor,
        processo, data_emissao, gd, pd, tipo_regularizacao, nome_credor, exercicio);
      CREATE TABLE nl_siafe(numero, ug_emitente, ne);
      CREATE TABLE ne_siafe(numero, ug_emitente, data_emissao, natureza, tipo_alt);
      INSERT INTO ob_orcamentaria_siafe VALUES
        ('2026OB1','1','11222333000181','09/2026','2026NL1','Contabilizado','Processado e Pago',10.0,
         'SEI-080001/038649/2026','05/11/2026','','','','X',2026),
        ('2026OB2','1','11222333000181','10/2026','2026NL2','Contabilizado','Processado e Pago',10.0,
         'SEI-080001/038649/2026','05/11/2026','','','','X',2026);
      INSERT INTO nl_siafe VALUES ('2026NL1','1','2026NE1');
      INSERT INTO ne_siafe VALUES ('2026NE1','1','22/10/2026','339039','');""")
    com_ne, sem_ne = F.cadeia_empenho_siafe("080001/038649/2026", c)
    assert (com_ne["fim_competencia"], com_ne["data_ne"], com_ne["natureza"]) == (date(2026, 9, 30), date(2026, 10, 22), "339039")
    assert sem_ne["ne"] is None and sem_ne["data_ne"] is None                  # NE não coletada = lacuna, não some
    assert F.cadeia_empenho_siafe("080001/038649/2026", sqlite3.connect(":memory:")) is None      # nó sem SIAFE
