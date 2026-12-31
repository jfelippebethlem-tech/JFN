# -*- coding: utf-8 -*-
"""boletim_rateado_por_igual — SEEDUC, CIEP 513 (99506056), e uma medição com avanço diferente por item como controle regular."""
from compliance_agent.padroes import boletim_rateado_por_igual as M

CIEP = ("Valor contratado Valor da medição Valor medido acumulado Saldo contratual R$ 3.802.154,24 300.000,00 R$ 300.000,00 R$ R$ 3.502.154,24 "
        "1.0 R$ 165.791,47 R$ 13.081,38 R$ 13.081,38 R$ 152.710,09 2.0 R$ 58.130,90 R$ 4.586,68 R$ 4.586,68 R$ 53.544,22 "
        "3.0 R$ 481.320,26 R$ 37.977,44 R$ 37.977,44 R$ 443.342,82 4.0 R$ 2.022.075,70 R$ 159.547,11 R$ 159.547,11 R$ 1.862.528,59 "
        "5.0 R$ 855.995,13 R$ 67.540,27 R$ 67.540,27 R$ 788.454,86 6.0 R$ 2.808,05 R$ 221,56 R$ 221,56 R$ 2.586,49 "
        "7.0 R$ 8.750,10 R$ 690,41 R$ 690,41 R$ 8.059,69 8.0 R$ 176.198,58 R$ 13.902,53 R$ 13.902,53 R$ 162.296,05 "
        "9.0 R$ 13.118,49 R$ 1.035,08 R$ 1.035,08 R$ 12.083,41 10.0 R$ 25.540,95 R$ 2.015,25 R$ 2.015,25 R$ 23.525,70")


def _linha(a, b):
    f = lambda v: f"{v:,.2f}".replace(",", "x").replace(".", ",").replace("x", ".")  # noqa: E731
    return f"R$ {f(a)} R$ {f(b)} R$ {f(b)} R$ {f(a - b)} "


def test_positivo_ciep_todos_os_itens_a_7_89_por_cento():
    r = M.julgar(M.itens(CIEP))
    assert (r["grau"], r["itens"], r["fogem"], round(100 * r["fracao"], 2)) == ("forte", 10, 0, 7.89)


def test_um_item_que_foge_em_dez_e_medio():
    t = CIEP.replace("R$ 25.540,95 R$ 2.015,25 R$ 2.015,25 R$ 23.525,70", "R$ 25.540,95 R$ 5.540,95 R$ 5.540,95 R$ 20.000,00")
    assert M.julgar(M.itens(t))["grau"] == "medio"


def test_negativo_cada_item_avanca_no_seu_ritmo():
    t = "".join(_linha(1000.0 * i, 1000.0 * i * f) for i, f in enumerate((.95, .8, .5, .1, .3, .9, .2, .4, .6, .7), 1))
    assert len(M.itens(t)) == 10 and M.julgar(M.itens(t)) is None


def test_negativo_medicao_unica_de_cem_por_cento_e_poucos_itens():
    assert M.julgar(M.itens("".join(_linha(1000.0 * i, 1000.0 * i) for i in range(1, 12)))) is None
    assert M.julgar(M.itens("".join(_linha(1000.0 * i, 100.0 * i) for i in range(1, 6)))) is None


def test_negativo_preco_com_e_sem_bdi_e_folha_de_pagamento():
    """SEI-330001/000749/2025 (99528388) e SEI-330001/000471/2025 (105380076): falsos da primeira varredura."""
    bdi = "".join(f"UN 24% 1,00 R$ {v} R$ {w} R$ 0,00 R$ 0,00 0,00 " for v, w in (("8.549,59 R$ 6.894,83", "8.549,59"), ("2.034,03 R$ 1.640,35", "2.034,03")))
    assert M.itens(bdi) == []
    assert M._TIT_FORA.search("Anexo 8 - Folha Analítica 24ª Medição (105380076)")


def test_negativos_lidos_nos_autos_cronograma_fopag_e_fgts_dentro_da_medicao():
    """31/12/2026: 4 dos 5 primeiros achados eram falsos (330001/000513/2025, 080001/000251/2025, 070002/022404/2025 e 007040/2024)."""
    for titulo in ("Anexo 5 - Cronograma 9ª Medição (101476185)", "Planilha FOPAG 03/2025 (97264186)"):
        assert M._TIT_FORA.search(titulo)
    assert not M._TIT_FORA.search("Boletim Consolidado nº 01 (99506056)")
    r = M.julgar(M.itens("".join(_linha(1000.0 * i, 80.0 * i) for i in range(1, 11))))
    assert r["grau"] == "forte" and M.e_o_fgts(r, "Base de cálculo do FGTS") and not M.e_o_fgts(r, "Medição da obra")
    assert not M.e_o_fgts(M.julgar(M.itens(CIEP)), "certidão do FGTS")
