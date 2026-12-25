# -*- coding: utf-8 -*-
"""`--help` num coletor não pode começar a coleta completa (aconteceu em 25/12/2026)."""
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("modulo", ["pncp", "pncp_resultados"])
@pytest.mark.parametrize("opcao", ["--help", "--aditivo"])
def test_opcao_desconhecida_sai_sem_coletar(modulo, opcao):
    r = subprocess.run([sys.executable, "-m", f"compliance_agent.collectors.{modulo}", opcao], capture_output=True, text=True,
                       timeout=60, env={**os.environ, "PYTHONPATH": "."})
    assert r.returncode == 1 and "opção desconhecida" in r.stderr
