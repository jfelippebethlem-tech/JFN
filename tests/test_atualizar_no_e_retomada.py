"""29/12/2026: o kernel nunca entrava (`apt-get upgrade` segura pacote que pede pacote novo) e sessão do Claude no tmux
não voltava depois de um reinício."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
ID = "11111111-2222-3333-4444-555555555555"


def _exe(pasta: Path, nome: str, corpo: str) -> None:
    (pasta / nome).write_text("#!/bin/bash\n" + corpo)
    (pasta / nome).chmod(0o755)


@pytest.mark.parametrize("modo,atualiza", [("--simular", True), ("--so-reinicio", False)])
def test_atualizacao_instala_pacote_novo_e_so_reinicio_nao_atualiza(tmp_path, modo, atualiza):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _exe(bin_, "apt", "echo 'Listing...'; echo linux-oracle/noble 2 arm64\n")
    _exe(bin_, "apt-get", "exit 0\n")
    _exe(bin_, "sudo", "exit 0\n")
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(tmp_path), "JFN_USUARIO_NO": "ninguem"}
    r = subprocess.run(["bash", str(TOOLS / "atualizar_no.sh"), "itcampo", modo], env=env, capture_output=True, text=True)
    assert ("upgrade --with-new-pkgs" in r.stderr) is atualiza
    assert "dist-upgrade" not in r.stderr and "atualizar_no: {" in r.stdout


@pytest.fixture
def maquina(tmp_path):
    """HOME falso com uma sessão interativa viva (um `bash` chamado claude) num tmux falso."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    shutil.copy("/bin/bash", bin_ / "claude")          # não o `sleep`: no Ubuntu novo ele é um programa só, que recusa outro nome
    proc = subprocess.Popen([str(bin_ / "claude"), "-c", "read -t 60 < <(sleep 60); :"])
    (tmp_path / ".claude/sessions").mkdir(parents=True)
    (tmp_path / f".claude/sessions/{proc.pid}.json").write_text(json.dumps(
        {"pid": proc.pid, "sessionId": ID, "cwd": str(tmp_path), "kind": "interactive", "entrypoint": "cli",
         "status": "idle"}))
    _exe(bin_, "tmux", f'''echo "$@" >> "{tmp_path}/tmux.log"
case "$1" in
  list-panes) echo "{proc.pid} %1" ;;
  display-message) case "$*" in *window_activity*) cat "{tmp_path}/atividade" ;; *) echo trabalho ;; esac ;;
  has-session|list-sessions) exit 1 ;;
esac
''')
    _exe(bin_, "systemd-run", 'while [[ "$1" == --* ]]; do shift; done; exec "$@"\n')
    (tmp_path / "atividade").write_text("0")

    def rodar(*args, boot="antes"):
        env = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(tmp_path), "JFN_BOOT_ID": boot, "JFN_ESPERA_RETOMADA": "0", "JFN_ESPERA_CONFIANCA": "0"}
        return subprocess.run(["bash", str(TOOLS / "claude_atualizar_sessoes.sh"), *args], env=env,
                              capture_output=True, text=True)

    yield tmp_path, rodar
    proc.kill()
    proc.wait()


def test_registra_antes_e_reabre_so_depois_do_boot(maquina):
    casa, rodar = maquina
    assert rodar("--registrar").returncode == 0
    reg = casa / ".claude/.jfn_sessoes_reinicio.json"
    assert json.loads(reg.read_text())["sessoes"][0]["id"] == ID
    rodar("--retomar")                                    # mesmo boot: não reabre nem perde o registro
    assert reg.exists() and "new-session" not in (casa / "tmux.log").read_text()
    rodar("--retomar", boot="depois")
    log = (casa / "tmux.log").read_text()
    assert f"new-session -d -s trabalho -c {casa}" in log and f"--resume {ID}" in log
    assert not reg.exists()


def test_sessao_reaberta_acha_os_programas_do_usuario_e_a_pergunta_fora_da_pasta_pessoal_espera_o_dono(maquina):
    """29/12/2026: reaberta pelo motor, a sessão não achava `uv` nem `gitnexus` e parou em «Trust this folder?»."""
    casa, rodar = maquina
    assert rodar("--registrar").returncode == 0
    reg = casa / ".claude/.jfn_sessoes_reinicio.json"
    (casa / "projeto").mkdir()
    reg.write_text(reg.read_text().replace(f'"cwd": "{casa}"', f'"cwd": "{casa}/projeto"'))
    falso = casa / "bin/tmux" if (casa / "bin/tmux").exists() else next(casa.rglob("tmux"))
    falso.write_text(falso.read_text().replace("esac\n", '  capture-pane) echo " Trust this folder?" ;;\nesac\n')
                     if "capture-pane" not in falso.read_text() else falso.read_text())
    r = rodar("--retomar", boot="depois")
    log = (casa / "tmux.log").read_text()
    assert f"env PATH='{casa}/.local/bin:{casa}/.npm-global/bin:" in log
    assert "send-keys" not in log and "pergunta_de_confianca_na_tela" in r.stdout


def test_pergunta_de_confianca_na_pasta_pessoal_e_respondida_so_com_o_cursor_no_sim(maquina):
    """Dono, 29/12/2026: «1 sim». A tela falsa só mostra o cursor no «Yes» depois do Down e some depois do Enter."""
    casa, rodar = maquina
    assert rodar("--registrar").returncode == 0
    falso = casa / "bin/tmux" if (casa / "bin/tmux").exists() else next(casa.rglob("tmux"))
    tela = ('  capture-pane) if grep -q " Enter" "$HOME/tmux.log"; then echo pronto; elif grep -q " Down" "$HOME/tmux.log"; then '
            'echo " Trust this folder?"; echo " ❯ Yes, I trust this folder"; else echo " Trust this folder?"; echo " ❯ No, exit"; fi ;;\nesac\n')
    falso.write_text(falso.read_text().replace("esac\n", tela))
    r = rodar("--retomar", boot="depois")
    teclas = [x for x in (casa / "tmux.log").read_text().splitlines() if "send-keys" in x]
    assert teclas[0].endswith("Down") and teclas[1].endswith("Enter") and "pergunta_de_confianca" not in r.stdout


def test_sessao_em_uso_recusa_o_registro(maquina):
    casa, rodar = maquina
    (casa / "atividade").write_text("9999999999")
    r = rodar("--registrar")
    assert r.returncode == 1 and "ativa_ha_" in r.stdout
    assert not (casa / ".claude/.jfn_sessoes_reinicio.json").exists()


@pytest.mark.parametrize("comando,ocupada", [("sleep 30; : playwright-mcp", False), ("sleep 30; : coleta", True)])
def test_servidor_mcp_nao_conta_como_tarefa(tmp_path, comando, ocupada):
    """Função isolada: o `sh -c playwright-mcp` de toda sessão contava como tarefa em 2º plano."""
    funcoes = "".join(x for x in (TOOLS / "claude_atualizar_sessoes.sh").read_text().splitlines(True)
                      if x.startswith(("cmd_de()", "descendentes()", "tem_tarefa()")))
    pai = subprocess.Popen(["bash", "-c", f"sh -c '{comando}'; true"])
    try:
        time.sleep(0.5)
        r = subprocess.run(["bash", "-c", funcoes + f"tem_tarefa {pai.pid}"])
        assert (r.returncode == 0) is ocupada
    finally:
        subprocess.run(["pkill", "-P", str(pai.pid)])
        pai.kill()
        pai.wait()
