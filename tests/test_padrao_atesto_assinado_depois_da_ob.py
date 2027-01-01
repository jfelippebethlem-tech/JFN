# -*- coding: utf-8 -*-
"""atesto_assinado_depois_da_ob — SEI-330005/000018/2025 (112465651 × 2025OB00593) e SEI-030001/061034/2024 (83617673 × 11 OB de 16/09/2024)."""
from datetime import date

from compliance_agent.padroes import atesto_assinado_depois_da_ob as R

ATESTO = ("ATESTADO DE REALIZAÇÃO DOS SERVIÇOS Atestamos que os serviços constantes na Nota Fiscal nº 10815 de 08/09/2025 (112464202), referente ao Contrato nº 005/2021, firmado com a empresa "
          "MGS Clean Soluções e Serviços Ltda, referente ao mês de AGOSTO/2025, foram executados. Data de início contratual: 29 de Novembro de 2021. Valor da fatura: R$ 118.441,47. "
          "Rio de Janeiro, 09 de setembro de 2025 Documento assinado eletronicamente por Fulano, Gerente, em 04/02/2026, às 14:51, conforme horário oficial de Brasília. "
          "Documento assinado eletronicamente por Beltrano, Assistente II, em 05/02/2026, às 14:51, conforme")
CERTIDAO = ("DESPACHO Após análise do presente processo, efetuamos a Liquidação 83616421, no valor total de R$ 110.000,00, em favor dos credores listados na planilha, referente à competência do mês "
            "de agosto de 2024. ATESTAMOS e CERTIFICAMOS a regularidade da liquidação da despesa. Documento assinado eletronicamente por Fulana, Assistente II, em 30/10/2024, às 15:11, conforme "
            "Documento assinado eletronicamente por Beltrana, Coordenadora, em 07/11/2024, às 10:00, conforme")


def ob(num, dia, valor, comp, nome="MGS CLEAN SOLUCOES E SERVICOS LTDA", credor="19088605000104", nl="2025NL00385"):
    return {"numero": num, "dia": dia, "valor": valor, "comp": comp, "nome": nome, "credor": credor, "nl": nl}


OB = ob("2025OB00593", date(2025, 9, 16), 107618.72, "08/2025")


def _a(texto, n="1"):
    return {**R.ler(texto), "doc": n}


def test_positivo_atesto_assinado_cinco_meses_depois():
    (x,) = R.julgar([_a(ATESTO)], [OB])
    assert (x["em"], x["pago_em"], x["obs"]) == (date(2026, 2, 4), date(2025, 9, 16), [OB])
    assert x["grau"] == "medio"                                                            # o papel é de 09/09, antes da OB: a assinatura é que atrasou
    assert R.julgar([_a(ATESTO.replace("09 de setembro de 2025", "04 de fevereiro de 2026"))], [OB])[0]["grau"] == "forte"


def test_positivo_certidao_que_soma_varias_ordens():
    obs = [ob(f"2024OB{i}", date(2024, 9, 16), 10000.0, "08/2024", f"ASSOCIACAO DE APOIO {i}", str(i) * 14) for i in range(1, 12)]
    (x,) = R.julgar([_a(CERTIDAO)], obs)
    assert (x["grau"], len(x["obs"]), x["em"]) == ("medio", 11, date(2024, 10, 30))         # é a certidão da contabilidade, não o atesto do serviço
    assert R.julgar([_a(CERTIDAO)], obs[:9]) == []


def test_positivo_pela_nota_de_liquidacao():
    t = "ATESTO a prestação do serviço da 2025NL00385. Documento assinado eletronicamente por Fulano, Gerente, em 04/02/2026, às 14:51"
    assert R.julgar([_a(t)], [OB])[0]["pago_em"] == date(2025, 9, 16)


