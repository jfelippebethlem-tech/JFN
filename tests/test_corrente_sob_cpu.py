# -*- coding: utf-8 -*-
"""28/12/2026: a leitura em corrente segue com a CPU ocupada (prioridade mínima) e para com memória ou disco apertados."""
import pytest

from compliance_agent.fluxo import corrente as C


class Con:
    def __init__(self, linha):
        self.linha = linha

    def execute(self, *a):
        return self

    def fetchone(self):
        return self.linha


@pytest.mark.parametrize("linha,chave,para", [
    (("contido", ["cpu some 75.0 > 60"]), "1", False),
    (("contido", ["cpu some 75.0 > 60"]), "", True),
    (("contido", ["cpu some 75.0 > 60", "mem some 12.0 > 10"]), "1", True),
    (("contido", ["disco livre 3%"]), "1", True),
    (("contido", []), "1", True),
    (("folga", []), "1", False),
    (None, "1", False),
])
def test_contido(monkeypatch, linha, chave, para):
    monkeypatch.setenv("JFN_CORRENTE_SOB_CPU", chave)
    assert C.contido(Con(linha), "vm3") is para
