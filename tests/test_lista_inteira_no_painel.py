# -*- coding: utf-8 -*-
"""A rota manda a lista inteira e o total verdadeiro; `limite` só recorta a resposta (25/12/2026)."""
from __future__ import annotations

import json

from rotas import intel_contratacao as IC
from rotas import investigacao as inv


def test_recorte_nao_mexe_no_total_nem_nas_listas_de_apoio():
    d = {"ok": True, "n": 7, "achados": list(range(7)), "folhas": ["a", "b", "c", "d"]}
    r = inv._recortar(d, 3)
    assert (r["n"], r["achados"], len(r["folhas"])) == (7, [0, 1, 2], 4)
    assert len(d["achados"]) == 7                       # o valor guardado no cache não é tocado
    assert len(inv._recortar(d, None)["achados"]) == 7


def test_dois_limites_usam_um_calculo_so_e_sem_limite_vem_tudo(monkeypatch):
    guardado, pedidos = {}, []

    def calc(chave, ttl, f):
        if chave not in guardado:
            guardado[chave] = f()
        return guardado[chave]

    def fora(funcao, **args):
        pedidos.append(args["limite"])
        return {"ok": True, "n": 1290, "achados": [{"i": i} for i in range(1290)][:args["limite"]]}
    monkeypatch.setattr(IC, "_cache_calc", calc)
    monkeypatch.setattr(IC, "_noutro_processo", fora)
    curta = json.loads(IC.api_intel_fornecedor_dependente(limite=6).body)
    inteira = json.loads(IC.api_intel_fornecedor_dependente().body)
    assert (len(curta["achados"]), curta["n"]) == (6, 1290)
    assert len(inteira["achados"]) == 1290 and pedidos == [inv.TETO_LISTA]
