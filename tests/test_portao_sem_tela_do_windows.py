"""29/12/2026: com DISPLAY do WSLg o Chromium sem janela trava ao criar a página; 1 teste levava 90 a 166 arquivos para a VM do banco."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def test_portao_e_motor_do_itcampo_soltam_a_tela_antes_de_rodar():
    no = (RAIZ / "tools/portao_no.sh").read_text(encoding="utf-8")
    assert no.index("unset DISPLAY WAYLAND_DISPLAY") < no.index("-m pytest")
    laco = (RAIZ / "deploy/itcampo/fluxo/supervisor_laco.sh").read_text(encoding="utf-8")
    assert laco.index("DISPLAY WAYLAND_DISPLAY") < laco.index("fluxo supervisor --no itcampo")
