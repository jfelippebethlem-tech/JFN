# -*- coding: utf-8 -*-
"""conta_da_parceria_para_a_propria_osc — SEEL × IDJ; a poupança do MCS (SEI-300001/003004/2026) é o controle regular."""
from compliance_agent.padroes import conta_da_parceria_para_a_propria_osc as M

IDJ = ("TRANSF CC PARA CC PJ INSTITUTO DO DESPORTO E JUVENTUD 227986 -1.000.000,00 3.411.000,92 "
       "PIX ENVIADO DES: INSTITUTO DO DESPORTO 30/12 1148434 -400.000,00 3.011.000,92 "
       "PIX ENVIADO DES: UP HOT PEPE LTDA 19/11 1611111 -22.532,80 6.476.353,75 "
       "TRANSF CC PARA CC PJ INSTITUTO DO DESPORTO E JUVENTUD 227443 1.000.000,00 1.000.798,00")
MCS = "TRANSF CC PARA CP PJ MOVIMENTO CULTURAL SOCIAL MCS 1785099 -2.687.315,40 0,00"
CREDOR = "INSTITUTO DO DESPORTO E JUVENTUDE"


def _l(texto):
    r = M.ler_extrato(texto)
    return [{"saida": s, "nome": n, "valor": v, "doc": "doc 7"} for s, k in ((True, "saidas"), (False, "voltas")) for n, v in r[k]]


def test_positivo_idj_manda_para_a_propria_conta():
    r = M.julgar(_l(IDJ), {CREDOR: 6513247.90})
    assert (r["grau"], r["total"], r["voltou"], len(r["saidas"])) == ("forte", 1400000.0, 1000000.0, 2)


def test_valor_menor_e_medio_e_abaixo_do_piso_nada():
    t = "PIX ENVIADO DES: INSTITUTO DO DESPORTO 30/12 1148434 -{} 3.000,00"
    assert M.julgar(_l(t.format("40.000,00")), {CREDOR: 6513247.90})["grau"] == "medio"
    assert M.julgar(_l(t.format("4.000,00")), {CREDOR: 6513247.90}) is None


def test_negativo_poupanca_da_propria_parceria():
    assert M.julgar(_l(MCS), {"Movimento Cultural Social - Mcs": 3022129.01}) is None


def test_negativo_pagamento_a_fornecedor_e_nome_curto():
    assert M.julgar(_l("PIX ENVIADO DES: UP HOT PEPE LTDA 19/11 1611111 -22.532,80 6.476.353,75"), {CREDOR: 6513247.90}) is None
    assert not M.mesma_entidade("INSTITUTO", CREDOR)
