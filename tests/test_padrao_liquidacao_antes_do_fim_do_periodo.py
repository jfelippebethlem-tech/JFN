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
    i = {**L.antecipada(_nl("para serviço de vigilância no HUPE EM DEZEMBRO/26; PE 397/25")), "doc": "doc 9 (148596637)"}
    assert (i["nl"], i["ug"], i["fim"].isoformat()) == ("2026NL07259", "404300", "2026-12-31")
    a = L.achado("SEI-260006/058112/2026", [dict(i)], [_ob("14/12/2026")])
    assert (a["sinal"], a["grau"], a["valor_pago_antes"]) == ("pago_antes_do_fim", "forte", 1500000.0)
    assert "17 dias antes" in a["prova"] and "Inocentes não excluídas" in a["porque"]
    for obs in ([], [_ob("05/01/2027")], [_ob("14/12/2026", ug="180100")]):          # sem OB, OB depois do fim, OB de outra UG com o mesmo número de NL
        a = L.achado("SEI-260006/058112/2026", [dict(i)], obs)
        assert (a["sinal"], a["grau"], a["valor_pago_antes"]) == ("liquidado_antes_do_fim", "medio", 0.0)


def test_negativo_consumo_parcela_tributo_quinzena_e_anulacao():
    for obs in ("Fornecimento de água, mês de dezembro/2026", "Termo de Colaboração nº 01/2026, competência dezembro de 2026", "DARF competência 12/2026", "Contrato de Gestão nº 011/2021, competência: dezembro/2026",
                "Medição, período: 01 a 10/12/2026", "Limpeza, competência novembro de 2026", "Vale transporte ref dezembro/26", "Anulação, competência dezembro de 2026",
                "Vigilância, competência dezembro de 2027", "Vigilância, contrato com vigência até dezembro/2026", ""):
        assert L.antecipada(_nl(obs)) is None, obs
    ok = "Limpeza, competência dezembro de 2026"
    assert L.antecipada(_nl(ok)) and L.antecipada(_nl(ok, emissao="28/12/26")) is None, "folga menor que 4 dias"
    assert L.antecipada(_nl(ok, natureza="339030")) is None and L.antecipada(_nl(ok, credor="02 - LIGHT SERVICOS")) is None
    assert L.antecipada(_nl(ok, alteracao="Anulação 2026NL00001")) is None and L.antecipada("Relatório de dezembro de 2026") is None
