# -*- coding: utf-8 -*-
"""26/12/2026: número de papel, incompleto ou de ano impossível entrava na fila do SEI (28 pedidos, 15 de 2027 ou 2028)."""
import json
from datetime import datetime

import pytest

from compliance_agent.dominio import processo_id as PI
from compliance_agent.fluxo import fila


class Con:
    def __init__(self):
        self.gravados = []

    def execute(self, sql, par=()):
        self.gravados.append(par)
        return type("R", (), {"fetchone": lambda _s: (1,)})()


@pytest.mark.parametrize("n", ["E-10/006.278/2018", "PGE/000.000019/2025", "406/2025", "380001/000000/1715", "270842/008178/2821",
                               f"270006/011165/{datetime.now().year + 1}", "", None])
def test_numero_que_nao_existe_no_sei_nao_entra(n):
    con = Con()
    assert fila.enfileirar(con, "arvore", f"arvore:{n}", {"processo": n}) is None and not con.gravados
    assert PI.chave_para_pedir(n) is None


@pytest.mark.parametrize("n,certo", [("080002/011492/3/2024", "080002/011492/2024"), ("080002/011492-3/2024", "080002/011492/2024"),
                                     ("SEI-080001/3/2025", "080001/000003/2025"), ("140001/012802/2025", "140001/012802/2025")])
def test_grafia_torta_vira_um_pedido_so(n, certo):
    con = Con()
    assert fila.enfileirar(con, "arvore", f"arvore:{n}", {"processo": n, "origem": "x"}) == 1
    assert con.gravados[0][1] == f"arvore:{certo}" and json.loads(con.gravados[0][2]) == {"processo": certo, "origem": "x"}


def test_outro_tipo_de_trabalho_nao_e_conferido():
    con = Con()
    assert fila.enfileirar(con, "legado:x", "legado:x", {}) == 1
