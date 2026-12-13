# -*- coding: utf-8 -*-
"""Zelador da VM-3, rodado DA VM-1: mede o disco de lá e, se precisar, apaga só o que se regenera sozinho.

12/12/2026 (dono: «zelador é pro it-campo, vm1, 2 e 3»): a VM-3 não é nó do motor — não tem o repositório, o rclone
nem credencial de nuvem, e o HD2 não a aceita (`so_no`). O que mora lá (AIDEA, AICOACH, corvo-nfse) é código com
repositório próprio; acervo do JFN não há. Então o zelador de lá não ENVIA nada: vigia o disco de hora em hora e,
no limiar, limpa cache de pacote e log velho. Se ainda assim o disco ficar acima do limiar, sai rc 2 — a rotina
aparece como falha em vez de «feita» (limpeza que não resolve é assunto de gente, não de mais limpeza).

    python -m tools.zelador_vm3 --ensaio
    python -m tools.zelador_vm3 --aplicar --se-precisar 80

rc 0 = mediu (e limpou, se precisava); rc 2 = disco segue no limiar; rc 75 = não mediu (VM-3 inacessível).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

HOST = "vm3"
# só o que volta sozinho: cache do npm/pnpm/pip/uv e diário do systemd acima de 200 MB
LIMPEZA = ("npm cache clean --force >/dev/null 2>&1; rm -rf ~/.cache/pip ~/.cache/uv ~/.cache/pnpm ~/.cache/node; "
           "sudo -n journalctl --vacuum-size=200M >/dev/null 2>&1; true")
MEDIR = "df --output=pcent,avail -B1 / | tail -1"


def ssh(comando: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", HOST, comando],
                          capture_output=True, text=True, timeout=timeout)


def medir(ssh_fn=ssh) -> tuple[float, int] | None:
    try:
        r = ssh_fn(MEDIR)
    except (OSError, subprocess.SubprocessError):
        return None
    p = (r.stdout or "").split()
    if r.returncode != 0 or len(p) != 2 or not p[0].rstrip("%").isdigit() or not p[1].isdigit():
        return None
    return float(p[0].rstrip("%")), int(p[1])


def rodar(aplicar: bool, limiar: float | None, ssh_fn=ssh) -> tuple[int, dict]:
    antes = medir(ssh_fn)
    if antes is None:
        return 75, {"erro": "VM-3 inacessível ou df ilegível: não mediu"}
    rel = {"disco_pct_antes": antes[0], "livre_gb_antes": round(antes[1] / 1e9, 1), "agiu": False}
    if limiar is not None and antes[0] < limiar:
        return 0, {**rel, "motivo": f"abaixo de {limiar:g}%"}
    if not aplicar:
        return 0, {**rel, "motivo": "ensaio"}
    try:
        ssh_fn(LIMPEZA, timeout=900)
    except (OSError, subprocess.SubprocessError) as e:
        return 75, {**rel, "erro": f"limpeza não rodou: {type(e).__name__}"}
    depois = medir(ssh_fn)
    if depois is None:
        return 75, {**rel, "erro": "não mediu depois da limpeza"}
    rel.update(agiu=True, disco_pct_depois=depois[0], liberado_gb=round((depois[1] - antes[1]) / 1e9, 2))
    return (2 if limiar is not None and depois[0] >= limiar else 0), rel


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--ensaio", action="store_true")
    g.add_argument("--aplicar", action="store_true")
    ap.add_argument("--se-precisar", type=float, default=None, help="só age com o disco neste %% ou acima")
    a = ap.parse_args(argv)
    rc, rel = rodar(a.aplicar, a.se_precisar)
    print(json.dumps(rel, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
