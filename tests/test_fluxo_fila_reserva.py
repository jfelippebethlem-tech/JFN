"""Reserva do motor de fluxo sem PG: a ordem do que a transação executa (15/12/2026)."""
import contextlib

from compliance_agent.fluxo import fila as F


def test_reserva_desliga_o_jit_antes_da_trava():
    """Com a fila de 138 mil o PG compilava (JIT) a consulta da reserva a cada chamada — 490 de 696 ms, com a trava
    global presa (as 4 máquinas reservavam ~1 job a cada 10 s no total). A reserva desliga o JIT só na própria
    transação, antes de pegar a trava."""
    feitos = []

    class Con:
        def transaction(self):
            feitos.append("BEGIN")
            return contextlib.nullcontext()

        def execute(self, sql, params=None):
            feitos.append(sql.strip().split("\n")[0][:40])
            return type("R", (), {"fetchone": staticmethod(lambda: None), "fetchall": staticmethod(list)})()

    assert F.reservar(Con(), "vm1", {"cpu_leve": 1}) is None
    assert feitos[:3] == ["BEGIN", "SET LOCAL jit = off", "SELECT pg_advisory_xact_lock(%s)"]
    assert F.reservar(Con(), "vm1", {}) is None and feitos.count("BEGIN") == 1      # sem vaga: nem abre transação
