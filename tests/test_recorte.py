"""Recorte por período ou governo (config/governos.yaml) e cobertura honesta por fonte."""
from datetime import date

import pytest

from compliance_agent import governo_couto, recorte as R


def test_governos_em_ordem_sem_buraco_nem_sobreposicao():
    gs = R.governos()
    assert [g["id"] for g in gs] == ["pezao", "witzel", "castro", "couto", "douglas_ruas"]
    for a, b in zip(gs, gs[1:]):
        assert date.fromisoformat(a["ate"]).toordinal() + 1 == date.fromisoformat(b["de"]).toordinal()


def test_couto_bate_com_o_marco_do_codigo():
    assert R.governo("couto")["de"] == governo_couto.INICIO


def test_janela_por_governo_corta_no_hoje():
    hoje = date(2026, 11, 29)
    assert R.janela(governo="castro", hoje=hoje) == ("2020-08-28", "2026-03-22")
    assert R.janela(governo="couto", hoje=hoje) == ("2026-03-23", "2026-11-29")
    assert R.janela(governo="douglas_ruas", hoje=hoje) is None            # ainda não começou


def test_janela_por_periodo_e_intersecao_com_governo():
    hoje = date(2026, 11, 29)
    assert R.janela(de="2025-01-01", ate="2025-12-31", hoje=hoje) == ("2025-01-01", "2025-12-31")
    assert R.janela(governo="witzel", de="2020-01-01", hoje=hoje) == ("2020-01-01", "2020-08-27")
    assert R.janela(hoje=hoje) == (None, "2026-11-29")                    # Todos
    with pytest.raises(ValueError):
        R.janela(governo="nao_existe")
    with pytest.raises(ValueError):
        R.janela(de="2025-12-31", ate="2025-01-01")


def test_cobertura_honesta_por_fonte():
    assert R.cobertura("ob", "2022-01-01", "2022-12-31")["estado"] == "COMPLETO"
    c = R.cobertura("ob", "2019-01-01", "2020-08-27")                     # Witzel: só SIAFE antigo parcial
    assert c["estado"] == "PARCIAL" and "não é o total" in c["nota"]
    assert R.cobertura("ob", "2014-04-04", "2015-12-31")["estado"] == "INDISPONIVEL"
    c = R.cobertura("ob", "2014-04-04", "2018-12-31")                     # Pezão: 2016–2018 parcial, antes nada
    assert c["estado"] == "PARCIAL" and c["coberto_de"] == "2016-01-01"
    assert R.cobertura("contratos", "2014-04-04", "2018-12-31")["estado"] == "COMPLETO"
    assert R.cobertura("territorio", "2020-08-28", "2026-03-22")["estado"] == "PARCIAL"
    assert R.cobertura("contratos", None, "2026-11-29")["estado"] == "PARCIAL"   # "Todos" pega antes de 2011
