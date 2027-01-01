# -*- coding: utf-8 -*-
"""tac_encomendado — ofício que manda a empresa seguir servindo sem contrato e já garante a indenização."""
from datetime import date

import pytest

from compliance_agent.padroes import tac_encomendado as M

ASS = " Documento assinado eletronicamente por Fulana de Tal, Diretora Administrativa, em {}, às 16:26, conforme horário oficial de Brasília"
OF = ("Of.FS/DIRAF Nº199 Rio de Janeiro, 27 de fevereiro de 2026 Às Empresas Prestadoras de Serviços nas Unidades de Saúde. Requisitamos a manutenção da prestação dos "
      "serviços, para garantir que não haja interrupção do serviço público, garantindo-se a indenização por Termo de Ajuste de Contas, no período de 01 à 31 de março de 2026, "
      "conforme solicitado.")
PAGO = [{"numero": "2026OB17533", "valor": 1098322.64}]


def test_positivo_encomenda_antes_do_mes_e_ob_paga():
    """SEI-080002/019031/2024, 81748043: ofício 563, assinado em 30/07/2024, para agosto; 2024OB27725, R$ 957.373,45."""
    d = M.ler("Of.FS/DIRAF Nº563 Rio de Janeiro, 25 de julho de 2024. Solicitamos que as empresas relacionadas na planilha em anexo permaneçam fornecendo os serviços na Unidade, "
              "garantindo-se a indenização, no período de 01 a 31 de agosto de 2024. Atenciosamente," + ASS.format("30/07/2024"))
    assert (d["em"], d["ini"], d["fim"]) == (date(2024, 7, 30), date(2024, 8, 1), date(2024, 8, 31))
    assert M.grau(d, PAGO) == "forte"
    d = M.ler(OF + ASS.format("27/02/2026"))
    assert (d["em"], d["ini"], d["fim"]) == (date(2026, 2, 27), date(2026, 3, 1), date(2026, 3, 31))
    assert M.grau(d, PAGO) == "forte"
    assert M.grau(d, []) == "medio"                                         # sem OB não se diz pago


def test_oficio_assinado_com_o_mes_em_curso_e_medio():
    assert M.grau(M.ler(OF + ASS.format("05/03/2026")), PAGO) == "medio"


def test_sem_assinatura_vale_a_data_do_oficio_um_degrau_abaixo():
    """SEI-080002/010765/2026, 130248384: a captura do ofício não traz a assinatura; 2026OB17533, R$ 1.098.322,64."""
    d = M.ler(OF)
    assert d["em"] == date(2026, 2, 27) and not d["assinado"] and M.grau(d, PAGO) == "medio"


@pytest.mark.parametrize("trecho, ini, fim", [
    ("garantindo-se a indenização, no périodo de 01 a 31 de agosto de 2024", date(2024, 8, 1), date(2024, 8, 31)),
    ("garantindo-se a indenização dos serviços devidamente prestados, a contar de 07/08/2025", date(2025, 8, 7), None),
    ("garantindo-se a indenização dos serviços devidamente prestados, no período de 01/09/2025 a 30/09/2025", date(2025, 9, 1), date(2025, 9, 30)),
    ("requisitamos a manutenção da prestação de serviços, em caráter indenizatório, a contar de 01 de abril de 2024 até 30 de abril de 2024", date(2024, 4, 1), date(2024, 4, 30)),
    ("garantindo-se a indenização, no período de 01 a 31de março 2024", date(2024, 3, 1), date(2024, 3, 31)),
])
def test_formas_de_escrever_o_periodo(trecho, ini, fim):
    d = M.ler("Prezados, solicitamos que sigam prestando o serviço, " + trecho + "." + ASS.format("25/07/2023"))
    assert (d["ini"], d["fim"]) == (ini, fim)


def test_servico_novo_requisitado_em_carater_indenizatorio():
    """Jesban no Hemorio, SEI-080002/017610/2024, 81565231: não é continuidade, é serviço novo sem contrato."""
    d = M.ler("Requisitamos esta empresa para à prestação de serviços de Manutenção Predial na Unidade HEMORIO, em caráter indenizatório, a contar de 01/ 12/2022." + ASS.format("30/11/2022"))
    assert d["ini"] == date(2022, 12, 1) and M.grau(d, PAGO) == "forte"


@pytest.mark.parametrize("texto", [
    "Solicitamos a manutenção da prestação dos serviços do contrato 201/2024, no período de 01 a 31 de março de 2026.",                                   # contrato em vigor
    "A empresa requer a indenização pelos serviços prestados no período de 01 a 31 de março de 2026.",                                                     # pedido da empresa
    "Encaminhamos o processo de indenização referente aos serviços prestados no período de 01 a 31 de março de 2026, para pagamento.",                      # só cobra
    "A Diretoria requisitou a manutenção da prestação dos serviços, ressaltando que o pagamento, de caráter indenizatório, seria instruído depois.",      # narra outro ofício
])
def test_negativo(texto):
    assert M.ler(texto + ASS.format("27/02/2026")) is None


def test_encomenda_assinada_depois_do_periodo_nao_acende():
    assert M.grau(M.ler(OF + ASS.format("10/04/2026")), PAGO) is None
