"""13/12/2026: a atualização semanal, represada 8 h pela agenda travada, reiniciou a VM-1 às 07h32 com as sessões do
Claude Code do dono abertas. O reinício só sai de madrugada e sem conversa ativa."""
import os
import subprocess
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "reinicio_seguro.sh"


def _decide(tmp_path, hora, marca=True, conversa_ha_s=None):
    m = tmp_path / "reboot-required"
    if marca:
        m.write_text("")
    proj = tmp_path / "projects" / "p"
    proj.mkdir(parents=True, exist_ok=True)
    if conversa_ha_s is not None:
        f = proj / "s.jsonl"
        f.write_text("{}")
        t = time.time() - conversa_ha_s
        os.utime(f, (t, t))
    env = dict(os.environ, JFN_MARCA_REINICIO=str(m), JFN_HORA=hora, JFN_PROJETOS_CLAUDE=str(tmp_path / "projects"))
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_sem_marca_do_kernel_nao_reinicia(tmp_path):
    assert _decide(tmp_path, "04", marca=False) == "nao_precisa"


def test_fora_da_madrugada_adia(tmp_path):
    assert _decide(tmp_path, "07") == "adiado_fora_da_janela"
    assert _decide(tmp_path, "08") == "adiado_fora_da_janela"      # hora com zero à esquerda não vira octal inválido


def test_sessao_ativa_adia_mesmo_na_janela(tmp_path):
    assert _decide(tmp_path, "04", conversa_ha_s=300) == "adiado_sessao_ativa"


def test_madrugada_sem_sessao_ativa_reinicia(tmp_path):
    assert _decide(tmp_path, "04", conversa_ha_s=7200) == "agendado_+2min"
