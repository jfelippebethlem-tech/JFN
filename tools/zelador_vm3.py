# -*- coding: utf-8 -*-
"""Zelador da VM-3, rodado DA VM-1: mede o disco de lá e, se precisar, apaga só o que se regenera sozinho.

12/12/2026 (dono: «zelador é pro it-campo, vm1, 2 e 3»): sem rclone nem credencial de nuvem, este zelador não
ENVIA nada (quem envia, desde 21/12, é o perfil `vm3` de tools/zelador/zelador.py, que roda nela). 18/12 ela virou nó de captura e, em 21/12, tinha 129 GB de PDF e disco a 88%: a limpeza de cache não
liberava nada e o arquivamento (E7, na VM-2/it-campo) seguia a ordem de chegada, com 162 mil na fila. Agora, no
limiar, o zelador também passa à FRENTE do E7 os maiores PDFs que moram lá (4 mil arquivos = 18 GB); depois de
guardados no HD2 com md5, a rotina `limpar_copias_vm3` apaga a cópia. Se ainda assim o disco ficar sob pressão,
sai rc 2 — a rotina aparece como falha em vez de «feita».

    python -m tools.zelador_vm3 --ensaio
    python -m tools.zelador_vm3 --aplicar --se-precisar 80

rc 0 = mediu (e limpou, se precisava); rc 2 = disco sob pressão depois de agir (≥ 80%); rc 75 = não mediu (VM-3
inacessível) ou segue acima da meta sem pressão: volta sem gastar tentativa (quem envia é o perfil `vm3`, de hora em hora).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

import psycopg

HOST = "vm3"
# só o que volta sozinho: cache do npm/pnpm/pip/uv e diário do systemd acima de 200 MB
LIMPEZA = ("npm cache clean --force >/dev/null 2>&1; rm -rf ~/.cache/pip ~/.cache/uv ~/.cache/pnpm ~/.cache/node; "
           "sudo -n journalctl --vacuum-size=200M >/dev/null 2>&1; true")
MEDIR = "df --output=pcent,avail -B1 / | tail -1"


# o E7 entra na fila com 80 (config/fluxo.yaml); 78 passa à frente sem furar o E4/E5, que saem antes de 60
PRESSAO_PCT = 80.0                      # a mesma do zelador (`tools/zelador/zelador.py`)
PRIORIDADE_NORMAL, PRIORIDADE_FRENTE, MAIORES = 80, 78, 3000


def adiantar_arquivo(captura=None, fluxo=None) -> int:
    """Os maiores PDFs que moram na VM-3 e ainda não foram ao frio passam à frente na fila do E7. Devolve quantos."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.fluxo import fila
    cap = captura or E8._conectar_captura({})
    flx = fluxo or fila.conectar()
    try:
        shas = [r[0] for r in cap.execute(
            "SELECT b.sha256 FROM binario_onde b WHERE b.no = 'vm3' AND NOT EXISTS (SELECT 1 FROM arquivamento a "
            "WHERE a.sha256 = b.sha256 AND a.apagado) GROUP BY b.sha256 ORDER BY max(coalesce(b.bytes, 0)) DESC "
            "LIMIT %s", (MAIORES * 5,))]                     # 5x: a maioria ainda espera o texto e não tem job do E7
        n = flx.execute(
            "UPDATE fluxo.jobs SET prioridade = %s WHERE id IN (SELECT id FROM fluxo.jobs WHERE tipo = 'arquivar' "
            "AND estado = 'fila' AND prioridade = %s AND payload->>'sha256' = ANY(%s) "
            "ORDER BY array_position(%s::text[], payload->>'sha256') LIMIT %s FOR UPDATE SKIP LOCKED)",
            (PRIORIDADE_FRENTE, PRIORIDADE_NORMAL, shas, shas, MAIORES)).rowcount
        flx.commit()
        return n
    finally:
        if captura is None:
            cap.close()
        if fluxo is None:
            flx.close()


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


def rodar(aplicar: bool, limiar: float | None, ssh_fn=ssh, adiantar=adiantar_arquivo) -> tuple[int, dict]:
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
    try:
        rel["arquivo_adiantado"] = adiantar()
    except (OSError, RuntimeError, psycopg.Error) as e:     # PG fora do ar não esconde a medição do disco
        rel["erro_adiantar"] = f"{type(e).__name__}: {str(e)[:200]}"
    depois = medir(ssh_fn)
    if depois is None:
        return 75, {**rel, "erro": "não mediu depois da limpeza"}
    rel.update(agiu=True, disco_pct_depois=depois[0], liberado_gb=round((depois[1] - antes[1]) / 1e9, 2))
    if limiar is None or depois[0] < limiar:
        return 0, rel
    if depois[0] >= max(PRESSAO_PCT, limiar):
        return 2, rel
    # 25/12/2026: 5 voltas em uma hora com 61% → 61%, até a quarentena; repetir em seguida não libera nada
    return 75, {**rel, "motivo": f"acima da meta de {limiar:g}%, sem pressão: fica para a próxima rodada do zelador de lá"}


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
