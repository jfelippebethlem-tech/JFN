# -*- coding: utf-8 -*-
"""A/B automático: o critério liga só o que fica na faixa do ruído; controle negativo em cada regra."""
from tools import ab_pericia_bracos as AB


def _b(iguais=6, pares=6, perdidos=0, achados=1, prosa=100, peso=0.1):
    return {"iguais": iguais, "pares": pares, "perdidos": perdidos, "achados": achados, "prosa": prosa, "peso": peso,
            "lacunas": 5, "diligencias": 3}


def _amostra(braco: dict, n=10):
    return {"itens": [{"bracos": {"ruido": _b(), "ruido2": _b(), "x": dict(braco)}} for _ in range(n)]}


def test_passa_dentro_do_ruido_e_reprova_fora():
    assert AB.decidir(_amostra(_b(peso=0.08)), "x")[0] is True
    assert AB.decidir(_amostra(_b(achados=0)), "x")[0] is False                       # perdeu achados
    assert AB.decidir(_amostra(_b(prosa=50)), "x")[0] is False                        # prosa encolheu
    assert AB.decidir(_amostra(_b(iguais=5)), "x")[0] is False                        # graus 83%
    assert AB.decidir(_amostra(_b(perdidos=1)), "x")[0] is False                      # grave perdido
    ok, txt = AB.decidir(_amostra(_b(), n=5), "x")
    assert ok is None and "mínimo" in txt                                             # amostra pequena não decide


def test_tolerancia_e_a_do_ruido_de_duas_tiragens():
    d = _amostra(_b(achados=1))
    for i in d["itens"][:2]:
        i["bracos"]["x"]["achados"] = 0                                               # 8 contra 10 do ruído: −2
    assert AB.decidir(d, "x")[0] is False
    d["itens"][0]["bracos"]["x"]["achados"] = 1                                       # 9 contra 10: dentro (−1)
    assert AB.decidir(d, "x")[0] is True


def test_vigia_conta_o_grave_que_o_sonnet_nao_viu():
    """22/12/2026: a conferência só olha achado existente; o grave que o Sonnet não graduou aparece aqui."""
    from compliance_agent.aplicacao.estagios import periciar as P
    assert AB.BRACOS["juiz_atual"]["modelo"] == P.JUIZ_PADRAO

    def item(sonnet, opus):
        return {"processo": "1/1/2026", "idx": 0, "ref": {"graus": sonnet, "achados": 1},
                "bracos": {"juiz_atual": {"graus": opus, "achados": 2}} if opus else {}}
    r = AB.placar_vigia({"itens": [item({"preco": None, "contabil": 1, "juridico": 2}, {"preco": 2, "contabil": 2, "juridico": 2}),
                                   item({"preco": 2}, {"preco": 0}), item({"preco": 0}, None)]})
    assert (r["fatias"], r["graves"], r["perdidos"], r["rebaixados"]) == (2, 3, 1, 1)
    assert len(r["casos"]) == 2 and (r["achados_sonnet"], r["achados_opus"]) == (2, 4)
