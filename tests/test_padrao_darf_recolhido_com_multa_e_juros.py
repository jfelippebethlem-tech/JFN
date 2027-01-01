# -*- coding: utf-8 -*-
"""darf_recolhido_com_multa_e_juros — SEI-510001/000074/2026 (INSS vencido) e SEI-080002/023620/2025 (multa da DCTF)."""
from compliance_agent.padroes import darf_recolhido_com_multa_e_juros as D

VENCIDA = ("Documento de Arrecadação de Receitas Federais 52.399.071/0001-02 SECRETARIA DE ESTADO DAS CIDADES Número do Documento 07.01.26274.5021272-0 "
           "Valor Total do Documento 3.920,78 1138 CONTR PREVIDENCIÁRIA EMPREGADOR/EMPRESA 3.655,06 229,17 36,55 3.920,78 01 CP PATRONAL PA 08/2026 "
           "Vencimento 18/09/2026 Totais 3.655,06 36,55 229,17 3.920,78 SENDA")
EM_DIA = ("Documento de Arrecadação de Receitas Federais 52.399.071/0001-02 SECRETARIA Número do Documento 07.01.26148.9875482-0 "
          "1138 CONTR 227.196,77 227.196,77 PA 05/2026 Vencimento 19/06/2026 Totais 227.196,77 227.196,77 SENDA")
DCTF = ("Data de Vencimento 10.834.118/0001-79 FUNDACAO SAUDE 27/02/2026 07032603349580312 CNPJ Comprovante de Arrecadação 1345 MULTA ATRASO ENTREGA DCTF "
        "- 31.548,60 - 31.548,60 0458 TJLP MULTAS - PARCELAMENTO - - 1.397,60 1.397,60 Totais 678.036,64 167.155,91 196.915,55 1.042.108,10 Comprovante")
NAT = {"52.399.071/0001-02": ("SECRETARIA DE ESTADO DAS CIDADES", "1023"), "27.763.754/0001-50": ("ASSOCIACAO", "3999")}


def test_positivo_guia_vencida_e_comprovante_com_multa_da_dctf(monkeypatch, tmp_path):
    g = D.guia(VENCIDA)
    assert (g["encargo"], g["principal"], g["vencimento"], g["numero"]) == (265.72, 3655.06, "18/09/2026", "07012627450212720")
    d = D.guia(DCTF)
    assert d["encargo"] == 364071.46 and d["multa_declaracao"] == 31548.60 and d["comprovado"] and d["parcelamento"]      # a da DCTF já está no total
    avulsa = D.guia("Documento de Arrecadação de Receitas Federais 52.399.071/0001-02 1345 MULTA ATRASO ENTREGA DCTF 500,00 500,00 01 X Totais 500,00 500,00")
    assert avulsa["encargo"] == 500.0                                                                                # aqui ela é o principal
    textos = {"1": VENCIDA, "2": VENCIDA.replace("Documento de Arrecadação", "Comprovante de Arrecadação", 1), "3": EM_DIA}
    monkeypatch.setattr(D.C, "ler", lambda p, m, d, teto=None: textos[d["n"]])
    monkeypatch.setattr(D.C, "numero_doc", lambda d: "doc " + d["n"])
    b, cob = D._do_processo(tmp_path / "510001_000074_2026", {}, [{"n": n} for n in "123"])
    (a,) = D.montar(b, NAT, set(), cob)
    assert a["valor_encargo"] == a["comprovado"] == 265.72 and a["guias"] == 1 and a["grau"] == "fraco"                  # guia e comprovante: uma vez


def test_guia_reemitida_e_a_mesma_divida_e_divida_ativa_nao_e_forte(monkeypatch, tmp_path):
    base = ("Documento de Arrecadação de Receitas Federais 33.540.014/0001-57 UERJ Número do Documento {n} Vencimento 20/04/2026 Totais 463.151,19 {j} 92.630,23 {t}")
    a, b = base.format(n="07.16.26222.4049094-0", j="20.424,96", t="576.206,38"), base.format(n="07.16.26265.6018046-5", j="25.473,31", t="581.254,73")
    textos = {"1": a, "2": b}
    monkeypatch.setattr(D.C, "ler", lambda p, m, d, teto=None: textos[d["n"]])
    monkeypatch.setattr(D.C, "numero_doc", lambda d: "doc " + d["n"])
    (r,), _ = D._do_processo(tmp_path / "260006_012021_2026", {}, [{"n": "1"}, {"n": "2"}])
    assert [g["encargo"] for g in r["guias"]] == [118103.54] and D.grau(r["guias"]) == "forte"
    assert D.grau([D.guia(b + " PGFN-SISPAR 4156 DIV.ATIVA-CONTR. EMPREGADOR")]) == "medio"


def test_negativo_guia_em_dia_de_empresa_e_ja_medida_pela_irma():
    assert D.guia(EM_DIA)["encargo"] == 0
    assert D.guia(VENCIDA.replace("Totais 3.655,06 36,55", "Totais 3.655,06 99,99"))["encargo"] == 0                      # soma não fecha
    assert D.guia("Nota fiscal 52.399.071/0001-02 Totais 1,00 2,00 3,00") is None
    emp = {**D.guia(VENCIDA), "cnpj": "27.763.754/0001-50", "doc": "doc 1"}
    cob = {}
    assert D.montar([{"processo": "SEI-1", "guias": [emp]}], NAT, set(), cob) == [] and cob["guia_de_empresa_ou_de_outro_ente"] == 1
    org = {**D.guia(VENCIDA), "doc": "doc 1"}
    assert D.montar([{"processo": "SEI-1", "guias": [org]}], NAT, {"SEI-1"}, cob) == [] and cob["ja_medido_pela_irma"] == 1


def test_guia_so_da_multa_por_declaracao_em_atraso():
    """Modelo SENDA 5.1: «5440 Multa por Atraso na Entrega (Maed) da DCTFWeb 483,22 483,22» — a guia inteira é multa."""
    g = D.guia("Documento de Arrecadação de Receitas Federais 33.540.014/0001-57 UERJ Número do Documento 07.16.24051.6602086-6 "
               "5440 Multa por Atraso na Entrega (Maed) da DCTFWeb 483,22 483,22 01 MAED Totais 483,22 483,22")
    assert g["encargo"] == g["multa_declaracao"] == 483.22 and g["fecha"]
