"""01/01/2027: a suíte da VM-2 achava falha nova, escrevia «REGRESSÃO» num log que ninguém lia e saía «feita» (40 falhas acumuladas)."""
import re
import subprocess
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]


def _sem_log():
    r = yaml.safe_load((RAIZ / "config/fluxo.yaml").read_text(encoding="utf-8"))["rotinas"]["vm2_suite"]
    return r["efeito"]["log_sem"]


def test_regressao_reprova_o_efeito_da_rotina():
    assert re.search(_sem_log(), "[2027-01-01 13:52:40] [vm2_suite] REGRESSÃO — falha NOVA (não está na base de ambiente)")
    assert re.search(_sem_log(), "Traceback (most recent call last):")
    assert not re.search(_sem_log(), "[vm2_suite] delta zero — nenhuma falha nova")


def test_ceder_a_vez_repete_o_veredito_da_ultima_rodada(tmp_path):
    """A 2ª tentativa encontra a máquina ocupada: sem isto ela adiava e a falha sumia da vista."""
    (tmp_path / "tools").mkdir()
    (tmp_path / "data").mkdir()
    texto = (RAIZ / "tools/vm2_suite.sh").read_text(encoding="utf-8")
    texto = texto.replace("$(awk '{print int($1)}' /proc/loadavg)", "9").replace(
        "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)", "9")
    (tmp_path / "tools/vm2_suite.sh").write_text(texto, encoding="utf-8")

    def rodar():
        return subprocess.run(["bash", str(tmp_path / "tools/vm2_suite.sh")], capture_output=True, text=True, timeout=60)
    feita = tmp_path / "data/vm2_suite_feita.log"
    feita.write_text("regressao\n")
    r = rodar()
    assert r.returncode == 0 and re.search(_sem_log(), r.stdout)
    feita.write_text("zero\n")
    r = rodar()
    assert r.returncode == 75 and not re.search(_sem_log(), r.stdout)
