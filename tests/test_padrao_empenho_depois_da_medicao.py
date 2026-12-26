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


def test_rebaixa_o_que_tem_explicacao_conhecida():
    """Lido no acervo: abertura do orçamento, dívida de exercício anterior e empenho do credor em outro processo não são forte."""
    def r(fim, dia):
        return {"fim": fim, "grau": "forte", "empenhos": [{"numero": "2026NE00063", "data": dia, "valor": 10.0}]}
    assert M.graduar(r(date(2026, 1, 26), date(2026, 1, 28)), []) == ("fraco", "abertura do orçamento")
    assert M.graduar(r(date(2025, 9, 16), date(2026, 4, 13)), []) == ("medio", "despesa de exercício anterior")
    outro = {"numero": "2025NE00001", "data": date(2025, 2, 3), "valor": 99.0}
    assert M.graduar(r(date(2025, 3, 13), date(2025, 3, 24)), [outro]) == ("medio", "credor já tinha empenho no exercício (2025NE00001)")
    assert M.graduar(r(date(2025, 12, 21), date(2025, 12, 26)), [{**outro, "data": date(2025, 12, 23)}]) == ("forte", "")


def test_negativo_empenho_anulado_e_refeito_ja_cobria_a_medicao():
    """SEI-330001/001926/2025 (R. Rita): empenho de 11/09, medição até 31/10, saldo anulado em 16/12 e reemitido em 19/12."""
    def n(num, dia, valor, tipo="", orig=""):
        return {"numero": num, "data": dia, "valor": valor, "processo": "330001/001680/2024", "status": "Contabilizado", "tipo": tipo,
                "original": orig, "credor": "50604004000157"}
    linhas = [n("2025NE00681", "11/09/2025", 50000.0), n("2025NE01047", "16/12/2025", 49995.68, "Anulação", "2025NE00681"),
              n("2025NE01083", "17/12/2025", 4.32, "Anulação", "2025NE00681"), n("2025NE01164", "19/12/2025", 49995.68)]
    assert M.casar({(date(2025, 10, 31), 49995.68)}, M.vivos(linhas))             # sozinho, o casamento acusaria
    assert M.saldo_devolvido(linhas, date(2025, 10, 31)) == 50000.0
    assert M.saldo_devolvido(linhas, date(2025, 9, 10)) == 0                      # empenho posterior ao serviço não cobre


def test_nota_de_empenho_ilegivel_nos_autos_impede_o_forte():
    """SEI-020001/000697/2024: cinco notas anteriores não foram lidas; não dá para afirmar que não havia empenho."""
    r = {"fim": date(2024, 10, 7), "grau": "forte", "empenhos": [{"numero": "2024NE01895", "data": date(2024, 11, 7), "valor": 496158.92}]}
    assert M.graduar(r, [], ilegiveis=5) == ("medio", "5 nota(s) de empenho dos autos sem leitura")


def _linha(num, dia, valor, processo="SEI-070020/0002"):
    return {"numero": num, "data": dia, "valor": valor, "processo": processo, "status": "Contabilizado", "tipo": "", "original": "",
            "credor": "33157408000120"}


def test_so_vira_achado_quando_o_siafe_local_cobre_o_empenho():
    """Dos 40 «médios» de 26/12/2026, 30 não estavam na base: não dá para dizer se empenho anterior cobria. Ficam no funil."""
    r = {"fim": date(2025, 3, 11), "grau": "forte", "valor": 220838.69,
         "empenhos": [{"numero": "2025NE00150", "data": date(2025, 4, 1), "valor": 220838.36}]}
    base = [_linha("2025NE00150", "01/04/2025", 220838.36)]
    assert M.provado(r, base) == (True, "")
    # SEI-020001/001292/2025 e SEI-270006/032776/2024: a nota só existe nos autos, a unidade não está na base
    assert M.provado(r, []) == (False, "empenho_fora_da_base")
    # empenho anterior do credor em processo gravado truncado também conta
    assert M.provado(r, base + [_linha("2025NE00020", "10/02/2025", 900000.0)]) == (False, "pode_haver_cobertura")
