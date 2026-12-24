# -*- coding: utf-8 -*-
"""24/12/2026: 6 capturas repetiam 5 vezes «Unidade atual não possui acesso ao processo restrito» até a quarentena; 4 dos 6
processos estavam públicos. A captura reabre a árvore (que desvia para a pública) e espera, sem gastar a tentativa."""
from datetime import datetime, timedelta, timezone

import pytest

from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — esquema temporário do fluxo
from tests.sei_falso import SEIFalso, arvore_falsa
from tests.test_captura_falhas_caladas import PROC, _e2, _e3
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura


class _FicouRestrito(SEIFalso):
    def capturar(self, processo, guardados, raiz):
        raise A.FicouRestrito("sei_integra_completa rc=4: RESTRITO: SEI diz 'Unidade atual não possui acesso'")


@pytest.fixture()
def capturar(con, pg, monkeypatch, tmp_path, esquema_tmp):  # noqa: F811
    _, nome = pg
    monkeypatch.setattr(A, "obter_navegador", lambda: _FicouRestrito(arvore_falsa(3)))
    _e2(nome, 1)
    ligar = fila.conectar
    monkeypatch.setattr(fila, "conectar", lambda *a, **k: ligar(DSN, esquema_tmp))
    return lambda: _e3(nome, 1, tmp_path)


def _arvore(con, estado, erro=None, ha="3 hours"):  # noqa: F811
    con.execute("DELETE FROM jobs")
    fila.enfileirar(con, "arvore", f"arvore:{PROC}", {"processo": PROC})
    con.execute("UPDATE jobs SET estado = %s, erro_resumo = %s, concluido_em = now() - %s::interval", (estado, erro, ha))


@precisa_pg
def test_ficou_restrito_reabre_a_arvore_e_espera(con, capturar):  # noqa: F811
    _arvore(con, "feito")
    with pytest.raises(fila.Adiado, match="restrito") as e:
        capturar()
    assert e.value.reabre_em - datetime.now(timezone.utc) < timedelta(hours=2)
    assert con.execute("SELECT estado, payload->>'origem' FROM jobs").fetchall() == [("fila", "ficou_restrito")]


@precisa_pg
def test_arvore_acabou_de_ser_relida_e_segue_restrito_gasta_tentativa(con, capturar):  # noqa: F811
    """Senão árvore e captura se reabririam uma à outra para sempre."""
    _arvore(con, "feito", ha="10 minutes")
    with pytest.raises(A.FicouRestrito):
        capturar()
    assert con.execute("SELECT estado FROM jobs").fetchone()[0] == "feito"


@precisa_pg
def test_nem_a_publica_mostra_espera_longa(con, capturar):  # noqa: F811
    _arvore(con, "quarentena", "[fora_de_alcance] SEI respondeu RESTRITO")
    with pytest.raises(fila.Adiado, match="fora de alcance") as e:
        capturar()
    assert e.value.reabre_em - datetime.now(timezone.utc) > timedelta(days=6)


def test_o_navegador_reconhece_o_aviso_do_sei(monkeypatch, tmp_path):
    import subprocess
    aviso = ("SEM ÁRVORE (processo não abriu) — RESTRITO: SEI diz 'Unidade atual não possui acesso ao processo restrito SEI-X' — "
             "via='x'\n")
    monkeypatch.setattr("compliance_agent.captura_delta.GUARDADOS_DIR", tmp_path)

    def saida(rc, out):
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, rc, out, "x" * 500))
        with pytest.raises(RuntimeError) as e:
            A.NavegadorSEI().capturar(PROC, {}, tmp_path)
        return e.value
    assert isinstance(saida(4, aviso), A.FicouRestrito)
    assert not isinstance(saida(4, "SEM ÁRVORE (processo não abriu) — via='x'"), A.FicouRestrito)
    assert not isinstance(saida(3, aviso), A.FicouRestrito)
