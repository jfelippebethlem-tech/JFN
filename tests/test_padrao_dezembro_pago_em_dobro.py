# -*- coding: utf-8 -*-
"""dezembro_pago_em_dobro — contrato mensal com cerca de duas mensalidades pagas antes de dezembro acabar."""
import pytest

from compliance_agent.padroes import dezembro_pago_em_dobro as P


def _ob(mes, valor, dia=10, comp=None, n=None, ano=2025):
    return {"numero_ob": n or f"{ano}OB{mes:02d}{dia:02d}", "data": f"{ano}-{mes:02d}-{dia:02d}", "valor": valor, "competencia": comp}


def _ano(valor, meses=range(2, 12), **k):
    return [_ob(m, valor, **k) for m in meses]


def test_positivo_k8_o_dobro_exato_em_2_de_dezembro():
    r = P.julgar([*_ano(420536.70), _ob(12, 841073.40, 2, n="2025OB03417")])
    assert r["grau"] == "medio" and r["razao"] == 2.0 and r["excedente"] == 420536.70 and r["obs"] == ["2025OB03417"]


def test_positivo_nova_rodovia_valor_medido_varia():
    r = P.julgar([*_ano(563477.10), _ob(12, 1106415.87, 18)])
    assert r["grau"] == "fraco" and r["razao"] == 1.96


def test_positivo_cs_brasil_dia_22_perde_um_grau():
    assert P.julgar([*_ano(190678.18), _ob(12, 378880.00, 22)])["grau"] == "fraco"


def test_positivo_duas_obs_de_uma_mensalidade():
    assert P.julgar([*_ano(50000.0), _ob(12, 50000.0, 3), _ob(12, 50000.0, 15)])["obs"] == ["2025OB1203", "2025OB1215"]


def test_mes_sem_ob_antes_pode_ser_nota_atrasada():
    r = P.julgar([*_ano(50000.0, [1, 2, 3, 4, 5, 6, 7, 9, 10, 11]), _ob(12, 100000.0, 2)])
    assert r["grau"] == "fraco" and r["buracos"] == [8]


@pytest.mark.parametrize("obs, janeiro", [
    ([*_ano(50000.0, range(2, 11)), _ob(12, 100000.0, 3)], 0.0),                         # sem OB em novembro: dezembro quita outubro
    ([*_ano(50000.0)[:-1], _ob(11, 50000.0, comp="09/2025"), _ob(12, 100000.0, 3)], 0.0),   # paga-se dois meses depois
    ([*_ano(50000.0), _ob(12, 100000.0, 3)], 50000.0),                                   # janeiro pagou dezembro
    ([*_ano(50000.0), _ob(12, 50000.0, 3), _ob(12, 50000.0, 29)], 0.0),                  # a segunda saiu com o mês acabando
    ([*_ano(50000.0), _ob(12, 65000.0, 3)], 0.0),                                        # repactuação
    ([*_ano(50000.0), _ob(12, 150000.0, 3)], 0.0),                                       # três parcelas: outro fato
    ([*_ano(5000.0), _ob(12, 10000.0, 3)], 0.0),                                         # abaixo do piso
    ([*_ano(50000.0, [8, 9, 10, 11]), _ob(12, 100000.0, 3)], 0.0),                       # poucos meses para dizer a mensalidade
])
def test_negativos(obs, janeiro):
    assert P.julgar(obs, janeiro) is None


@pytest.mark.parametrize("texto, diz", [
    ("Lote I no período de Novembro e Dezembro de 2025, em nome da empresa", "dezembro"),
    ("Referente ao período de 01/12/2025 a 31/12/2025. Contrato", "dezembro"),
    ("SERVIÇOS REALIZADOS NO MÊS DE DEZEMBRO DE 2025 LOTE 3", "dezembro"),
    ("no período de outubro e novembro de 2025", "atrasado"),
    ("Processo Competência Data Valor Nota Fiscal 128 10/2025 01/11/2025 622.282,30", "outubro já liquidado"),
    ("referente à repactuação da CCT", "outra parcela"),
    ("referente ao mês de dezembro de 2024", None),
    ("vigência no período de janeiro a dezembro de 2025", None),
    ("referente à nota 10. Rio de Janeiro, 03 de dezembro de 2025", None),
    ("referente à nota 10. Rio de Janeiro, 03 dezembro de 2025", None),
])
def test_o_que_os_autos_dizem(texto, diz):
    assert P.nos_autos([("doc 1", texto)], "2025")[0] == diz


def test_pedido_de_reserva_orcamentaria_nao_prova_o_mes_pago():
    assert P._TIT_NAO.search("Despacho de Solicitação de Reserva Orçamentária 145934195")
    assert not P._TIT_NAO.search("Despacho de Solicitação de Liquidação de Despesa 121055982")
