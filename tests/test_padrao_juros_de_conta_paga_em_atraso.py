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


def test_enel_que_so_traz_a_multa_e_a_conta_agrupada():
    """01/01/2027, achados da perícia que a regra calava: SEI-080004/002026/2026 (141052571) e SEI-310002/001048/2026 (139731019, duas contas no mesmo boleto)."""
    so_multa = ("Energia Atv Forn Ponta TUSD 18.020,100 5.667,42 Multa 6.005,25 30.064.034/0001-00 Ampla Energia e Serviços S.A. 24,00% 1.360,18 0,22356 "
                "Multa 6.005,25 0,00 0,00 0,00% 0,00 Subtotal Faturamento 293.210,08")
    assert [e["valor"] for e in J.encargos(so_multa)] == [6005.25]
    agrupada = ("03/08/2026 Multa 219,03 Retenção De Tributos Federais 65,31- Ampla Energia Itens de Fatura Multa 204,71 0,00 0,00 0,00% 0,00 Retenção 61,27- "
                "TOTAL 5.044,23 Itens de Fatura Multa 14,32 0,00 0,00 0,00% 0,00 TOTAL 332,93")
    assert _soma(agrupada) == 219.03                                # o resumo soma as contas: nunca os dois
    resumo = "Ampla Energia Adicional Band. Amarela 11,350 102,60 Multa 280,05 Energia Ativa Fornecida TUSD 11,350 11.025,74"
    assert _soma(resumo) == 280.05                                  # só a folha de resumo nos autos
    assert _soma("Ampla Energia Juros Moratórios 160,36 Correção Monetária 49,47 Retenção De Tributos Federais 0,68") == 209.83
    assert J.encargos("Ampla Energia Contas pagas após o vencimento terão multa de 2%, juros de mora de 0,033% ao dia") == []
    assert J.encargos("Multa 280,05 Desconto 10,00") == []          # fora da conta da Enel, «Multa 280,05» pode ser qualquer coisa


def test_aguas_do_rio_light_por_dias_e_planilha_sem_subtotais():
    """SEI-310002/000350/2026 (135875606); SEI-020001/000892/2026 (136434985); SEI-030001/005329/2026 (132970426)."""
    agua = "Especificação dos Extras: MULTA ATRASO 04/2026 63,58 R$ + R$ 0.0 JUROS-ATRASO 04/2026 11,66 R$ + R$ 0.0 IR ESTADUAL 01/01 16,81 R$ -"
    assert _soma(agua) == 75.24
    assert _soma("kWh 175 1.03843 181,72 Juros mora 1%am: 18 dia(s) sobre R$330,88 1,99 DÉBITO VAR IPCA 1,63") == 1.99
    plan = ("Consumo - MAI IR - MAI Juros e Multa - MAI Total Conta sem IR - MAI Total Conta com IR - MAI 2.921 6.392,01 R$ 8.717,35 R$ 126.784,75 R$ "
            "133.176,76 R$ Código Cliente Unidade Unidade Escolar Consumo - MAI IR - MAI Juros e Multa - MAI Total Conta sem IR - MAI Total Conta com IR - MAI "
            "817459575 UE CE SÉRVULO MELO 117 239,52 R$ 288,17 R$ 4.751,40 R$ 4.990,92 R$")
    assert [e["valor"] for e in J.encargos(plan)] == [8717.35]


def test_fatura_agrupada_da_enel_nao_soma_a_capa_com_as_unidades():
    """SEI-270042/001055/2022 (33931147): a capa diz 656,81 e as três unidades dizem 207,09, 268,05 e 181,67, que é o mesmo dinheiro."""
    capa = "AMPLA ENERGIA Multa 656,81 Demanda Ativa 205,000 Multa 207,09 COFINS 11.580,70 Multa 268,05 COFINS 13.821,45 "
    assert _soma(capa + "Multa 181,67 COFINS 6.912,25") == 656.81
    assert _soma(capa) == 656.81, "uma unidade sem texto: a capa continua sendo o total"
    junto = "Multa 23.401,67 Juros Moratórios 84.671,99 Multa 5.463,07 Juros Moratórios 15.396,82 Multa 4.485,66 Juros Moratórios 16.159,62"
    assert _soma(junto) == 108073.66                                      # 030001/008722/2024, 80313669


def test_itens_da_tabela_de_meses_diferentes_somam():
    """SEI-020004/000084/2024 (83112347): 6.310,95, 1.941,51 e 68,09 são três linhas da mesma tabela, e o resumo dá 8.320,55."""
    t = "ENEL DISTRIBUIÇÃO Multa 6.310,95 0,00 Multa 1.941,51 0,00 Multa 68,09 0,00"
    assert _soma(t) == 8320.55
    assert _soma(t + " Multa 8.320,55 TOTAL") == 8320.55
