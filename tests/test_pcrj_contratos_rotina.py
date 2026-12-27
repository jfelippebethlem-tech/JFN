"""A coleta de contratos da Prefeitura parou 33 dias sem ninguém saber: lista velha tem de reprovar a rodada."""
import os
import subprocess
import time
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _casa(tmp_path: Path, dias: int) -> Path:
    (tmp_path / "data/contasrio").mkdir(parents=True)
    (tmp_path / ".venv/bin").mkdir(parents=True)
    py = tmp_path / ".venv/bin/python"
    py.write_text('#!/bin/bash\necho "$@" >> chamadas.txt\n')
    py.chmod(0o755)
    for ano in (date.today().year, date.today().year - 1):
        for nome in ("contratos", "fiscais"):
            f = tmp_path / f"data/contasrio/{nome}_{ano}.csv"
            f.write_text("x")
            os.utime(f, (time.time() - dias * 86400,) * 2)
    return tmp_path


def _rodar(casa: Path):
    return subprocess.run(["bash", str(REPO / "deploy/vm2/pcrj_contratos.sh")], capture_output=True, text=True,
                          env={**os.environ, "PCRJ_CASA": str(casa)})


def test_lista_em_dia_baixa_so_os_anexos(tmp_path):
    r = _rodar(_casa(tmp_path, 1))
    assert r.returncode == 0 and "pcrj_contratos: concluído" in r.stdout
    assert (tmp_path / "chamadas.txt").read_text().split("\n")[0].startswith("ccon_anexos.py")


def test_lista_que_nao_se_renova_reprova(tmp_path):
    r = _rodar(_casa(tmp_path, 40))
    assert "contasrio_export.py" in (tmp_path / "chamadas.txt").read_text()
    assert r.returncode == 3 and "mais de 9 dias" in r.stdout and "concluído" not in r.stdout
