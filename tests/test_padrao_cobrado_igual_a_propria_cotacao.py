# -*- coding: utf-8 -*-
"""cobrado_igual_a_propria_cotacao — Mais Clean × FSERJ (SEI-080002/021371/2026) e Eco Rio no HEC (SEI-080002/028181/2026)."""
import json

from compliance_agent.padroes import cobrado_igual_a_propria_cotacao as P

REF = ("PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/028066/2025 - IDESI - INSTITUTO DE DESENVOLVIMENTO CNPJ: 28.470.707/0001-80 "
       "PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/028066/2025 - MAIS CLEAN AMBIENTAL E CONSULTORIA LTDA CNPJ: 07.726.017/0001-70 "
       "PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/028066/2025 - ECO RIO COMÉRCIO E SERVIÇOS LTDA CNPJ: 14.625.837/0001-30")
# planilha 140826708, três primeiras linhas (cobrado = 3ª cotação)
JULHO = ("COEFICIENTE DE VARIAÇÃO APOIO ADM NÍVEL ELEMENTAR II PL SD 12X36H 8 5.716,56 R$ 45.732,48 R$ 6.070,52 R$ 48.564,16 R$ 5.490,54 R$ "
         "43.924,32 R$ 5.716,56 R$ 45.732,48 R$ MAQUEIRO PL SD 12X36H 4 5.687,36 R$ 22.749,44 R$ 6.035,75 R$ 24.143,00 R$ 5.129,76 R$ "
         "20.519,04 R$ 5.687,36 R$ 22.749,44 R$ PORTEIRO / CONTROLADOR DE ACESSO PL SN 12X36H 5 6.371,98 R$ 31.859,90 R$ 6.658,76 R$ "
         "33.293,80 R$ 5.405,43 R$ 27.027,15 R$ 6.371,98 R$ 31.859,90 R$ TOTAL ") + REF
# planilha 135109591, a mesma UPA em maio (cobrado menor que as três)
MAIO = ("COEFICIENTE DE VARIAÇÃO APOIO ADM NÍVEL ELEMENTAR II PL SD 12X36H 8 4.368,76 R$ 34.950,08 R$ 6.070,52 R$ 42.493,64 R$ 5.490,54 R$ "
        "38.433,78 R$ 5.716,56 R$ 40.015,92 R$ MAQUEIRO PL SD 12X36H 4 4.393,49 R$ 17.573,96 R$ 6.035,75 R$ 12.071,50 R$ 5.129,76 R$ "
        "10.259,52 R$ 5.687,36 R$ 11.374,72 R$ PORTEIRO / CONTROLADOR DE ACESSO PL SN 12X36H 4 4.574,60 R$ 18.298,40 R$ 6.658,76 R$ "
        "26.635,04 R$ 5.405,43 R$ 21.621,72 R$ 6.371,98 R$ 25.487,92 R$ TOTAL ") + REF
# planilha 144399376 (HEC), números no formato americano
HEC = ("AUXILIAR DE SERVIÇOS GERAIS 12X36 SD 24 R$ 7,392.60 R$ 177,422.40 R$ 7,776.89 R$ 186,645.36 R$ 7,392.60 R$ 177,422.40 R$ 8,113.47 "
       "R$ 194,723.28 5% R$ 7,760.99 R$ 186,263.68 AUXILIAR DE SERVIÇOS GERAIS 12X36 SN 9 R$ 8,246.47 R$ 74,218.23 R$ 8,491.89 R$ 76,427.01 "
       "R$ 8,246.47 R$ 74,218.23 R$ 9,398.03 R$ 84,582.27 7% R$ 8,712.13 R$ 78,409.17 ENCARREGADO 12X36H SD 2 R$ 9,634.00 R$ 19,268.00 "
       "R$ 9,796.89 R$ 19,593.78 R$ 8,490.41 R$ 16,980.82 R$ 9,446.52 R$ 18,893.04 7% R$ 9,244.61 R$ 18,489.21 ")
