# -*- coding: utf-8 -*-
"""aditivo_grande_no_primeiro_ano — acréscimo de 20% ou mais do contrato assinado nos primeiros doze meses."""
from datetime import date

from compliance_agent.padroes import aditivo_grande_no_primeiro_ano as P

TERMO = ("1º TERMO ADITIVO AO CONTRATO SECID Nº 036/2025. CLÁUSULA PRIMEIRA: o presente termo tem por objeto o acréscimo de itens, perfazendo o valor de R$ 35.599.432,94 "
         "(trinta e cinco milhões), equivalente a 47,554 % do valor inicial atualizado do Contrato.\n"
         "Documento assinado eletronicamente por FULANO, Secretário, em 20/12/2025, às 10:00")


def _d(pct, data, doc=1):
    return {"pct": pct, "data": data, "doc": doc, "trecho": "acréscimo de serviços", "titulo": "Termo Aditivo"}


def test_le_a_data_do_contrato_pelo_numero():
    t = "CONTRATO INEA Nº 04/2024\nobras\nRio de Janeiro, 19 de fevereiro de 2024.\nextrato do contrato 9/2023 DATA DA ASSINATURA: 01/01/2020"
    assert P.assinatura_do_contrato([("Consulta ao Contrato 04/2024", "sem data"), ("Contrato 04/2024 - INEA (1)", t)], "4/2024") == (date(2024, 2, 19), "Contrato 04/2024 - INEA (1)")
    assert P.assinatura_do_contrato([("Contrato 04/2024", t)], "5/2024") is None


def test_le_a_data_no_bloco_de_assinatura_e_no_proprio_termo():
    t = "CONTRATO Nº 188/2024\nDocumento assinado eletronicamente por BELTRANO, Diretor, em 22/05/2024, às 11:00\nDocumento assinado eletronicamente por SICRANO, em 24/05/2024"
    assert P.assinatura_do_contrato([("Contrato 188/2024", t)], "188/2024")[0] == date(2024, 5, 22)
    t = "Primeiro Termo Aditivo ao Contrato nº 18/2024-INEA, assinado em 05/07/2024, que entre si celebram"
    assert P.assinatura_do_contrato([("Termo Aditivo 1", t)], "18/2024")[0] == date(2024, 7, 5)


def test_a_assinatura_do_contrato_vale_mais_que_a_portaria_e_que_outro_extrato_na_mesma_pagina():
    portaria = "PORTARIA que designa a comissão do CONTRATO Nº 08/2025\nDocumento assinado eletronicamente por FULANO, Reitora, em 03/02/2025, às 09:29"
    contrato = "CONTRATO N° 08/2025 DE OBRA PÚBLICA\nDocumento assinado eletronicamente por FULANO, Diretor, em 17/06/2025, às 12:48\nextrato de outro contrato DATA DA ASSINATURA: 13/06/2025"
    assert P.assinatura_do_contrato([("Portaria - Gestão de Contrato (1)", portaria), ("Contrato 08/2025 (2)", contrato)], "8/2025") == (date(2025, 6, 17), "Contrato 08/2025 (2)")


def test_pagina_do_diario_so_vale_a_data_do_extrato_do_proprio_contrato():
    pagina = ("INSTRUMENTO: Contrato nº 001/2025 DATA DA ASSINATURA: 13/03/2025\nINSTRUMENTO: Termo de Contrato nº 037/2025. DATA DA ASSINATURA: 20/04/2025\n"
              "INSTRUMENTO: Contrato nº 040/2025 DATA DA ASSINATURA: 24/05/2025")
    assert P.assinatura_do_contrato([("Publicação DOERJ do contrato nº 037/2025 (9)", pagina)], "37/2025")[0] == date(2025, 4, 20)
    assert P.assinatura_do_contrato([("Publicação D.O. - Extrato TA 01 ao Contrato nº 037/2025 (9)", pagina)], "37/2025") is None
    sem_data = "I N S T R U M E N TO : Contrato nº 037/2025. VALOR: R$ 1,00 Id: 123456\nI N S T R U M E N TO : Contrato nº 040/2025 DATA DA ASSINATURA: 24/05/2025"
    assert P.assinatura_do_contrato([("Publicação do contrato nº 037/2025 (9)", sem_data)], "37/2025") is None


