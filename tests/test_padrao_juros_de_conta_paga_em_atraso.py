# -*- coding: utf-8 -*-
"""juros_de_conta_paga_em_atraso — Enel (SEI-080004/002028/2026) × aviso de multa futura. Linhas copiadas dos autos."""
from collections import Counter

from compliance_agent.padroes import juros_de_conta_paga_em_atraso as J

ENEL = ("Energia Atv Forn Ponta TUSD 17.598,840 5.351,81 Multa 5.326,64 Correção Monetária 9.386,34 Juros Moratórios 16.645,98 30.064.034/0001-00 "
        "tabela Multa 5.326,64 0,00 0,00 0,00% 0,00 Correção Monetária 9.386,34 0,00 Juros Moratórios 16.645,98 0,00")
LIGHT = ("0,32528 Juros mora 1%am + trib: 44 dia(s) : R$5559,75 84,81 Juros mora 1%am + trib: 74 dia(s) : R$329,96 8,47 "
         "Contrib Ilum Pública Municipal 72,67 Multa 2% + trib conta de 08/2026 : R$ 4.862,94 106,99 TOTAL 167,78")


def _soma(t):
    return round(sum(e["valor"] for e in J.encargos(t)), 2)


def test_positivo_cada_concessionaria_mede_so_o_encargo():
    assert _soma(ENEL) == 31358.96                                  # a tabela repetida não soma de novo
    assert _soma(LIGHT) == 200.27                                   # o 1º valor é a conta atrasada, não a multa
    assert _soma("0003 JUROS DE MORA CONTA 07 4 1,00 6,57 JUROS DE MORA CONTA 07/2026 6,57 0002/16 02/09/2026 MULTA POR ATRASO DE PAGAMENTO CONTA 07/2026 43,86") == 50.43
    assert _soma("COBRANÇA DE JUROS DE FATURA (11/2025) 0,16 MULTA ATRASO PAGAMENTO FATURA (11/2025) 3,27 TOTAL A PAGAR 156,30") == 3.43
    assert _soma("Serviço(s): TZN - ENCARGOS FINANCEIROS-CONTAS EM ATRASO UNV - REDE UNICA_DADOS MPLS Valor (R$) 49,63 2.370,00") == 49.63
    assert _soma("Deduções CORRECAO MONET/MULT/JRS 57,70  APÓS VENCIMENTO, Multa R$ 20,39") == 57.7


def test_negativo_aviso_de_multa_futura_e_coluna_sem_valor():
    for t in ("Mantenha seus pagamentos em dia e evite: Cobrança de multa de 2% + juros de 1% ao mês.", "APÓS VENCIMENTO, Multa R$ 20,39 Total a Pagar: R$ 1.039,79",
              "O pagamento após o vencimento implicará em aplicação de multas e juros que serão cobrados na próxima fatura.", "VALOR AGUA MULTA ATRASO JUROS-ATRASO 0.00 114.01 4.68",
              "", None):
        assert J.encargos(t) == []


def test_segunda_via_e_linha_repetida_contam_uma_vez(monkeypatch, tmp_path):
    textos = {"a": ENEL, "b": ENEL, "c": "Multa 2% + trib conta de 06/2026 : R$ 100,00 2,00 x Multa 2% + trib conta de 06/2026 : R$ 100,00 2,00", "d": ENEL}
    monkeypatch.setattr(J.C, "ler", lambda pasta, man, d, teto=None: textos[d["k"]])
    monkeypatch.setattr(J.C, "numero_doc", lambda d: "doc " + d["k"])
    docs = [{"k": "a", "titulo": "Fatura Ampla"}, {"k": "b", "titulo": "Fatura Ampla 2ª via"}, {"k": "c", "titulo": "Fatura Light"}, {"k": "d", "titulo": "Despacho sobre a fatura"}]
    (tmp_path / "080004_002028_2026").mkdir()
    (a,), cob = J._do_processo(tmp_path / "080004_002028_2026", {}, docs)
    assert a["valor_encargo"] == 31360.96 and a["grau"] == "forte" and a["linhas"] == 2 and cob == Counter(contas_lidas=3, conta_fala_em_atraso_sem_valor_legivel=0)
    assert "doc a" in a["prova"] and "Inocentes não excluídas" in a["porque"]


def test_light_sobre_e_planilha_da_seeduc_nao_somam_em_dobro(monkeypatch, tmp_path):
    """1º/01/2027, SEI-030001/004950/2026: R$ 154.817,45 em planilha e a fatura no outro formato da Light não acendiam nada."""
    fatura = "Multa 2% conta de 02/2026 sobre R$ 1.100,53 22,01 TOTAL 55,58"
    plan = ("Consumo - MAR IR - MAR Juros e Multa - MAR Total Conta sem IR - MAR Total Conta com IR - MAR Subtotais: 2.271.182 34.918,54 "
            "R$ 25.850,19 R$ 2.020.256,00 R$ 2.055.174,54 R$")
    assert [e["valor"] for e in J.encargos(fatura)] == [22.01]
    assert [e["valor"] for e in J.encargos(plan)] == [25850.19]
    assert J.encargos(plan.replace("R$ 25.850,19 R$", "R$ - R$")) == []                 # mês sem encargo
    textos = {"1": fatura, "2": plan, "3": plan}
    monkeypatch.setattr(J.C, "ler", lambda pasta, man, d: textos[d["n"]])
    monkeypatch.setattr(J.C, "numero_doc", lambda d: "doc " + d["n"])
    a, _ = J._do_processo(tmp_path / "030001_004950_2026", {}, [{"n": n, "titulo": "Planilha"} for n in "123"])
    assert a[0]["valor_encargo"] == 25850.19 and a[0]["grau"] == "forte"
