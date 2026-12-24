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
