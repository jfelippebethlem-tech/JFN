# -*- coding: utf-8 -*-
"""liquidacao_antes_do_fim_do_periodo: vigilância de dezembro (SEI-260006/058112/2026) × conta de consumo, parcela e quinzena."""
from __future__ import annotations

from compliance_agent.padroes import liquidacao_antes_do_fim_do_periodo as L


def _nl(obs, emissao="09/12/26", natureza="339039", credor="00000000000191 - VIGILANCIA X LTDA", alteracao=""):
    return (f"Nota de Liquidação Encerrado até Outubro Identificação Unidade Gestora Documento Emissão 404300 - UNIVERSIDADE (CNPJ: 1)\n2026NL07259 {emissao} Valor Bruto "
            f"Valor Líquido 1.603.084,67 Tipo de Alteração {alteracao} Detalhamento Nota de Empenho 2026NE00123 Credor {credor} Natureza {natureza} - Outros Observação {obs} "
            "Emitido/contabilizado por Y em 09/12/26")


def _ob(data, ug="404300", nl="2026NL07259"):
    return {"numero_ob": "2026OB09999", "ug_emitente": ug, "data_emissao": data, "nl": nl, "valor": 1500000.0}


def test_positivo_vigilancia_de_dezembro_paga_antes_do_fim():
    i = {**L.antecipada(_nl("para serviço de vigilância no HUPE EM DEZEMBRO/26; PE 397/25")), "doc": "doc 9 (148596637)", "atestado": True}
    assert (i["nl"], i["ug"], i["fim"].isoformat()) == ("2026NL07259", "404300", "2026-12-31")
    a = L.achado("SEI-260006/058112/2026", [dict(i)], [_ob("14/12/2026")])
    assert (a["sinal"], a["grau"], a["valor_pago_antes"]) == ("pago_antes_do_fim", "medio", 1500000.0) and "fechamento do exercício" in a["porque"]
    assert "17 dias antes" in a["prova"] and "Inocentes não excluídas" in a["porque"]
    for obs in ([], [_ob("05/01/2027")], [_ob("14/12/2026", ug="180100")]):          # sem OB, OB depois do fim, OB de outra UG com o mesmo número de NL
        a = L.achado("SEI-260006/058112/2026", [dict(i)], obs)
        assert (a["sinal"], a["grau"], a["valor_pago_antes"]) == ("liquidado_antes_do_fim", "fraco", 0.0)


def test_negativo_consumo_parcela_tributo_quinzena_e_anulacao():
    for obs in ("Fornecimento de água, mês de dezembro/2026", "Termo de Colaboração nº 01/2026, competência dezembro de 2026", "Desembolso descentralizado, competência dezembro de 2026", "DARF competência 12/2026", "Contrato de Gestão nº 011/2021, competência: dezembro/2026",
                "Medição, período: 01 a 10/12/2026", "Limpeza, competência novembro de 2026", "Vale transporte ref dezembro/26", "Anulação, competência dezembro de 2026",
                "Vigilância, competência dezembro de 2027", "Vigilância, contrato com vigência até dezembro/2026", ""):
        assert L.antecipada(_nl(obs)) is None, obs
    ok = "Limpeza, competência dezembro de 2026"
    assert L.antecipada(_nl(ok)) and L.antecipada(_nl(ok, emissao="28/12/26")) is None, "folga menor que 4 dias"
    assert L.antecipada(_nl(ok, natureza="339030")) is None and L.antecipada(_nl(ok, credor="02 - LIGHT SERVICOS")) is None
    assert L.antecipada(_nl(ok, alteracao="Anulação 2026NL00001")) is None and L.antecipada("Relatório de dezembro de 2026") is None


def test_forca_cai_quando_os_autos_explicam():
    """1ª varredura, 31/12/2026: 250 de 329 eram de dezembro e em 30 o atesto falava de outro mês."""
    i = {**L.antecipada(_nl("Limpeza, competência outubro de 2026", emissao="09/10/26")), "doc": "doc 1", "atestado": True}
    ob = [_ob("14/10/2026")]
    assert L.achado("P", [dict(i)], ob)["grau"] == "forte" and L.achado("P", [dict(i)], [])["grau"] == "medio"
    a = L.achado("P", [{**i, "outro_mes": (2026, 9)}], ob)
    assert a["grau"] == "fraco" and "09/2026" in a["porque"]
    longe = {**L.antecipada(_nl("Limpeza, competência dezembro de 2026", emissao="31/07/26")), "doc": "doc 2"}
    assert L.achado("P", [longe], [_ob("04/08/2026")])["grau"] == "fraco"
    assert L.achado("P", [{**i, "outro_mes": (2026, 9)}, dict(i)], ob)["grau"] == "forte", "vale a nota mais forte"
    assert L.achado("P", [{**i, "atestado": False}], ob)["grau"] == "medio", "só a nota diz o mês"
    a = L.achado("P", [{**i, "atestado": False, "diferenca": True}], ob)                       # SEI-080002/009267/2026
    assert a["grau"] == "fraco" and "repactuação" in a["porque"]


