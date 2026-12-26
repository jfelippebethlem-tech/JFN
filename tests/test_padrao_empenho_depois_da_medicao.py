# -*- coding: utf-8 -*-
"""empenho_depois_da_medicao — Quitandinha (SEI-330001/002080/2025) e LLX (SEI-330003/003231/2025)."""
from datetime import date

from compliance_agent.padroes import empenho_depois_da_medicao as M
from compliance_agent.padroes.empenho_depois_da_medicao import casar, ler_ne, pares_periodo_valor, vivos


def _ne(num, data, valor, tipo="", original="", status="Contabilizado"):
    return {"numero": num, "data": data, "valor": valor, "tipo": tipo, "original": original, "status": status,
            "processo": "330001/001337/2025", "credor": "64002921000176"}


QUITANDINHA = [_ne("2025NE00998", "11/12/2025", 100000.0), _ne("2025NE01020", "16/12/2025", 100000.0, "Anulação", "2025NE00998"),
               _ne("2025NE01041", "17/12/2025", 100000.0), _ne("2025NE01149", "18/12/2025", 100000.0, "Anulação", "2025NE01041"),
               _ne("2025NE01156", "18/12/2025", 100000.0), _ne("2025NE01347", "26/12/2025", 13163289.92, "Reforço", "2025NE01156"),
               _ne("2025NE01350", "26/12/2025", 528162.94)]


def test_positivo_quitandinha_soma_de_empenhos_igual_a_medicao():
    p = pares_periodo_valor("1ª MEDIÇÃO Período: 15/12/2025 a 21/12/2025 valor de R$ 13.791.452,86")
    r = casar(p, vivos(QUITANDINHA))
    assert r["grau"] == "forte" and r["soma"] == 13791452.86
    assert {e["numero"] for e in r["empenhos"]} == {"2025NE01156", "2025NE01347", "2025NE01350"}


def test_positivo_llx_diferenca_de_centavos():
    p = pares_periodo_valor("NF 087 medição no período de 08/10/2025 a 30/10/2025 valor da nota R$ 969.999,97")
    r = casar(p, vivos([_ne("2025NE01178", "01/12/2025", 970000.0), _ne("2025NE01474", "31/12/2025", 0.03, "Anulação", "2025NE01178")]))
    assert r["grau"] == "forte" and r["fim"] == date(2025, 10, 30)


def test_negativo_empenho_anterior_ao_periodo():
    """FB Chaves (SEI-330003/002184/2025): empenho de 04/08, medição de 07 a 31/08."""
    p = pares_periodo_valor("período de 07/08/2025 a 31/08/2025 VALOR R$ 2.082.981,46")
    assert p and casar(p, vivos([_ne("2025NE00733", "04/08/2025", 2333981.66)])) is None
    assert casar(p, vivos([_ne("2025NE00733", "04/08/2025", 2082981.46)])) is None


def test_outro_empenho_anterior_rebaixa_para_medio():
    p = {(date(2025, 10, 30), 969999.97)}
    r = casar(p, vivos([_ne("2025NE00001", "02/01/2025", 5000000.0), _ne("2025NE01178", "01/12/2025", 970000.0)]))
    assert r["grau"] == "medio" and r["anteriores_fora"] == ["2025NE00001"]


def test_vigencia_e_periodo_ambiguo_ficam_fora():
    assert pares_periodo_valor("período contratual 01/01/2025 a 31/03/2025 R$ 50.000,00") == set()
    assert pares_periodo_valor("período 01/10/2025 a 31/10/2025 R$ 50.000,00 período 01/11/2025 a 30/11/2025 R$ 70.000,00") == set()


def test_nota_de_empenho_dos_autos():
    """Fab Mix, SEI-490001/001361/2025, doc SEI 115210318 (a SEHIS não está em `ne_siafe`)."""
    r = ler_ne("Nota de Empenho 650100 - Secretaria (CNPJ: 49.479.435/0001-50) 2025NE00663 30/09/25 Credor 22888990000189 - FAB MIX "
               "Valor 2.000.000,00 (Dois milhões de reais)")
    assert (r["numero"], r["data"], r["valor"], r["tipo"]) == ("2025NE00663", "30/09/2025", 2000000.0, "")
    assert ler_ne("2025NE01178 Os12/25 Credor 38176747000178 Valor 970.000,00") is None


def test_nota_dos_autos_com_mais_de_um_credor_no_processo():
    """Processo com dois CNPJs derrubava a varredura inteira (KeyError ao procurar o segundo)."""
    nota = {"numero": "2025NE00001", "texto": "Credor 22222222000122 - EMPRESA B Valor 10,00"}
    assert M.credor_da_nota(nota, {"11111111000111", "22222222000122", "33333333000133"}) == "22222222000122"
    assert M.credor_da_nota(nota, {"11111111000111", "33333333000133"}) is None
