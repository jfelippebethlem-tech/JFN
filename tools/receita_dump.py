# -*- coding: utf-8 -*-
"""Peças comuns de quem indexa os ZIPs da Receita (`empresas_dump_sweep`, `empresas_min_build`, `socios_dump_sweep`,
`socios_reverso_build`): eram quatro cópias até 25/12/2026."""
from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path


def conectar(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db), timeout=60)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=60000")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def zip_ok(zf: Path) -> bool:
    """O ZIP abre e lista? Falso também quando o `unzip` falta ou passa de 30 s."""
    try:
        return subprocess.run(["unzip", "-l", str(zf)], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
