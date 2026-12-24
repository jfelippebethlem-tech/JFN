# -*- coding: utf-8 -*-
"""24/12/2026: o diretório data/.lock_360 ficou de uma rodada morta em 29/11 e o sweep_360 «pulou» 25 dias com rc 0, dado
por concluído; o sweep_avaliacao_total, que olha a mesma trava, foi adiado junto. flock morre com o processo; pular é 75."""
from __future__ import annotations

import fcntl
import os
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _rodar(tmp_path, nome):
    (tmp_path / "data").mkdir(exist_ok=True)
    py = tmp_path / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text('#!/bin/sh\necho "$@" >> data/chamadas\n', encoding="utf-8")
    py.chmod(0o755)
    s = tmp_path / nome
    s.write_text((TOOLS / nome).read_text(encoding="utf-8").replace("/home/ubuntu/JFN", str(tmp_path)), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("JFN_")}
    return subprocess.run(["bash", str(s)], cwd=tmp_path, env=env, timeout=60, stdin=subprocess.DEVNULL).returncode


@pytest.mark.parametrize("nome", ["sweep_360.sh", "sweep_avaliacao_total.sh"])
def test_trava_de_rodada_morta_nao_para_a_rotina(tmp_path, nome):
    (tmp_path / "data" / ".lock_360").mkdir(parents=True)
    (tmp_path / "data" / ".lock_avaliacao").mkdir()
    assert _rodar(tmp_path, nome) == 0 and (tmp_path / "data" / "chamadas").exists()


@pytest.mark.parametrize("nome,trava", [("sweep_360.sh", "sweep_360.lock"), ("sweep_avaliacao_total.sh", "sweep_avaliacao.lock"),
                                        ("sweep_avaliacao_total.sh", "sweep_360.lock")])
def test_rodada_viva_adia_com_75(tmp_path, nome, trava):
    (tmp_path / "data").mkdir()
    with open(tmp_path / "data" / f".{trava}", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert _rodar(tmp_path, nome) == 75 and not (tmp_path / "data" / "chamadas").exists()


def test_o_juizo_com_ia_so_volta_com_ordem(tmp_path):
    """Destravar não pode religar sozinho o passo 2, parado há 25 dias: a cadeia dele começa no Gemini, que cobra."""
    assert _rodar(tmp_path, "sweep_360.sh") == 0
    assert "juízo com IA desligado" in (tmp_path / "data" / "sweep_360.log").read_text(encoding="utf-8")
    assert not (tmp_path / "data" / "sweep_360_llm.out").exists()
