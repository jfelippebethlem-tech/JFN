"""Estado do sistema numa chamada só, para a sessão interativa (16/12/2026: cada chamada de ferramenta relê o contexto
inteiro — ~243 mil tokens; checar versões, filas, cota e disco em 5–10 chamadas separadas era o maior gasto da semana).

    python -m tools.estado_sessao              # tudo
    python -m tools.estado_sessao --job legado:repetidos_nuvem_vm1   # + último job desse tipo

Só leitura. Nó que não responde aparece INDISPONÍVEL (≠ 0).
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import psycopg

from compliance_agent.fluxo import fila

RAIZ = Path(__file__).resolve().parent.parent
DISCO = {"vm1": ["df", "-h", "/"], "vm2": ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", "vm2", "df -h /"],
         "vm3": ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", "vm3", "df -h /"]}


def _disco(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return "INDISPONÍVEL (tempo)"
    linhas = r.stdout.strip().splitlines()
    return linhas[-1].split()[4] if r.returncode == 0 and linhas else f"INDISPONÍVEL (rc {r.returncode})"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job", action="append", default=[], help="tipo de job: mostra o último (estado, horários)")
    a = ap.parse_args(argv)
    with psycopg.connect(fila.dsn_vigente()) as c:
        print("nós:", " ".join(f"{n}={v[:8]}" for n, v in c.execute(
            "SELECT no, versao_codigo FROM fluxo.nos WHERE heartbeat_em > now() - interval '5 min' ORDER BY no")))
        print("fila (fila/reservado) por estágio, 10 maiores:")
        for tipo, f, r in c.execute(
                "SELECT tipo, count(*) FILTER (WHERE estado='fila'), count(*) FILTER (WHERE estado='reservado') "
                "FROM fluxo.jobs WHERE estado IN ('fila','reservado') GROUP BY tipo ORDER BY 2 DESC LIMIT 10"):
            print(f"  {tipo:40s} {f:>8,} {r:>4}".replace(",", "."))
        feitos = c.execute("SELECT count(*) FROM fluxo.jobs WHERE estado='feito' "
                           "AND concluido_em > now() - interval '1 hour'").fetchone()[0]
        print(f"feitos na última hora: {feitos:,}".replace(",", "."))
        for tipo in a.job:
            r = c.execute("SELECT estado, dono, criado_em, iniciado_em, concluido_em, left(coalesce(erro_resumo,''),120) "
                          "FROM fluxo.jobs WHERE tipo=%s ORDER BY criado_em DESC LIMIT 1", (tipo,)).fetchone()
            print(f"job {tipo}:", r if r else "nenhum")
    uso = RAIZ / "data" / "claude_assinatura_uso.json"
    if uso.exists():
        u = json.loads(uso.read_text())
        print(f"cota: semana {u.get('semana_pct')}% (medido {u.get('em')}), volta {u.get('semana_volta')}")
    print("disco:", " ".join(f"{n}={_disco(cmd)}" for n, cmd in DISCO.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
