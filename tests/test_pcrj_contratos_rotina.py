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
    for ano in range(date.today().year - 4, date.today().year + 1):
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


def test_lista_de_ano_anterior_tambem_e_relida(tmp_path):
    """28/12/2026: a de 2025 estava em 13/09, e o «pago» de 1.982 contratos, congelado."""
    casa, ano = _casa(tmp_path, 1), date.today().year - 1
    os.utime(casa / f"data/contasrio/contratos_{ano}.csv", (time.time() - 60 * 86400,) * 2)
    _rodar(casa)
    assert f"contasrio_export.py --anos {ano}\n" in (tmp_path / "chamadas.txt").read_text()


def test_erro_do_servidor_so_e_definitivo_na_segunda_vez(monkeypatch):
    """27/12/2026: 62 de 66 anexos deram HTTP 500 numa noite e o contrato saía da fila para sempre."""
    import sqlite3
    monkeypatch.syspath_prepend(str(REPO / "deploy/vm2"))
    import ccon_anexos as C
    con = sqlite3.connect(":memory:")
    con.executescript(C.DDL)
    r = {"anexos": [{"id": 7, "erro": "HttpDefinitivo: fetch HTTP 500"}, {"id": 8, "erro": None}], "erro": None}
    situacao = lambda: con.execute("SELECT erro FROM ccon_contrato WHERE contrato = '1'").fetchone()[0]
    C.gravar(con, "1", r)
    assert "1a tentativa" in situacao()          # erro preenchido = volta à fila
    C.gravar(con, "1", r)
    assert situacao() is None
