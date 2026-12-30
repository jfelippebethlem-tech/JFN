"""13/12/2026: a atualização semanal, represada 8 h pela agenda travada, reiniciou a VM-1 às 07h32 com as sessões do
Claude Code do dono abertas. O reinício só sai de madrugada e sem conversa ativa."""
import os
import subprocess
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "reinicio_seguro.sh"


def _decide(tmp_path, hora, marca=True, conversa_ha_s=None, pendente_ha_dias=0, registro="true", args=(),
            nao_cortar="processo-que-nao-existe-[x]"):
    m = tmp_path / "reboot-required"
    if marca:
        m.write_text("")
        t0 = time.time() - pendente_ha_dias * 86400
        os.utime(m, (t0, t0))
    proj = tmp_path / "projects" / "p"
    proj.mkdir(parents=True, exist_ok=True)
    if conversa_ha_s is not None:
        f = proj / "s.jsonl"
        f.write_text("{}")
        t = time.time() - conversa_ha_s
        os.utime(f, (t, t))
    env = dict(os.environ, JFN_MARCA_REINICIO=str(m), JFN_HORA=hora, JFN_PROJETOS_CLAUDE=str(tmp_path / "projects"),
               JFN_PENDENTE_DESDE=str(tmp_path / "desde"), JFN_BOOT=str(tmp_path / "boot"), JFN_REGISTRAR=registro, JFN_NAO_CORTAR=nao_cortar)
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_sem_marca_do_kernel_nao_reinicia(tmp_path):
    assert _decide(tmp_path, "04", marca=False) == "nao_precisa"


def test_fora_da_madrugada_adia(tmp_path):
    assert _decide(tmp_path, "07") == "adiado_fora_da_janela"
    assert _decide(tmp_path, "08") == "adiado_fora_da_janela"      # hora com zero à esquerda não vira octal inválido


def test_sessao_ativa_adia_mesmo_na_janela(tmp_path):
    assert _decide(tmp_path, "04", conversa_ha_s=300) == "adiado_sessao_ativa"


def test_madrugada_sem_sessao_ativa_reinicia(tmp_path):
    assert _decide(tmp_path, "04", conversa_ha_s=7200) == "agendado_+2min"


def test_pendente_ha_mais_de_14_dias_nao_adia_por_conversa_gravada(tmp_path):
    assert _decide(tmp_path, "04", conversa_ha_s=60, pendente_ha_dias=15) == "agendado_+2min"


def test_sessao_que_nao_da_para_reabrir_adia_sempre(tmp_path):
    assert _decide(tmp_path, "04", pendente_ha_dias=40, registro="false") == "adiado_sessao_em_uso"


def test_sessao_ocupada_so_e_registrada_a_forca_depois_de_14_dias(tmp_path):
    ocupada = f"bash {tmp_path}/r.sh"
    (tmp_path / "r.sh").write_text('case "$*" in *--mesmo-ocupadas*) exit 0;; esac; exit 1\n')
    assert _decide(tmp_path, "04", pendente_ha_dias=2, registro=ocupada) == "adiado_sessao_em_uso"
    (tmp_path / "desde").unlink()
    assert _decide(tmp_path, "04", pendente_ha_dias=15, registro=ocupada) == "agendado_+2min"


def test_desde_quando_nao_zera_quando_a_marca_e_regravada(tmp_path):
    assert _decide(tmp_path, "12", pendente_ha_dias=20, args=("--marcar",)) == "pendente"
    assert _decide(tmp_path, "04", conversa_ha_s=60, pendente_ha_dias=0) == "agendado_+2min"


def test_janela_usa_a_hora_de_brasilia_mesmo_na_maquina_em_utc(tmp_path):
    """27/12/2026: a VM-2 (UTC) rodou às 04h30 de Brasília, leu 07h e adiou."""
    falso = tmp_path / "bin" / "date"
    falso.parent.mkdir()
    falso.write_text('#!/bin/sh\n[ "$1" = +%H ] && { [ "$TZ" = America/Sao_Paulo ] && echo 04 || echo 07; exit; }\nexec /bin/date "$@"\n')
    falso.chmod(0o755)
    (tmp_path / "m").write_text("")
    env = {"PATH": f"{falso.parent}:/usr/bin:/bin", "HOME": str(tmp_path), "TZ": "UTC", "JFN_REGISTRAR": "true",
           "JFN_NAO_CORTAR": "processo-que-nao-existe-[x]",
           "JFN_MARCA_REINICIO": str(tmp_path / "m")}
    r = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=True)
    assert r.stdout.strip() == "agendado_+2min"


def test_coleta_do_siafe_ou_copia_do_banco_em_curso_adia(tmp_path):
    p = subprocess.Popen(["bash", "-c", "exec -a coleta_de_teste_9317 sleep 30"])
    try:
        time.sleep(0.3)
        assert _decide(tmp_path, "04", nao_cortar="coleta_de_teste_931[7]") == "adiado_coleta_ou_copia"
    finally:
        p.kill()
        p.wait()
    assert _decide(tmp_path, "04", nao_cortar="coleta_de_teste_931[7]") == "agendado_+2min"
