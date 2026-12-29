"""29/12/2026: «database is locked» derrubava a coleta semanal inteira, que recomeçava de 2019."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fisc_coletar_tudo as F  # noqa: E402


class Con:
    voltas = 0

    def rollback(self):
        self.voltas += 1


def _falha(vezes, texto):
    n = []

    def passo():
        n.append(1)
        if len(n) <= vezes:
            raise sqlite3.OperationalError(texto)
        return "feito"
    return passo, n


def test_banco_ocupado_espera_e_retoma():
    con, (passo, n) = Con(), _falha(3, "database is locked")
    assert F._insistir(con, passo, pausa_s=0) == "feito" and len(n) == 4 and con.voltas == 3


def test_ocupado_ate_o_fim_ou_outro_erro_aparece():
    passo, n = _falha(99, "database is locked")
    with pytest.raises(sqlite3.OperationalError):
        F._insistir(Con(), passo, vezes=3, pausa_s=0)
    assert len(n) == 3
    passo, n = _falha(99, "no such table: x")
    with pytest.raises(sqlite3.OperationalError):
        F._insistir(Con(), passo, pausa_s=0)
    assert len(n) == 1
