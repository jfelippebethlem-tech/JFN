# -*- coding: utf-8 -*-
"""O WSL desliga a distro 15 s depois do último wsl.exe: o supervisor tem de voltar antes disso (22/12/2026)."""
import re
from pathlib import Path

BOOT = Path(__file__).resolve().parents[1] / "deploy/itcampo/fluxo/jfn_fluxo_boot.ps1"


def test_supervisor_religa_antes_de_a_distro_ser_desligada():
    laco = BOOT.read_text(encoding="utf-8-sig").split("supervisor saiu")[1]
    esperas = [int(x) for x in re.findall(r"^\s*Start-Sleep -Seconds (\d+)", laco, re.M)]
    assert esperas and max(esperas) <= 10


LACO = BOOT.with_name("supervisor_laco.sh")


def test_laco_mora_no_linux_e_o_wsl_exe_nunca_e_solto():
    """Religar pelo Windows custava 3 a 8 min de nó parado por publicação e derrubava a distro (22/12/2026, 16h51)."""
    assert "-e bash -l deploy/itcampo/fluxo/supervisor_laco.sh" in BOOT.read_text(encoding="utf-8-sig")
    laco = LACO.read_text(encoding="utf-8")
    assert re.search(r'while \[ ! -e "\$PAUSA" \]', laco) and re.search(r"^\s*sleep 3$", laco, re.M)
    assert "flock 9" in laco and laco.count("9>&-") == 2                 # trava sem vazar para os filhos


def test_log_do_supervisor_nao_passa_pelo_cano_do_windows():
    """Cano cheio congela o supervisor na escrita do log: nó sem batimento 14h46–15h de 22/12/2026."""
    assert re.search(r'supervisor --no itcampo\n\s*\) 9>&- </dev/null >>"\$L" 2>&1', LACO.read_text(encoding="utf-8"))
