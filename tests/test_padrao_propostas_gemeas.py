# -*- coding: utf-8 -*-
"""propostas_gemeas — SEI-150011/000087/2026: o mesmo «ORÇAMENTO Nº 01 -19 – FEVREIRO 2026» em duas empresas."""
from compliance_agent.padroes import propostas_gemeas as G
from compliance_agent.sei import propostas_autos as PA

VIX = ("ORÇAMENTO Nº 01 -19 – FEVREIRO 2026 Razão social: CEPERJ PRODUTOS ADESIVO R$ 8.600,00 ORÇAMENTO DE 19/02/2026 VALIDADE: 60 DIAS "
       "60.417.378/0001-17 VIX SOLUÇÕES E SERVIÇOS LTDA")
RJ = ("Razão social: CEPERJ PRODUTOS ADESIVO R$ 3.600,00 ORÇAMENTO DE 19/02/2026 23.211.605/0001-27 RJMULTISERV COMÉRCIO E SERVIÇOS LTDA "
      "ORÇAMENTO Nº 01 19 – FEVREIRO 2026 SERVIÇOS: 1")
A, B = ("129100968", "Proposta Comercial (129100968)", VIX), ("129101650", "Proposta Comercial RJ (129101650)", RJ)


def test_positivo_mesmo_numero_e_data_em_duas_empresas(monkeypatch, tmp_path):
    (i,) = PA.do_processo([A, B])["indicios"]
    assert i["tipo"] == "mesmo_numero" and i["data"] == "19/02/2026"
    man = [{"i": n, "titulo": x[1], "t": x[2]} for n, x in enumerate((A, B))]
    monkeypatch.setattr(G.C, "ler", lambda p, m, d, teto=None: d["t"])
    (b,), cob = G._do_processo(tmp_path / "150011_000087_2026", {}, man)
    a = G.montar(b)
    assert a["grau"] == "medio" and a["docs"] == ["129100968", "129101650"] and "FEVREIRO" in a["prova"] and cob["processos_com_2_propostas"] == 1
    b["indicios"].append({**b["indicios"][0], "tipo": "markup_uniforme", "n_itens": 6, "pct": 5.0})
    assert G.montar(b)["grau"] == "forte"


def test_negativo_numero_do_orgao_numero_curto_e_tres_empresas():
    pedido = ("129000000", "E-mail pedido de orçamento (129000000)", "Favor orçar conforme Orçamento nº 01 19 FEVREIRO 2026")
    assert PA.do_processo([A, B, pedido])["indicios"] == []                          # o número é do órgão
    assert PA.numeros("Proposta nº 01/2026") == {}                                     # qualquer empresa tem
    outra = ("129102000", "Proposta C (129102000)", RJ.replace("23.211.605/0001-27 RJMULTISERV", "37.532.648/0001-19 RCOM"))
    assert PA.do_processo([A, B, outra])["indicios"] == []                           # três com o mesmo número: veio de fora
    assert PA.mesmo_numero(VIX, RJ.replace("19/02/2026", "20/03/2026")) is None        # data diferente
