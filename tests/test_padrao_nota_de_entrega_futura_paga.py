# -*- coding: utf-8 -*-
"""nota_de_entrega_futura_paga — EMATER × Vale Alpino; a nota siderúrgica → contratada da Ponte do Pilar é o controle regular."""
from compliance_agent.padroes import nota_de_entrega_futura_paga as M

NOTA = ("DANFE PROTOCOLO DE AUTORIZAÇÃO DE USO SIMPLES FATURAMENTO {cnpj} EMISSAO 23/05/2025 CST CFOP UNID. QUANT. 25171000 041 {cfop} M3 "
        "4.610,00 218,68 VALOR TOTAL DA NOTA 1.008.114,80 DESTINATARIO 29.223.492/0001-66")
OB = {"numero_ob": "2025OB00751", "credor": "21504649000110", "data_emissao": "23/06/2025", "valor": 1008114.80}


def _n(cfop="5922", cnpj="21.504.649/0001-10"):
    return {**M.ler_nota(NOTA.format(cfop=cfop, cnpj=cnpj)), "doc": "doc 33 (101888951)"}


def test_positivo_emater_nota_de_simples_faturamento_paga():
    n = _n()
    assert n["futura"] and n["valor"] == 1008114.80
    r = M.julgar([n], [OB])
    assert r["grau"] == "forte" and r["casos"][0]["ob"]["numero_ob"] == "2025OB00751"


def test_uma_ob_paga_uma_nota_so_e_sem_valor_igual_e_medio():
    r = M.julgar([_n(), _n()], [OB])
    assert [bool(c["ob"]) for c in r["casos"]] == [True, False]
    assert M.julgar([_n()], [{**OB, "valor": 300000.0}])["grau"] == "medio"


def test_negativo_nota_do_fornecedor_para_a_contratada():
    """SEI-330001/001005/2024, doc 67: a siderúrgica fatura contra a contratada; a OB é da contratada."""
    assert M.julgar([_n(cnpj="28.365.032/0001-00")], [OB]) is None


def test_negativo_com_nota_de_remessa_ou_sem_pagamento_depois():
    assert M.julgar([_n(), _n("5116")], [OB]) is None
    assert M.julgar([_n()], []) is None
    assert M.julgar([_n()], [{**OB, "data_emissao": "10/05/2025"}]) is None


def test_negativo_venda_comum_e_numero_que_parece_cfop():
    assert M.ler_nota(NOTA.format(cfop="5120", cnpj="21.504.649/0001-10")) is None
    assert M.ler_nota("Telefone 2641-5922 simples faturamento CFOP 5102") is None


def test_negativo_com_relacao_de_cargas_junto_da_nota():
    """SEI-020001/001238/2024: «Relatório de Entrega» logo depois da nota, com placa e toneladas de cada viagem."""
    assert M.julgar([{**_n(), "entregue": True}], [OB]) is None


def test_data_e_a_do_protocolo_e_nao_a_da_lei_citada():
    t = NOTA.format(cfop="5922", cnpj="04.676.236/0001-01") + " 233240072798823 15/07/2024 13:47:30 LEI 9.191 DE 28/12/2020"
    assert M.ler_nota(t)["data"].isoformat() == "2024-07-15"
