"""28/12/2026: a corrente do texto gastava 27% do tempo abrindo conexão. Nos trabalhadores dela, `close()` guarda a conexão."""
from __future__ import annotations

import pytest

from compliance_agent.aplicacao.estagios import arvore as A
from tests.fluxo_pg import DSN, precisa_pg


@pytest.fixture
def reserva(monkeypatch):
    monkeypatch.setattr(A, "_reserva", {})
    yield A._reserva
    for livres in A._reserva.values():
        for c in livres:
            c.fechar()


def _pid(con) -> int:
    return con.execute("SELECT pg_backend_pid()").fetchone()[0]


@precisa_pg
def test_fora_da_corrente_close_fecha():
    con = A.conectar(DSN, "public")
    con.close()
    assert con.closed


@precisa_pg
def test_a_proxima_abertura_usa_a_mesma_com_o_esquema_certo_e_sem_trava(reserva):
    con = A.conectar(DSN, "public")
    pid = _pid(con)
    con.execute("SELECT pg_advisory_lock(728001)")
    con.execute("SET search_path TO pg_catalog")
    con.close()
    con.close()                                                    # fechar duas vezes não a guarda duas vezes
    de_novo, outra = A.conectar(DSN, "public"), A.conectar(DSN, "public")
    assert _pid(de_novo) == pid and _pid(outra) != pid
    assert de_novo.execute("SHOW search_path").fetchone()[0].strip('"') == "public"
    assert outra.execute("SELECT pg_try_advisory_lock(728001)").fetchone()[0] is True
    de_novo.close()
    outra.close()


@precisa_pg
def test_conexao_morta_ou_no_meio_de_transacao_nao_volta(reserva):
    con = A.conectar(DSN, "public")
    pid = _pid(con)
    con.close()
    con.fechar()                                                   # caiu enquanto estava guardada
    nova = A.conectar(DSN, "public")
    assert _pid(nova) != pid
    nova.execute("BEGIN")
    nova.close()
    assert nova.closed
