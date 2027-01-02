# -*- coding: utf-8 -*-
"""pago_inteiro_logo_apos_assinar — valores e datas do Vital Brazil (contrato 021/2022); empresa fictícia."""
from datetime import date

from compliance_agent.padroes import pago_inteiro_logo_apos_assinar as P


def _x(**k):
    obj = k.pop("objeto", "Aquisição de 01 (uma) linha de blíster para sólidos orais, composta por 02 (dois) equipamentos")
    pr = k.pop("prazo", "03 (três) meses")
    return {"contrato": "21/2022", "termo": False, "processo": "SEI-080005/000631/2022", "assinatura": date(2022, 9, 9), "valor": 70480000.0, "partes": "INSTITUTO VITAL BRAZIL S.A (IVB) e ALFA GAMA COMÉRCIO EIRELI",
            "campos": {"OBJETO": obj, "PRAZO": pr}, **k}


def _ob(v, dia=(2022, 9, 15), ug="297100", p=""):
    return {"dia": date(*dia), "valor": v, "ug": ug, "processo": p, "ob": "2022OB1"}


def test_positivo_linha_de_blister_paga_em_seis_dias():
    r = P.julgar(_x(), [_ob(44150000.0), _ob(26330000.0), _ob(369050.0, (2022, 12, 28))])
    assert (r["grau"], r["dias"], r["pago"], r["laco"]) == ("forte", 6, 70480000.0, "mesmo valor")


def test_medio_sem_processo_na_ob_ou_mais_de_uma_semana():
    assert P.julgar(_x(valor=87990347.25), [_ob(80000000.0, (2022, 9, 10))])["grau"] == "medio"                # Educação, livros: 91% no dia seguinte
    assert P.julgar(_x(valor=2882500.0), [_ob(2882500.0, (2022, 9, 19))])["grau"] == "medio"


def test_negativos():
    assert P.julgar(_x(), [_ob(70480000.0, (2022, 10, 15))]) is None                                           # pago depois de 15 dias
    assert P.julgar(_x(prazo="10 (dez) dias"), [_ob(70480000.0)]) is None                                       # entrega imediata
    assert P.julgar(_x(objeto="cota de patrocínio da feira"), [_ob(70480000.0)]) is None
    assert P.julgar(_x(termo=True), [_ob(70480000.0)]) is None
    assert P.julgar(_x(valor=10e6), [_ob(2.5e6, (2022, 9, 12 + i)) for i in range(4)]) is None                   # quatro ordens: serviço que já corria
    assert P.julgar(_x(valor=500000.0), [_ob(450000.0, p="SEI-080005/000999/2022")]) is None                     # outro processo, valor diferente
    assert P.julgar(_x(), [_ob(35240000.0), _ob(35240000.0, ug="294200")]) is None                              # metade em cada unidade


def test_empresa_do_extrato_pega_o_nome_mais_comprido():
    ini = {"ALFAGAMA": ["ALFAGAMA", "ALFAGAMACOMERCIO"]}
    assert P.empresa_do_extrato(_x()["partes"], ini) == "ALFAGAMACOMERCIO" and P.empresa_do_extrato("OUTRA", ini) is None