def test_mes_que_o_atesto_confere():
    assert L.meses_do_atesto("Atestamos os serviços do mês de Setembro/2026, nota 59, de 20/10/2026") == {(2026, 9)}
    assert L.meses_do_atesto("competência 09/2026 e período de março de 2026") == {(2026, 9), (2026, 3)}
    assert L.meses_do_atesto("Rio de Janeiro, 20 de outubro de 2026") == set()


def test_natureza_inocente_volta_como_fraco_com_o_motivo():
    """070002/024986/2026 (contrato de gestão) e as contas de consumo: a regra calava e a perícia dava grave sem saber por quê."""
    from compliance_agent.sinais_regras import _RX_INOCENTE
    for obs, motivo in (("Fornecimento de água, mês de dezembro/2026", "conta de consumo"), ("Vale transporte ref dezembro/26", "início do mês"),
                        ("Bolsa de estágio, competência dezembro de 2026", "valor fixo"), ("Contrato de Gestão nº 69/2022, competência dezembro de 2026", "parcela")):
        assert L.antecipada(_nl(obs)) is None
        i = {**L.antecipada(_nl(obs), calado=True), "doc": "doc 1"}
        a = L.achado("P", [i], [_ob("14/12/2026")])
        assert a["grau"] == "fraco" and motivo in _RX_INOCENTE.search(a["porque"])[1], obs
    i = {**L.antecipada(_nl("Contrato de Gestão nº 69/2022, competência dezembro de 2026", natureza="445051"), calado=True)}
    assert i["inocente"], "a natureza da transferência não está na lista de serviço"


def test_calada_so_aparece_sem_achado_de_verdade(monkeypatch):
    docs = {"a": _nl("Limpeza, competência dezembro de 2026"), "b": _nl("Fornecimento de água, mês de dezembro/2026").replace("NL07259", "NL07260")}
    monkeypatch.setattr(L.C, "ler", lambda pasta, man, d, teto=None: docs[d["i"]])
    monkeypatch.setattr(L.C, "docs", lambda man: [])
    monkeypatch.setattr(L.C, "numero_doc", lambda d: "doc " + d["i"])
    pasta = type("P", (), {"name": "1_2_2026"})()
    (b,), _ = L._do_processo(pasta, {}, [{"i": "a"}, {"i": "b"}])
    assert [i["nl"] for i in b["itens"]] == ["2026NL07259"]
    (b,), _ = L._do_processo(pasta, {}, [{"i": "b"}])
    assert [i["nl"] for i in b["itens"]] == ["2026NL07260"] and b["itens"][0]["inocente"]


def test_veiculo_sem_combustivel_nao_e_conta_de_consumo_e_iptu_e_valor_fixo():
    """420001/007358/2026: a frota locada «sem combustível» calava por conter «combust». 150016/038096/2026: cota de IPTU do imóvel locado."""
    frota = "locação de veículos, sem fornecimento de condutores e de combustíveis, tipo hatch, competência dezembro de 2026"
    assert L.antecipada(_nl(frota)) and L.antecipada(_nl(frota), calado=True) is None
    assert L.antecipada(_nl("locação de veículos sem motorista e sem combustível, competência dezembro de 2026"))
    assert L.antecipada(_nl("fornecimento de combustível, competência dezembro de 2026")) is None
    iptu = "COMP.: 12/2026 - REFERENTE A PGTO DE IPTU COTA 08/10 - LOCAÇÃO DO IMÓVEL"
    assert L.antecipada(_nl(iptu)) is None and "valor fixo" in L.antecipada(_nl(iptu), calado=True)["inocente"]


def test_adiantamento_a_servidor_tem_motivo_proprio():
    """350002/018302/2026: «parcela» do adiantamento de numerário saía como parcela de contrato de gestão."""
    i = L.antecipada(_nl("Concessão de adiantamento, 3ª parcela, mês de dezembro/2026"), calado=True)
    assert "adiantamento a servidor" in i["inocente"] and "gestão" not in i["inocente"]
    assert L.antecipada(_nl("Serviço de limpeza, adiantamento do mês de dezembro/2026")), "a palavra sozinha não inocenta"