def test_data_de_outro_ano_que_o_numero_do_contrato_nao_serve():
    t = "CONTRATO Nº 188/2024\nRio de Janeiro, 10 de março de 2019."
    assert P.assinatura_do_contrato([("Contrato 188/2024", t)], "188/2024") is None


def test_positivo_le_o_percentual_do_termo_de_pavimentacao():
    from compliance_agent.padroes import _aditivos_comum as C
    ds = C.declaracoes_do_processo([({"i": 7, "titulo": "Termo Aditivo", "fonte": "x"}, TERMO)])["36/2025"]
    j = P.julgar(ds, date(2025, 12, 3))
    assert (j["grau"], j["dias"], j["pct"]) == ("forte", 17, 47.55)


def test_grau_pelo_tempo_e_pelo_tamanho():
    c = date(2024, 1, 10)
    assert P.julgar([_d(25.0, "2024-06-01")], c)["grau"] == "forte"                 # até seis meses
    assert P.julgar([_d(25.0, "2024-12-01")], c)["grau"] == "medio"                 # no primeiro ano, dentro dos 25%
    assert P.julgar([_d(47.18, "2024-12-20")], c)["grau"] == "forte"                # no primeiro ano, acima dos 25%


def test_soma_os_termos_do_primeiro_ano():
    j = P.julgar([_d(12.0, "2024-03-01", 1), _d(12.5, "2024-05-01", 2), _d(20.0, "2026-05-01", 3)], date(2024, 1, 10))
    assert (j["pct"], j["dias"], len(j["itens"])) == (24.5, 112, 2)


def test_negativos():
    c = date(2024, 1, 10)
    assert P.julgar([_d(25.0, "2025-03-01")], c) is None                            # depois de um ano
    assert P.julgar([_d(15.0, "2024-03-01")], c) is None                            # pequeno
    assert P.julgar([_d(25.0, "2023-12-01")], c) is None                            # antes do contrato: data trocada
    assert P.julgar([_d(25.0, None)], c) is None
    assert P.julgar([{**_d(25.0, "2024-03-01"), "trecho": "acréscimo por reajuste pelo IPCA"}], c) is None


def test_termo_e_contrato_que_so_a_esteira_leu(tmp_path):
    import json
    d = tmp_path / "510001_000907_2026"
    d.mkdir()
    def grava(num, texto):
        (d / f"sei_{num}.abc.e4.json").write_text(json.dumps({"doc_id": f"sei:{num}", "paginas": [{"texto": texto}]}, ensure_ascii=False), encoding="utf-8")
    grava("139450305", "Governo do Estado\nTERMO DE ADITIVO\n1.º \nTERMO \nADITIVO \nDE ALTERAÇÃO AO CONTRATO SECID\nN.º 036/2025, QUE FAZEM ENTRE SI\nCLÁUSULA PRIMEIRA - OBJETO acréscimo no valor de R$ 35.599.432,94 "
                       "equivalente a 47,554 % do valor inicial atualizado do Contrato\nDocumento assinado eletronicamente por FULANO, Secretário, em\n16/12/2025, às 16:34")
    grava("139448921", "Governo do Estado\nCONTRATO SECID N.º 036/2025\nDocumento assinado eletronicamente por FULANO, Secretário, em 15/10/2025, às 14:59")
    grava("2", "Governo do Estado\nÀ SUBGOGE, Trata o presente de Termo Aditivo de alteração quantitativa ao Contrato nº 12/2025, que visa ao acréscimo de 20% do valor inicial do contrato")
    grava("1", "Despacho que fala do acréscimo do TERMO ADITIVO ao contrato")
    lidos = P.da_esteira(tmp_path)
    assert list(lidos) == ["510001_000907_2026"]
    termos, papeis = lidos["510001_000907_2026"]
    assert [d["i"] for d, _ in termos] == ["139450305"] and len(papeis) == 1
    j = P.do_processo(termos, papeis)
    assert (j[0], j[1][0], j[2]["pct"], j[2]["dias"], j[2]["grau"]) == ("36/2025", date(2025, 10, 15), 47.55, 62, "forte")


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert P.ID in R.ASSUNTO["J5"] and P.ID in R.ASSUNTO["P3"]
