# -*- coding: utf-8 -*-
"""Freio de carga das leituras grandes na VM-1 (2 vCPU): espera enquanto a carga ou a memória não deixam."""
from __future__ import annotations

import subprocess
import time


def _medir() -> tuple[float, int]:
    livre = subprocess.run(["free", "-m"], capture_output=True, text=True).stdout.splitlines()[1].split()[6]
    with open("/proc/loadavg") as f:
        return float(f.read().split()[0]), int(livre)


def esperar_folga(rotulo: str, carga_max: float = 4, livre_min_mb: int = 800, pausa_s: float = 20) -> None:
    """Sem medida (outro sistema) segue sem freio e DIZ: três das quatro cópias que isto substitui calavam a falha."""
    try:
        carga, livre = _medir()
        while carga >= carga_max or livre < livre_min_mb:
            print(f"[{rotulo}] pausa: load={carga:.1f} free={livre}MB", flush=True)
            time.sleep(pausa_s)
            carga, livre = _medir()
    except (OSError, ValueError, IndexError) as exc:
        print(f"[{rotulo}] guarda-recursos indisponível: {exc}", flush=True)
