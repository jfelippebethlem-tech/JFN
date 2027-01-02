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


def _peca(titulo, texto):
    return {"peca": {"titulo": titulo}, "texto": texto}


def test_tabela_oficial_lote_e_a_mesma_empresa_nao_contam():
    """1º/01/2027: 27 dos 50 primeiros achados eram dois laboratórios com o preço da tabela SUS."""
    assert PA.tabela_oficial("exames conforme Tabela SUS") and PA.tabela_oficial(" ".join(f"02.02.01.0{n}-3" for n in range(10, 16)))
    assert PA.tabela_oficial("TOTAL R$ 6.902.193,12 PORCENTAGEM DO DESCONTO: 1%")
    assert PA.tabela_oficial(" ".join(f"12.003.008{n}-A" for n in range(6))) and not PA.tabela_oficial("CNPJ 32.907.831/0001-38 R$ 10,00")
    assert PA.nao_disputam(_peca("Proposta X - LOTE 2", ""), _peca("Proposta Y - LOTE 7", "")) == "lotes diferentes"
    u = "URBANACON CONSTRUÇÕES LTDA"
    assert PA.nao_disputam(_peca("PROPOSTA - URBANACON", u), _peca("Planilha URBANACON", u)) == "a mesma empresa"
    assert PA.nao_disputam(_peca("PROPOSTA EQUIP MATERNIDADE", "maternidade"), _peca("Orçamento maternidade MLK", "MLK LTDA")) == ""
    assert PA.nao_disputam(_peca("Anexo PROPOSTA - URBANACON - PARTE 1/2 (117400362)", ""), _peca("Anexo PROPOSTA - URBANACON - PARTE 2/2 (117399967)", ""))
    assert PA.nao_disputam(_peca("Proposta de Fornecedor - New Life (68693000)", ""), _peca("Proposta de Fornecedor - New Life Ret (69712558)", ""))
    assert PA.nao_disputam(_peca("Proposta (108728316)", ""), _peca("Proposta (108744857)", "")) == ""
    junto = {**_peca("Anexo cotações recebidas de fornecedor (53388215)", "CNPJ 46.841.451/0001-52")}
    assert PA.nao_disputam(junto, {"peca": {"titulo": "Proposta COMERCIAL BRUTAL BITE", "cnpj": "46841451000152"}, "texto": ""}) == "a compilação contém a outra"


TR = ("Termo de Referência. O capacete será usado em resgate em altura e resgate terrestre. A luva terá punho na cor laranja. A faixa refletiva terá tipo colmeia. "
      "O fornecedor indicará a garantia do produto.")
COPIA = "Capacete para resgate veicular, regate em altura e resgate terrestre. Luva com punho na cor lranja, reforço externo. Faixa reletiva terá tipo colmeia."


def test_mesmos_erros_que_o_orgao_nao_escreveu():
    """Erro de digitação igual nas duas, na frase que o órgão escreveu certo."""
    r = PA.mesmos_erros(COPIA, COPIA + " Entrega em 10 dias.", TR, [])
    assert [(e["errado"], e["certo"]) for e in r["erros"]] == [("LRANJA", "LARANJA"), ("REGATE", "RESGATE"), ("RELETIVA", "REFLETIVA")] and r["de"] == 3
    assert PA.mesmos_erros(COPIA, TR, TR, []) is None
    assert PA._uma_letra("PROFISISONAL", "PROFISSIONAL") and not PA._uma_letra("PRODUTOS", "PRODUTO") and not PA._uma_letra("COLETIVA", "REFLETIVA")


def test_mesmos_erros_inocentes():
    assert PA.mesmos_erros(COPIA, COPIA, TR + COPIA, []) is None                       # o erro já estava no papel do órgão
    assert PA.mesmos_erros(COPIA, COPIA, TR, [COPIA]) is None                          # três empresas: veio de fora
    assert PA.mesmos_erros(COPIA, COPIA, "objeto diverso", []) is None                 # termo de referência cortado antes do item: 270006/001060/2024
    frases = [f"item {a}{b} bomba hidraulica modelo {b}{a}" for a in "abcd" for b in "efgh"]
    orgao = TR + " ".join(frases)                                                      # leitura ruim da imagem: muitos erros, poucos em comum
    x, y = (COPIA + " " + " ".join(f.replace("hidraulica", p + chr(98 + n) + q) for n, f in enumerate(frases)) for p, q in (("hidr", "ulica"), ("hidra", "lica")))
    assert len(PA.erros_sobre_o_orgao(x, PA._palavras(orgao))) >= 15
    assert PA.mesmos_erros(x, x, orgao, []) and PA.mesmos_erros(x, y, orgao, []) is None


def test_mesmos_erros_entram_na_comparacao_das_propostas():
    a = ("201", "Cotação Alfa (201)", "60.417.378/0001-17 ALFA SOLUÇÕES LTDA " + COPIA)
    b = ("202", "Cotação Beta (202)", "23.211.605/0001-27 BETA COMERCIO LTDA " + COPIA)
    tr = ("100", "Termo de Referência (100)", TR)
    (i,) = [i for i in PA.do_processo([a, b, tr])["indicios"] if i["tipo"] == "mesmos_erros"]
    assert len(i["erros"]) == 3
    prova = G.montar({"processo": "SEI-1", "indicios": [i]})
    assert prova["grau"] == "medio" and "«REGATE» por RESGATE" in prova["prova"] and "que o órgão escreveu certo" in prova["prova"]
    emop = " ".join(f"12.003.008{n}-A" for n in range(6))                       # catálogo oficial com erro próprio: 350006/010440/2024
    assert PA.do_processo([a, (b[0], b[1], b[2] + emop), tr])["indicios"] == []


_TR_BLISTER = ("TERMO DE REFERÊNCIA: estrutura completa com coberturas; controlada por um segundo PC B&R; relatórios de teste de hardware; backup completo do sistema; "
               "blísteres com mais de 100 mm; pinça de indexação; trilho sob os bolsos")
_COLADA = ("estrutura completacom coberturas; controlada por um segundopc B&R; relatórios deteste de hardware; backupcompleto do sistema; blísteres commais de 100 mm; pinça deindexação; trilho sob osbolsos")


def test_mesmas_palavras_coladas_080005_000631_2022():
    r = PA.mesmas_coladas(_COLADA, _COLADA + " Entrega em 180 dias", _TR_BLISTER)
    assert r["de"] == 7 and "COMPLETACOM" in r["coladas"] and "SEGUNDOPC" in r["coladas"]


def test_palavras_coladas_inocentes():
    assert PA.mesmas_coladas(_COLADA, _COLADA, _TR_BLISTER + _COLADA) is None                       # o arquivo do órgão já vinha colado
    assert PA.mesmas_coladas(_COLADA, _TR_BLISTER, _TR_BLISTER) is None
    assert PA.mesmas_coladas("completacom segundopc", "completacom segundopc", _TR_BLISTER) is None  # duas só: acaso
    outra = "estrutura completacom coberturas; controlada porum segundo PC; relatórios dehardware; completodo sistema; maisde 100 mm; deteste"
    assert PA.mesmas_coladas(_COLADA, outra, _TR_BLISTER) is None                                    # cada leitura cola palavras diferentes
