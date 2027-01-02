# -*- coding: utf-8 -*-
"""valor_empenhado_antes_de_medir — EMOP × Scalle (SEI-330003/000737/2026) e os falsos positivos vistos no acervo."""
from datetime import date

from compliance_agent.padroes.valor_empenhado_antes_de_medir import casar, medicoes


def _ne(numero, dia, valor):
    return {"numero": numero, "data": dia, "valor": valor, "processo": "330003/000737/2026"}


SCALLE = "Medição número 01.1 Etapa 005 Período de Execução 21/02/2026 a 28/02/2026 Valor Total R$ 25.186.248,54 (Vinte e cinco milhões"


def test_positivo_scalle():
    m = medicoes(SCALLE)
    assert m == {(date(2026, 2, 21), date(2026, 2, 28), 25186248.54)}
    r = casar(m, [_ne("2026NE00162", date(2026, 2, 20), 25186279.34)])
    assert len(r) == 1 and r[0]["grau"] == "forte" and r[0]["faltavam"] == 8


def test_negativo_valor_do_contrato_nao_e_o_da_medicao():
    """SEHIS, SEI-490001/001208/2026: o empenho cobria o contrato inteiro; a medição foi de R$ 3.149.243,41."""
    assert medicoes("Período: 23/10/2026 a 15/11/2026 Valor contratado: R$ 3.221.641,40 (três milhões)") == set()
    assert medicoes("Período: 23/10/2026 a 15/11/2026 no valor de R$ 3.221.641,40; Valor do empenho: R$ 3.221.641,40") == set()


def test_negativo_preco_mensal_fixo_e_empenho_no_tempo_certo():
    meses = {(date(2026, m, 1), date(2026, m, 30), 376254.35) for m in (6, 9)}
    assert casar(meses, [_ne("2026NE08278", date(2026, 6, 1), 376254.35)]) == []                    # serviço de valor fixo
    um = {(date(2026, 7, 1), date(2026, 7, 31), 84171.54)}
    assert casar(um, [_ne("a", date(2026, 6, 28), 84171.54), _ne("b", date(2026, 7, 3), 84171.54)]) == []   # dois empenhos iguais
    abril = {(date(2026, 4, 1), date(2026, 4, 30), 626965.06)}
    assert casar(abril, [_ne("2026NE00480", date(2026, 5, 26), 626965.06)]) == []                   # depois: é do detector vizinho
    assert casar(abril, [_ne("c", date(2026, 1, 5), 626965.06)]) == []                              # planejado muito antes


def test_periodo_ambiguo_e_valor_redondo_ficam_fora():
    assert medicoes("período 01/04/2026 a 30/04/2026 período 01/05/2026 a 31/05/2026 valor total R$ 626.965,06") == set()
    assert medicoes("período 01/04/2026 a 30/04/2026 valor total R$ 200.000,00") == set()


def test_negativo_valor_da_nota_de_empenho_citada():
    """FXS, SEI-070001/000568/2026: «Nota de Empenho nº 2026NE00554, no valor de R$ 1.463.310,48»."""
    t = ("Período: 16/10/2026 a 14/11/2026. A cobertura foi reforçada por meio da Nota de Empenho nº 2026NE00554 (144644142), "
         "no valor de R$ 1.463.310,48, emitida em 21/10/2026")
    assert medicoes(t) == set()


def test_positivo_inea_medicao_no_valor_do_empenho():
    t = "serviços do período 01/12/2026 à 15/12/2026, constantes nas notas fiscais. Valor da fatura: R$ 2.499.320,67 - 59ª Medição"
    r = casar(medicoes(t), [_ne("2026NE02515", date(2026, 12, 9), 2499320.67)])
    assert len(r) == 1 and r[0]["faltavam"] == 6


def test_processo_sem_medicao_no_titulo_tambem_e_lido(monkeypatch):
    """02/01/2027: os processos da Scalle trazem «Planilha Valorada» e «Atestado de Realização de Serviços», sem «medição» em título
    nenhum, e a varredura os pulava (SEI-330003/000737/2026 e 000718/2026)."""
    from compliance_agent.padroes import valor_empenhado_antes_de_medir as V
    textos = {1: SCALLE + " obra de manutenção", 0: "Nota de Empenho 045200 - EMOP 2026NE00162 20/02/26 Credor X Valor 25.186.279,34"}
    docs = [{"i": 0, "titulo": "Nota de Empenho Reforço - NE (128145991)"}, {"i": 1, "titulo": "Atestado de Realização de Serviços 128153009"}]
    monkeypatch.setattr(V.C, "indice", lambda limite=None: {"processos": {"330003_000737_2026": {"fonte": "arquivo", "docs": docs}}})
    monkeypatch.setattr(V.C, "ler", lambda d, teto=None: textos[d["i"]])
    a, = V.varrer()["achados"]
    assert a["grau"] == "forte" and a["empenho"] == "2026NE00162" and a["faltavam_dias"] == 8
