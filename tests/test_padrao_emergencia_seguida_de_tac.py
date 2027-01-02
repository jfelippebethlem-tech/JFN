# -*- coding: utf-8 -*-
"""emergencia_seguida_de_tac — contrato emergencial vencido, mesma empresa paga por termo de ajuste. Empresas fictícias."""
from compliance_agent import pericia_retorno as R
from compliance_agent.padroes import emergencia_seguida_de_tac as P


def _termo(n, mes, proc=None):
    return {"numero": f"{n}/2026", "processo": proc or f"080002/00000{n}/2026", "empresa": "ALFA", "valor": 999.0, "de": f"2026-{mes:02d}-01", "ate": f"2026-{mes:02d}-28"}


def _caso(termos, fim="2025-11-30", num="2024009141", **extra):
    return {"sei_norm": "08000200474332024", "contratacao": num, "unidade": "FS", "empresa": "ALFA LTDA", "cnpj": "11222333000181", "contratado": "2024-11-07",
            "fim": fim, "contratos_a_conferir": [], "termos": termos, **extra}


def _obs(*ns, credor="11222333000181", valor=100.0):
    return {f"SEI-080002/00000{n}/2026": [{"numero_ob": f"OB{n}", "credor": credor, "valor": valor}] for n in ns}


def test_positivo_tres_meses_de_termo_pago_depois_do_fim():
    a = P.julgar(_caso([_termo(1, 1), _termo(2, 2), _termo(3, 3)]), _obs(1, 2, 3))
    assert a["grau"] == "forte" and a["termos_pagos"] == 3 and a["valor_pago_nos_termos"] == 300.0
    assert a["processo"] == "SEI-080002/004743/2024" and "30/11/2025" in a["prova"] and "R$ 300,00" in a["prova"]


def test_valor_e_o_da_ob_e_nunca_o_do_termo():
    assert P.julgar(_caso([_termo(1, 1)]), _obs(1))["valor_pago_nos_termos"] == 100.0


def test_um_mes_de_transicao_ou_contrato_a_conferir_e_medio():
    assert P.julgar(_caso([_termo(1, 1)]), _obs(1))["grau"] == "medio"
    a = P.julgar(_caso([_termo(1, 1), _termo(2, 2), _termo(3, 3)], contratos_a_conferir=["2024000418"]), _obs(1, 2, 3))
    assert a["grau"] == "medio" and "2024000418" in a["prova"]


def test_negativo_termo_sem_ob_paga_ou_pago_a_outra_empresa():
    assert P.julgar(_caso([_termo(1, 1)]), {}) is None
    assert P.julgar(_caso([_termo(1, 1)]), _obs(1, credor="99888777000100")) is None


def test_dois_termos_no_mesmo_processo_nao_somam_a_ob_duas_vezes():
    a = P.julgar(_caso([_termo(1, 1), _termo(2, 2, "080002/000001/2026")]), _obs(1))
    assert a["valor_pago_nos_termos"] == 100.0


def test_termo_de_dois_lotes_fica_no_que_venceu_por_ultimo():
    t = _termo(1, 1)
    cs = P.sem_repetir([_caso([t], "2025-10-31", "A"), _caso([t], "2025-11-13", "B"), _caso([t], "2025-11-13", "C")])
    assert [c["contratacao"] for c in cs] == ["C"]


def test_a_pericia_conhece_a_regra():
    assert P.ID in R.ASSUNTO["J3"] and P.ID in R.ASSUNTO["O4"]
