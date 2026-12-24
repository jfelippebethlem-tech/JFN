# -*- coding: utf-8 -*-
"""TAC pago sem prova de que se apurou quem deu causa (24/12/2026). Os textos são trechos reais dos processos, sem nome."""
from compliance_agent import tac_apuracao as T

P = "080002/000001/2026"


def test_instaurada_e_o_que_diz_que_foi_aberta():
    for t in ("a competente sindicância foi instaurada no bojo do processo SEI-080001/008993/2026 com o intuito de averiguar os fatos",
              "R.: esclarecemos que foi publicada portaria referente à composição da Comissão de Sindicância que irá conduzir os trabalhos",
              "* SINDICÂNCIA: SEI-030001/050369/2026 * DECLARAÇÃO DE TIPIFICAÇÃO DE DESPESA",
              "para fins de instauração de sindicância foi aberto o SEI-080001/013232/2024, conforme informado no despacho"):
        assert T.apuracao(t, P)[0] == "instaurada", t


def test_cobrar_recomendar_ou_perguntar_nao_e_instaurar():
    for t in ("III - comprovação de abertura de procedimento administrativo para apuração de responsabilidade de agentes públicos",
              "recomenda-se que o setor técnico consigne as medidas acerca da instauração de sindicância para apuração de responsabilidade dos agentes",
              "encaminhamos o p.p. para parecer prévio sobre a necessidade de apuração de responsabilidade de quem deu causa",
              "CHECKLIST: TERMO DE AJUSTE DE CONTAS foi instaurada sindicância para apuração de responsabilidades dos agentes públicos envolvidos? N/A",
              f"apuração de responsabilidade do agente público: o levantamento da sindicância consta do SEI-{P}"):
        assert T.apuracao(t, P)[0] == "pedida", t
    assert T.apuracao("certidão: dívidas que venham a ser apuradas de responsabilidade do contribuinte", P) is None
    assert T.apuracao("folha de ponto", P) is None


def test_o_trecho_guardado_nao_traz_cpf():
    assert "123" not in T.apuracao("servidor CPF 123.456.789-00 em sindicância", P)[1]


def test_nivel_pela_cadeia_e_o_que_nao_se_avalia():
    procs = [(p, "11111111", "ALFA", 100.0, 40) for p in ("A", "B", "C", "D")] + [("E", "11111111", "ALFA", 100.0, 0)]
    achados = [("A", "d1", "pedida", "x"), ("B", "d1", "pedida", "x"), ("C", "d1", "pedida", "x"), ("C", "d2", "instaurada", "y")]
    pend = [("D", "Despacho de Encaminhamento 123"), ("A", "Folha de ponto 9")]
    r = T.sem_apuracao(procs, achados, pend, [{"processos": ["B"], "meses": 8}])
    assert [(x["processo"], x["nivel"], x["cadeia"]) for x in r["itens"]] == [("B", "medio", 8), ("A", "medio", 0)]
    assert r["com_apuracao"] == 1 and r["nao_avaliados"] == 2       # D: despacho não lido; E: nada lido com esta regra
