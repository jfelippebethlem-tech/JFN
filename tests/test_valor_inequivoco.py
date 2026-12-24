# -*- coding: utf-8 -*-
"""Leitor único de valor (`collectors/formato.valor_inequivoco`) e os chamadores que largaram a própria cópia.

24/12/2026: cada módulo lia o mesmo texto de um jeito — "1234.56" virava 123.456,00 no detector de duplicidade e
1.234,56 na auditoria do mesmo contrato; "1.234,56" virava None nos detectores. O leitor aceita as duas grafias e
RECUSA a que não dá para decidir ("1.234": mil e poucos ou um e pouco?). Recusa é INDISPONÍVEL, nunca zero.
"""
from __future__ import annotations

import pytest

from compliance_agent.collectors.formato import ValorIlegivel, valor_exigido, valor_inequivoco

# grafias que só têm uma leitura
LEGIVEIS = [
    (90419.0, 90419.0), (0, 0.0), ("90419", 90419.0), ("90.419,00", 90419.0), ("R$ 1.234.567,89", 1234567.89),
    ("1234,5", 1234.5), ("1.234.567", 1234567.0), ("1234.567,89", 1234567.89),
    ("1234.56", 1234.56), ("1234.5", 1234.5), ("90419.00", 90419.0), ("0.123", 0.123), ("0.5", 0.5),
    ("1234.567", 1234.567), ("-1.234,56", -1234.56), ("-12.5", -12.5), ("0,65", 0.65), (" 7,60 ", 7.6),
]
# ambíguas ou que não são número
RECUSADAS = ["1.234", "36.800", "-1.234", "R$ 1.234", "1,234.56", "1.23,45", "1.2.3", "1.2345.678", "12a", "abc", "-",
             "", "   ", None, True, float("nan"), float("inf"), "nan", "inf", "7,60%"]


@pytest.mark.parametrize("texto,valor", LEGIVEIS)
def test_grafia_de_uma_so_leitura(texto, valor):
    assert valor_inequivoco(texto) == valor_exigido(texto) == pytest.approx(valor)


@pytest.mark.parametrize("texto", RECUSADAS)
def test_grafia_ambigua_ou_ilegivel_e_recusada(texto):
    assert valor_inequivoco(texto) is None
    with pytest.raises(ValorIlegivel):
        valor_exigido(texto)


# ── chamadores: as grafias em que o leitor antigo acertava continuam com o mesmo número ──
PARIDADE = [(90419.0, 90419.0), ("90419", 90419.0), ("90.419,00", 90419.0), ("1.234.567,89", 1234567.89)]


@pytest.mark.parametrize("texto,valor", PARIDADE)
def test_duplicidade_paridade(texto, valor):
    from compliance_agent.duplicidade_competencia import _money
    assert _money(texto) == pytest.approx(valor)


def _obs_dobradas(valor):
    return [{"competencia": c, "valor": valor, "re": f"RE{i}", "pd": f"PD{i}", "numero_ob": f"OB{i}",
             "status": "Contabilizado", "data_emissao": f"10/0{i}/2025"}
            for i, c in enumerate(("01/2025", "02/2025", "02/2025", "03/2025"), 1)]


def test_duplicidade_le_ponto_decimal_sem_multiplicar_por_cem():
    from compliance_agent.duplicidade_competencia import detectar
    texto, numero = detectar(_obs_dobradas("90419.55")), detectar(_obs_dobradas(90419.55))
    assert texto == numero and "90.419,55" in texto[-1]["evidencia"]     # antes: 9.041.955,00
    assert not any(f["tipo_indicio"] == "competencia_dobrada" for f in detectar(_obs_dobradas("234.56")))  # era 23.456,00


def test_duplicidade_valor_ilegivel_nao_vira_mes_sem_duplicidade():
    from compliance_agent.duplicidade_competencia import detectar
    for ruim in ("1.234", "ilegível", None):
        with pytest.raises(ValorIlegivel):
            detectar(_obs_dobradas(ruim))


@pytest.mark.parametrize("texto,valor", PARIDADE + [("90419.00", 90419.0), ("7,60", 7.6), (3.5, 3.5)])
def test_auditoria_paridade(texto, valor):
    from compliance_agent.auditoria_contrato import _money
    assert _money(texto) == pytest.approx(valor)


