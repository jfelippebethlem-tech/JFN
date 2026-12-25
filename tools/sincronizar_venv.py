"""O ambiente Python do nó acompanha `requirements.lock` (24/12/2026). Até aqui nada o levava junto com o código: a VM-1 tinha
111 dos 162 pacotes atrasados, com o painel em cima.

Copia o ambiente (links físicos), instala a trava na CÓPIA com hashes, confere os imports e só então troca; o anterior fica em
`.venv.volta`. `--servico` + `--saude`: reinicia e exige resposta, ou o anterior volta. Já igual à trava = nada a fazer.

    python -m tools.sincronizar_venv [--servico jfn.service --saude http://127.0.0.1:8000/api/sistema/propagacao]
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CONFERE = ("import psycopg, yaml, pydantic, duckdb, pandas, numpy, fitz, anthropic, fastapi, lxml, openpyxl; "
           "import compliance_agent.fluxo.grafo, compliance_agent.fluxo.fila, compliance_agent.aplicacao.estagios.ocr, "
           "compliance_agent.aplicacao.estagios.periciar")
_VERSOES = ("import importlib.metadata as m, json, re; print(json.dumps({re.sub('[-_.]+', '-', d.metadata['Name']).lower(): "
            "d.version for d in m.distributions() if d.metadata['Name']}))")


def da_trava(lock: str) -> dict[str, str]:
    """{pacote: versão} que valem NESTA máquina (a trava é universal: traz também os de Windows e de navegador)."""
    from packaging.markers import Marker
    ambiente = {"python_version": "3.12", "python_full_version": "3.12.3", "sys_platform": "linux", "platform_system": "Linux",
                "os_name": "posix", "platform_machine": platform.machine(), "implementation_name": "cpython",
                "platform_python_implementation": "CPython", "extra": ""}
    return {re.sub(r"[-_.]+", "-", nome).lower(): versao
            for nome, versao, marca in re.findall(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)(?: *; *([^\\\n]+))?", lock, re.M)
            if not marca.strip() or Marker(marca.strip()).evaluate(ambiente)}


def _rodar(cmd: list, timeout: int = 1800) -> str:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace", timeout=timeout, cwd=RAIZ)
    if r.returncode:
        raise RuntimeError(f"{Path(str(cmd[0])).name}: {(r.stderr or r.stdout)[-400:]}")
    return r.stdout


def diferencas(venv: Path, trava: dict[str, str]) -> dict[str, str]:
    tem = json.loads(_rodar([venv / "bin/python", "-c", _VERSOES]))
    return {p: f"{tem.get(p, '-')}→{v}" for p, v in trava.items() if tem.get(p) != v}


def _instalar(venv: Path) -> None:
    do_usuario = Path.home() / ".local/bin/uv"
    uv = shutil.which("uv") or (str(do_usuario) if do_usuario.is_file() else None)
    if uv:
        _rodar(["nice", uv, "pip", "install", "-q", "--link-mode", "copy", "--require-hashes", "-r", "requirements.lock",
                "-p", venv / "bin/python"])
    else:
        _rodar(["nice", venv / "bin/python", "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"])


def responde(url: str, espera: int = 180) -> bool:
    fim, ultimo = time.monotonic() + espera, ""
    while time.monotonic() < fim:
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                if r.status == 200:
                    return True
        except (OSError, ValueError) as e:       # ainda subindo; se não subir, o motivo sai no fim
            ultimo = f"{type(e).__name__}: {e}"
        time.sleep(4)
    print(f"sincronizar_venv: {url} não respondeu em {espera} s ({ultimo})")
    return False


def enderecar(novo: Path, venv: Path) -> int:
    """Os comandos instalados na cópia (`bin/`) nascem com o caminho DELA na 1ª linha e quebrariam na troca (24/12/2026: 48
    na VM-1). Grava arquivo novo: os que não mudaram são links físicos do ambiente em uso."""
    n = 0
    for f in (novo / "bin").glob("*"):
        if f.is_symlink() or not f.is_file() or str(novo).encode() not in (dados := f.read_bytes()):
            continue
        tmp = f.with_name(f.name + ".troca")
        tmp.write_bytes(dados.replace(str(novo).encode(), str(venv).encode()))
        shutil.copymode(f, tmp)
        tmp.replace(f)
        n += 1
    return n


def _descartar(copia: Path) -> None:
    """Só apaga o que esta rotina criou."""
    if copia.name in (".venv.prova", ".venv.volta") and copia.is_dir():
        shutil.rmtree(copia)


def sincronizar(raiz: Path = RAIZ, religar=None) -> dict:
    venv, novo, volta = raiz / ".venv", raiz / ".venv.prova", raiz / ".venv.volta"
    trava = da_trava((raiz / "requirements.lock").read_text(encoding="utf-8"))
    dif = diferencas(venv, trava)
    if not dif:
        return {"resultado": "em_dia", "pacotes": len(trava)}
    _descartar(novo)
    try:
        _rodar(["cp", "-al", venv, novo])
        _instalar(novo)
        if resta := diferencas(novo, trava):
            raise RuntimeError(f"a cópia não ficou igual à trava: {dict(list(resta.items())[:5])}")
        _rodar([novo / "bin/python", "-W", "ignore", "-c", CONFERE])
        _rodar([novo / "bin/python", "-W", "ignore", "-m", "tools.prova_rapidocr"])      # o OCR de reserva do nó
        enderecar(novo, venv)
        _descartar(volta)
        venv.rename(volta)
        novo.rename(venv)
        r = {"resultado": "trocado", "mudou": len(dif), "exemplos": dict(list(dif.items())[:8])}
        if religar is not None and not religar():
            venv.rename(novo)
            volta.rename(venv)
            religar()
            return r | {"resultado": "voltou"}
        return r
    finally:
        _descartar(novo)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--servico")
    ap.add_argument("--saude", default="http://127.0.0.1:8000/api/sistema/propagacao")
    a = ap.parse_args(argv)

    def religar() -> bool:
        os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        try:                                     # não reiniciou = não vale: o ambiente anterior volta
            subprocess.run(["systemctl", "--user", "restart", a.servico], check=True, timeout=180)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"sincronizar_venv: {a.servico} não reiniciou: {e}")
            return False
        return responde(a.saude)
    try:
        r = sincronizar(religar=religar if a.servico and a.saude else None)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        r = {"resultado": "erro", "motivo": str(e)[:400]}
    print("sincronizar_venv: " + json.dumps(r, ensure_ascii=False))
    return 0 if r["resultado"] in ("em_dia", "trocado") else 1


if __name__ == "__main__":
    raise SystemExit(main())
