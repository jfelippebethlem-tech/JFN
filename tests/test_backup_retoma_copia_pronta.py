"""O backup interrompido depois da cópia pronta segue dela, em vez de recomeçar (23/12/2026: a cópia das 11h12 estava íntegra e
tudo voltou ao zero às 12h01; a do it-campo venceu e a conferência do OCR parou). O trecho REAL do script roda numa pasta
descartável, com um `$PY` que só anota que foi chamado."""
import gzip
import os
import re
import subprocess
from pathlib import Path

SH = Path(__file__).resolve().parents[1] / "tools" / "backup_compliance.sh"


def _roda(tmp_path, preparar):
    trecho = re.search(r"^PRONTA=.*?^fi$", SH.read_text(encoding="utf-8"), re.S | re.M)[0]
    (tmp_path / "data" / "backups").mkdir(parents=True)
    preparar(tmp_path / "data" / "backups")
    py = tmp_path / "py"
    py.write_text('#!/bin/bash\necho COPIOU\n')
    py.chmod(0o755)
    r = subprocess.run(["bash", "-c", f'PY={py}; DB=x; TS=20261223-120154; ARQ="$PWD/data/backups/compliance-$TS.db.gz"\n{trecho}\n'
                        'echo "ARQ=$(basename $ARQ) TS=$TS"'], cwd=tmp_path, capture_output=True, text=True, check=True)
    return r.stdout


def test_segue_da_copia_integra_de_hoje(tmp_path):
    out = _roda(tmp_path, lambda d: (d / "compliance-20261223-101923.db.gz").write_bytes(gzip.compress(b"base" * 999)))
    assert "COPIOU" not in out and "ARQ=compliance-20261223-101923.db.gz TS=20261223-101923" in out


def test_copia_truncada_velha_ou_ausente_recomeca(tmp_path):
    inteiro = gzip.compress(os.urandom(5000))
    casos = {"truncada": lambda d: (d / "compliance-20261223-101923.db.gz").write_bytes(inteiro[:2000]),
             "ausente": lambda d: None}

    def velha(d):
        f = d / "compliance-20261222-101923.db.gz"
        f.write_bytes(inteiro)
        os.utime(f, (1, 1))
    for nome, prep in {**casos, "velha": velha}.items():
        out = _roda(tmp_path / nome, prep)
        assert "COPIOU" in out and "TS=20261223-120154" in out, nome


def test_copia_ja_cifrada_vai_direto_ao_envio(tmp_path):
    """25/12/2026: a conferência no HD2 demorou, a rotina repetiu e refez 1 h de retrato com o arquivo cifrado ali do lado."""
    trecho = re.search(r"^CIFRADA=.*?^else$", SH.read_text(encoding="utf-8"), re.S | re.M)[0]
    d = tmp_path / "data" / "backups"
    d.mkdir(parents=True)
    fim = '\necho REFAZ\nfi\necho "ARQ=$(basename "$ARQ") TS=$TS"'
    roda = lambda: subprocess.run(["bash", "-c", "ARQ=novo; TS=novo\n" + trecho + fim], cwd=tmp_path, capture_output=True, text=True, check=True).stdout  # noqa: E731
    assert "REFAZ" in roda()
    f = d / "compliance-20261225-065036.db.gz.age"
    f.write_bytes(b"x")
    out = roda()
    assert "REFAZ" not in out and "ARQ=compliance-20261225-065036.db.gz.age TS=20261225-065036" in out
    os.utime(f, (1, 1))
    assert "REFAZ" in roda()
