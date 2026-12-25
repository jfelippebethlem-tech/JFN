# -*- coding: utf-8 -*-
"""Grade do SIAFE lida bloco a bloco: vale só se fechar o total que o SIAFE declara; senão, nada é acrescentado."""
import asyncio

import pytest

from compliance_agent import siafe_ob_orcamentaria as S


class Grade:
    """Tabela virtual do ADF: blocos de 50, só os 2 últimos ficam no DOM; `sumido` nunca chega."""

    def __init__(self, total=735, sumido=None, declara=None):
        self.total, self.sumido, self.declara = total, sumido, declara or total
        self.dom, self.rolagens = [0], 0

    def linha(self, k):
        return [f"2026OB{k:05d}", "133100", "25/12/2026", f"{k},00"]

    async def evaluate(self, js, arg=None):
        if arg is not None:
            self.rolagens += 1
            ini = int(arg / 40 / 50 + 0.01) * 50
            if ini != self.sumido:
                self.dom = [*self.dom, ini][-2:]
            return None
        return {"sh": self.declara * 40, "blocos": [
            {"ini": i, "total": self.declara, "linhas": [self.linha(k) for k in range(i, min(i + 50, self.total))]}
            for i in self.dom]}

    async def wait_for_timeout(self, ms):
        await asyncio.sleep(0)


def ler(g, vistos=None):
    vistos, linhas = vistos if vistos is not None else set(), []
    return asyncio.run(S._colher_blocos(g, vistos, linhas, teto_bloco_s=0.05)), vistos, linhas


@pytest.mark.parametrize("total", [1, 50, 51, 735, 1000])
def test_le_todas_as_linhas_com_uma_rolagem_por_bloco(total):
    g = Grade(total)
    ok, vistos, linhas = ler(g)
    assert ok and [r[0] for r in linhas] == [f"2026OB{k:05d}" for k in range(total)] and len(vistos) == total
    assert g.rolagens == (total - 1) // 50


@pytest.mark.parametrize("kw", [{"sumido": 350}, {"total": 700, "declara": 735}])
def test_total_que_nao_fecha_nao_acrescenta_nada(kw):
    assert ler(Grade(**kw)) == (False, set(), [])


def test_nao_repete_o_que_ja_foi_visto():
    ok, _, linhas = ler(Grade(60), vistos={"2026OB00003"})
    assert ok and len(linhas) == 59
