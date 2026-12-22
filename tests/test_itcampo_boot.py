# -*- coding: utf-8 -*-
"""O WSL desliga a distro 15 s depois do último wsl.exe: o supervisor tem de voltar antes disso (22/12/2026)."""
import re
from pathlib import Path

BOOT = Path(__file__).resolve().parents[1] / "deploy/itcampo/fluxo/jfn_fluxo_boot.ps1"


def test_supervisor_religa_antes_de_a_distro_ser_desligada():
    laco = BOOT.read_text(encoding="utf-8-sig").split("supervisor saiu")[1]
    esperas = [int(x) for x in re.findall(r"^\s*Start-Sleep -Seconds (\d+)", laco, re.M)]
    assert esperas and max(esperas) <= 10