def test_auditoria_valor_ilegivel_deixa_o_teste_indisponivel():
    from compliance_agent.auditoria_contrato import auditar_contrato

    def achado(codigo, **dados):
        return next(a for a in auditar_contrato(dados)["achados"] if a["codigo"].lstrip("_").startswith(codigo))
    # piso: "" virava 0,00 e saía CONFIRMADO "salário-base 0,00 < piso"; "1.800" virava 1,80 e também
    for ruim in ("", "ilegível", "1.800"):
        a = achado("T14", planilha={"salario_base": ruim}, cct_piso=1500.0)
        assert a["status"] == "INDISPONIVEL" and "valor" in a["evidencia"]
    assert achado("T14", planilha={"salario_base": "1.400,00"}, cct_piso="1500.00")["status"] == "CONFIRMADO"
    # competência dobrada com valor que não se lê: INDISPONÍVEL, nunca AFASTADO
    assert achado("T07", obs=_obs_dobradas("90.419,55"))["status"] == "INDICIO"
    assert achado("T07", obs=_obs_dobradas("ilegível"))["status"] == "INDISPONIVEL"


@pytest.mark.parametrize("texto,valor", PARIDADE)
def test_resolvedor_paridade_e_numero(texto, valor):
    from tools.resolver_duplicidade_nf import _money
    assert _money(texto) == pytest.approx(valor)


def test_resolvedor_nao_multiplica_numero_nem_ponto_decimal():
    from tools.resolver_duplicidade_nf import _money
    assert _money(1234.5) == 1234.5 and _money("1234.56") == 1234.56      # antes: 12.345,00 e 123.456,00
    assert _money("1.23,45") is None and _money("ilegível") is None


def test_x4_quantidade_em_grafia_brasileira_conta():
    from compliance_agent.detectores.x4_carona_abusiva import X4CaronaAbusiva

    def rodar(registrado, adesao):
        return X4CaronaAbusiva().avaliar({"processo": "P", "ata": {"orgao_gerenciador": "G", "itens": [
            {"item": "1", "quantitativo_registrado": registrado}]},
            "adesoes": [{"item": "1", "aderente": "A", "quantidade": adesao}]})
    ref = rodar(1000.0, 1234.56)
    assert ref.valores["violacoes_individuais_50pct"]
    assert rodar("1.000,00", "1.234,56").valores == ref.valores == rodar("1000.00", "1234.56").valores
    assert rodar("1.000,00", "1.234").valores["n_adesoes"] == 0            # ambígua: não conta como 1,234


def _e1(quantitativos, exigido):
    from compliance_agent.detectores.e1_barreira import E1Barreira
    return E1Barreira().avaliar({"processo": "P", "valor_estimado": 1_000_000.0, "quantitativos": quantitativos,
                                 "exigencias_habilitacao": [{"tipo": "atestado", "texto": "atestado de capacidade tecnica",
                                                             "quantitativo_exigido": exigido}]})


def test_e1_quantitativo_em_grafia_brasileira_conta():
    ref = _e1({"a": 1000.0}, 1200.5)
    assert ref.status == "confirmado"
    assert _e1({"a": "1.000,00"}, "1.200,50").score == ref.score == _e1({"a": "1000.00"}, "1200.50").score


def test_e1_item_ilegivel_nao_encolhe_o_total_licitado():
    # antes: o item ilegível somava 0, o licitado caía de 10.100 para 110 (ou 100) e a exigência de 200 virava ">100%" (crítico)
    for total in ({"a": 100.0, "b": "10.000"}, [100.0, "ilegível"]):
        r = _e1(total, 200.0)
        assert r.valores["quantitativo_licitado"] is None and r.status != "confirmado"
    assert _e1({"a": 100.0, "b": 10000.0}, 200.0).valores["quantitativo_licitado"] == 10100.0


def test_x12_quantidade_em_grafia_brasileira_conta():
    from compliance_agent.detectores.x12_benford_quantitativos import _num
    assert [_num(v) for v in ("1.234,56", "1234.56", 1234.56, 7, "12")] == [1234.56, 1234.56, 1234.56, 7.0, 12.0]
    assert [_num(v) for v in ("1.234", "", None, 0, -5, "abc", float("nan"))] == [None] * 7


def test_priorizacao_paridade_e_ponto_decimal():
    from compliance_agent.priorizacao import _num
    assert [_num(t) for t, _ in PARIDADE] == [pytest.approx(v) for _, v in PARIDADE]
    assert _num("60000.50") == 60000.5 and _num("2.5") == 2.5              # antes: 6.000.050 e 25
    assert [_num(v) for v in ("1.234", "", None, "abc")] == [None] * 4