# planilha 147846650 (HEAT), exportada com «|» e ponto decimal
HEAT = ("ASSISTENTE SOCIAL | PL 24x120 | 15 | 7543.72 | 113155.8 | 12589.06 | 188835.9 | 10624.55 | 159368.25 | 13586.37 | 203795.55 | 0.12 | "
        "12266.66 | 183999.9 2 | ASSISTENTE SOCIAL | DIARISTA 5X2 | 3 | 6331.78 | 18995.34 | 19723.37 | 59170.11 | 16880.44 | 50641.31 | "
        "21201.84 | 63605.52 | 0.11 | 19268.55 | 57805.65 4 | AUXILIAR DE FARMACIA | PL 24x120 | 75 | 4301.72 | 322629 | 5675.03 | 425627.25 | "
        "4764.36 | 357327 | 6096.52 | 457239.0 | 0.12 | 5511.97 | 413397.75 ")
DISTINTOS = ("Assim, embora conste a mesma empresa como parâmetro, trata-se de valores distintos, extraídos de procedimento diferente, "
             "o que se coaduna com o disposto no art. 30")


def test_positivo_cobrado_e_a_propria_cotacao():
    assert P.linhas(JULHO) == (3, 3)
    assert P.referencias(JULHO) == {"28470707", "07726017", "14625837"}
    assert P.graduar(3, 3, True) == "forte" and P.graduar(3, 3, False) == "medio"


def test_positivo_numero_no_formato_americano():
    assert P.linhas(HEC) == (3, 2)


def test_negativo_cobrado_menor_que_as_cotacoes():
    assert P.linhas(MAIO) == (3, 0) and P.linhas(HEAT) == (3, 0)
    assert P.graduar(3, 0, True) == "fraco"


def test_poucas_linhas_nao_sustentam():
    assert P.graduar(2, 2, True) == "fraco"


def test_declaracao_do_setor_e_lida_so_quando_afirma():
    assert P.declara_distintos(DISTINTOS)
    assert not P.declara_distintos("Cargos distintos foram agrupados; os valores constam da planilha.")


def _acervo(tmp_path, monkeypatch, planilha, credor):
    pasta = tmp_path / "080002_021371_2026"
    (pasta / "texto").mkdir(parents=True)
    docs = [("Planilha de Custos (140826708)", planilha), ("Despacho de Encaminhamento de Processo (141552265)", DISTINTOS)]
    man = []
    for i, (tit, txt) in enumerate(docs):
        (pasta / "texto" / f"{i:03d}_x.txt").write_text(txt, encoding="utf-8")
        man.append({"i": i, "titulo": tit, "texto": f"texto/{i:03d}_x.txt"})
    (pasta / "manifest.json").write_text(json.dumps({"processo": "x", "docs": man}), encoding="utf-8")
    monkeypatch.setattr(P.C, "ACERVO", tmp_path)
    monkeypatch.setattr(P.C, "con_ro", lambda: type("X", (), {"close": lambda s: None})())
    ob = [{"numero_ob": "2026OB35309", "credor": credor, "nome_credor": "MAIS CLEAN", "valor": 217768.47}]
    monkeypatch.setattr(P.C, "obs_pagas", lambda con, ps: {p: ob for p in ps})
    return P.varrer()


def test_varrer_liga_planilha_despacho_e_ob(tmp_path, monkeypatch):
    r = _acervo(tmp_path, monkeypatch, JULHO, "07726017000170")
    a, = r["achados"]
    assert (a["processo"], a["grau"], a["valor_pago_ob"]) == ("SEI-080002/021371/2026", "forte", 217768.47)
    assert "140826708" in a["prova"] and "141552265" in a["prova"] and "3 de 3" in a["prova"]


def test_varrer_ignora_quando_a_paga_nao_e_referencia(tmp_path, monkeypatch):
    r = _acervo(tmp_path, monkeypatch, JULHO, "11111111000191")
    assert r["achados"] == [] and r["universo"] == 1
