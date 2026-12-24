"""24/12/2026: a paginação relia a página anterior quando a nova demorava e dava a lista por completa."""
import asyncio
import time

import pytest

pytest.importorskip("playwright")
from tools import sei_busca_mgs as B  # noqa: E402


class Tela:
    """`paginas`: (de, até, total, [processos]). `atraso`: quantas leituras a página nova demora a chegar."""
    def __init__(self, paginas, atraso=0, trava_em=None):
        self.p, self.i, self.atraso, self.trava, self.falta = paginas, 0, atraso, trava_em, 0

    async def evaluate(self, _js):
        if self.i + 1 >= len(self.p):
            return False
        self.i, self.falta = self.i + 1, self.atraso
        return True

    async def wait_for_timeout(self, _ms):
        await asyncio.sleep(0.001)

    async def content(self):
        i = self.i
        if self.falta or self.trava == self.i:
            self.falta = max(0, self.falta - 1)
            i -= 1
        de, ate, total, ps = self.p[i]
        return (f'<div class="pesquisaBarraD">Exibindo {de} - {ate} de {total}</div>'
                + "".join(f'<a class="protocoloNormal" title="Pagamento">SEI-{x}</a>' for x in ps))


def _roda(tela, paginas=10, prazo=None, espera_s=0.05, monkeypatch=None, tmp=None):
    monkeypatch.setattr(B, "RAIZ", tmp)
    (tmp / "data").mkdir(exist_ok=True)

    async def nada():
        return None

    async def tudo():
        laudo = B.parse_resultado(await tela.content())
        achados = dict(laudo["processos"])
        fim = await B.paginar(tela, nada, achados, laudo, paginas, prazo or time.monotonic() + 30, espera_s)
        return fim, sorted(achados)
    return asyncio.run(tudo())


A, C, D = "080002/000001/2024", "080002/000002/2024", "080002/000003/2024"
P3 = [(1, 10, 25, [A]), (11, 20, 25, [A]), (21, 25, 25, [C, D])]


def test_pagina_lenta_e_pagina_so_com_repetidos_nao_encerram(monkeypatch, tmp_path):
    fim, achados = _roda(Tela(P3, atraso=4), espera_s=5, monkeypatch=monkeypatch, tmp=tmp_path)
    assert fim == "ultima_pagina" and achados == [f"SEI-{x}" for x in (A, C, D)]


def test_pagina_que_nao_vira_teto_e_prazo_sao_parciais(monkeypatch, tmp_path):
    fim, achados = _roda(Tela(P3, trava_em=1), monkeypatch=monkeypatch, tmp=tmp_path)
    assert fim == "pagina_nao_virou" and fim in B.PARCIAIS and achados == [f"SEI-{A}"]
    fim, _ = _roda(Tela(P3), paginas=1, monkeypatch=monkeypatch, tmp=tmp_path)
    assert fim == "teto_de_paginas" and fim in B.PARCIAIS
    fim, _ = _roda(Tela(P3), prazo=time.monotonic() - 1, monkeypatch=monkeypatch, tmp=tmp_path)
    assert fim == "prazo" and fim in B.PARCIAIS


def test_uma_pagina_so_e_lista_inteira(monkeypatch, tmp_path):
    fim, _ = _roda(Tela([(1, 3, 3, [A])]), monkeypatch=monkeypatch, tmp=tmp_path)
    assert fim == "ultima_pagina" and fim not in B.PARCIAIS
