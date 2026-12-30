"""29/12/2026: três rotinas pediam a réplica inteira, cada uma fazendo a VM-1 reler 15 GB. Roda o script com ssh, rsync e
sqlite3_rsync falsos, que só anotam a chamada."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy/itcampo/replica/replica_sync.sh"


def _casa(tmp_path):
    for d in ("bin", "origem"):
        (tmp_path / d).mkdir()
    falsos = {
        "bin/sqlite3_rsync": 'echo "$2" | sed "s|.*/||" >> "$HOME/copias"; [ -e "$HOME/falha" ] && exit 1; echo x > "$2"\n',
        "bin/ssh": 'case "$*" in *stat*) grep -o "[a-z_]*\\.db$" <<< "$*" | xargs -I{} cat "$HOME/origem/{}" ;; *) echo proc1 ;; esac\n',
        "bin/rsync": "exit 0\n",
    }
    for nome, corpo in falsos.items():
        (tmp_path / nome).write_text("#!/bin/bash\n" + corpo)
        (tmp_path / nome).chmod(0o755)
    (tmp_path / "origem/compliance.db").write_text("100 1")
    (tmp_path / "origem/receita_estab.db").write_text("50 1")
    return tmp_path


def _sync(casa, vale="0"):
    env = {"HOME": str(casa), "PATH": f"{casa}/bin:/usr/bin:/bin", "JFN_REPLICA_VALE_S": vale}
    r = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    copias = (casa / "copias").read_text().split() if (casa / "copias").exists() else []
    (casa / "copias").unlink(missing_ok=True)
    return r.returncode, copias, r.stdout


def test_banco_que_nao_mudou_nao_e_relido(tmp_path):
    casa = _casa(tmp_path)
    assert _sync(casa)[:2] == (0, ["compliance.db", "receita_estab.db"])
    (casa / "origem/compliance.db").write_text("100 2")
    assert _sync(casa)[:2] == (0, ["compliance.db"])


def test_copia_boa_recente_vale_para_a_proxima_rotina_e_a_que_falhou_nao(tmp_path):
    casa = _casa(tmp_path)
    (casa / "falha").write_text("")
    assert _sync(casa, "3600")[0] == 1
    (casa / "falha").unlink()
    assert _sync(casa, "3600")[:2] == (0, ["compliance.db", "receita_estab.db"])
    rc, copias, saida = _sync(casa, "3600")
    assert (rc, copias) == (0, []) and "sync_recente" in saida
    os.utime(casa / "jfn-replica/ultimo_sync.json", (1, 1))
    (casa / "origem/compliance.db").write_text("100 3")
    assert _sync(casa, "3600")[1] == ["compliance.db"]


def test_wal_pendente_na_origem_obriga_a_copiar(tmp_path):
    casa = _casa(tmp_path)
    _sync(casa)
    (casa / "origem/receita_estab.db").unlink()           # o stat remoto não devolve nada quando há WAL
    assert "receita_estab.db" in _sync(casa)[1]
