# -*- coding: utf-8 -*-
"""Destino que não abre conexão é tentado uma vez, e não uma vez por arquivo (25/12/2026, it-campo desligado)."""
import subprocess

import pytest

from compliance_agent import armazenamento as A


@pytest.fixture
def rc(monkeypatch):
    r, idas = A.Rclone(orcamento=None), []

    def executar(args, timeout=None):
        idas.append(args)
        return subprocess.CompletedProcess(args, r.rc, "", r.err)
    monkeypatch.setattr(r, "_executar", executar)
    r.idas, r.rc, r.err = idas, 1, "NewFs: couldn't initialise SFTP: error receiving version packet from server: unexpected EOF"
    return r


def test_maquina_desligada_e_tentada_uma_vez_por_janela(rc, monkeypatch):
    for k in range(5):
        assert rc._run(["lsjson", f"hd2:frio/{k}.tar"]).returncode == 1
    assert len(rc.idas) == 1
    rc._run(["lsjson", "gdrive:frio/x.tar"])                 # os outros destinos seguem sendo tentados
    assert len(rc.idas) == 2
    agora = A.time.monotonic()
    monkeypatch.setattr(A.time, "monotonic", lambda: agora + A.QUEDA_VALE_S + 1)
    rc.rc, rc.err = 0, ""
    assert rc._run(["lsjson", "hd2:frio/9.tar"]).returncode == 0


@pytest.mark.parametrize("err", ["directory not found", "Error 403: User rate limit exceeded", "cap exceeded", "timeout"])
def test_outro_erro_nao_marca_queda(rc, err):
    rc.err = err
    rc._run(["lsjson", "hd2:frio/a"]), rc._run(["lsjson", "hd2:frio/b"])
    assert len(rc.idas) == 2


def test_copia_entre_dois_destinos_nao_acusa_o_errado(rc):
    rc._run(["copyto", "gdrive:a", "hd2:a"])                 # não se sabe qual dos dois caiu
    assert not rc.quedas


def test_sonda_que_estoura_o_tempo_conta_como_queda(rc):
    """Desligado na Tailscale não recusa: cala. Cada consulta esperava 5 min de novo e a limpeza da VM-2 não andava."""
    rc.rc, rc.err = 124, "timeout"
    assert not rc.acessivel("hd2:frio") and not rc.acessivel("hd2:frio")
    assert len(rc.idas) == 1
    assert rc.idas[0][rc.idas[0].index("--retries") + 1] == "1"


def test_nuvem_mantem_as_tentativas_na_sonda():
    assert A._flags_sonda("gdrive") == [] and "--contimeout" in A._flags_sonda("hd2")