def test_negativo_ja_havia_atesto_da_mesma_nota_antes_da_ob():
    antes = ATESTO.replace("04/02/2026", "10/09/2025").replace("05/02/2026", "10/09/2025")
    assert R.julgar([_a(antes, "1"), _a(ATESTO, "2")], [OB]) == []
    assert R.julgar([_a(ATESTO, "2"), {**R.ler(antes.split("Documento assinado")[0]), "doc": "1"}], [OB]) == []      # o outro está sem assinatura legível: não se sabe


def test_negativo_outro_mes_outro_valor_outro_credor_e_ordem_certa():
    a = _a(ATESTO)
    assert R.julgar([a], [{**OB, "comp": "07/2025"}]) == []
    assert R.julgar([a], [{**OB, "valor": 50000.0}]) == []
    assert R.julgar([a], [{**OB, "nome": "LIGHT SERVICOS DE ELETRICIDADE SA", "credor": "60444437000146"}]) == []
    assert R.julgar([a], [{**OB, "dia": date(2026, 2, 2)}]) == []                           # dois dias úteis: emissão e envio
    assert R.julgar([a], [OB, {**OB, "numero": "2026OB00010", "dia": date(2026, 2, 10)}]) == []      # há outra OB igual depois: pode ser a dele
    assert R.julgar([a], [{**OB, "dia": date(2025, 8, 12)}]) == []                          # competência da OB é o mês em que se pagou, não o do serviço


def test_negativo_retificacao_e_dois_meses_no_mesmo_papel():
    assert R.ler("Atestado em substituição ao 112465651. " + ATESTO) is None
    assert R.julgar([_a(ATESTO.replace("AGOSTO/2025", "AGOSTO/2025 e ao mês de SETEMBRO/2025"))], [OB]) == []


def test_negativo_mes_digitado_errado_no_papel():
    """SEI-140001/055134/2024 (125050376): «JANEIRO/2025» no atesto de janeiro de 2026; a 2026OB00258, de 25/02/2026, paga o mesmo valor treze dias depois da assinatura."""
    a, certa = _a(ATESTO), {**OB, "numero": "2026OB00258", "dia": date(2026, 2, 25), "comp": "01/2026"}
    assert R.julgar([a], [OB, certa]) == []
    janeiro = _a(ATESTO.replace("AGOSTO/2025", "JANEIRO/2026").replace("10815", "20001"), "2")
    assert [x["doc"] for x in R.julgar([a, janeiro], [OB, certa])] == ["1"]                # essa OB já tem o atesto dela
    assert len(R.julgar([a], [OB, {**certa, "dia": date(2026, 5, 25)}])) == 1              # longe da assinatura


def test_negativo_papel_corrigido_dias_depois_com_o_mes_certo():
    """SEI-150016/014401/2024: o atesto de «abril de 2024» (77159930, de 19/06) foi cancelado e refeito como maio (77435446, de 24/06), com o mesmo valor."""
    a = _a(ATESTO)
    refeito = {**_a(ATESTO.replace("AGOSTO/2025", "JANEIRO/2026").replace("10815", "20001"), "2"), "em": date(2026, 2, 9)}
    assert R.julgar([a, refeito], [OB]) == []


def test_negativo_ob_seguinte_dentro_do_proprio_mes():
    """SEI-210001/019099/2024: certidão «outubro/2025» de 23/12/2025; a OB de mesmo valor é de 30/12/2025, competência 12/2025."""
    assert R.julgar([_a(ATESTO)], [OB, {**OB, "numero": "2026OB9", "dia": date(2026, 2, 26), "comp": "02/2026"}]) == []


def test_negativo_a_ob_ja_tem_papel_do_mesmo_mes_com_valor_pouco_diferente():
    """SEI-210001/019099/2024: a certidão de outubro é de 14/11/2025, R$ 869.390,83; a de 23/12/2025, também «outubro», traz R$ 861.243,34."""
    antes = {**_a(ATESTO.replace("118.441,47", "119.900,00").replace("10815", "999"), "2"), "em": date(2025, 9, 10)}
    assert R.julgar([_a(ATESTO), antes], [OB]) == []
