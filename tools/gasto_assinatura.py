"""Gasto da assinatura do Claude por tarefa × modelo nas 3 máquinas, numa janela (dono 11/12/2026: «meça todos os
gastos desnecessários de assinatura»). Lê o `claude_motor.log` de cada nó (VM-2 loga em UTC: +3 h) e soma chamadas,
tokens e o PESO (tokens × preço relativo) — contar chamadas engana: a leitura de fatos tem mais chamadas e pesa <1%.

    python -m tools.gasto_assinatura --desde "2026-12-11 15:47" --horas 2
"""
from __future__ import annotations

import argparse
import collections
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

# preço relativo por milhão de tokens: entrada, saída, gravação de cache (1,25×), leitura de cache (0,1×)
# (entrada, saída, cache gravado 5 min, cache lido) em US$/milhão — preço publicado da API (referência da Anthropic,
# cache de 03/11/2026): Opus 5.5 4/20, cache lido 0,20; Sonnet 5.5 2/10, cache lido 0,10; Haiku 5.5 0,10/0,50 (até 100 mil
# tokens de prompt). Gravado 5 min = 1,25 × entrada. 15/12/2026: o cache lido estava no dobro (0,4/0,2), sem fonte;
# o do Haiku (0,01 = 10% da entrada) segue a regra das outras famílias. É proxy do peso na assinatura, não fatura.
PESO = {"opus": (4, 20, 5, 0.2), "sonnet": (2, 10, 2.5, 0.1), "haiku": (0.1, 0.5, 0.125, 0.01)}
NOS = {  # nó → (comando que imprime o fim do log, horas a descontar do relógio do log)
    "vm1": (["tail", "-n", "40000", str(Path.home() / "JFN" / "data" / "claude_motor.log")], 0),
    "vm2": (["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", "vm2",
             "tail -n 40000 ~/JFN-worker/data/claude_motor.log"], 3),
    "itcampo": (["ssh", "-o", "ConnectTimeout=15", "it-campo",
                 'wsl -d Ubuntu -- bash -lc "tail -n 40000 ~/JFN-worker/data/claude_motor.log"'], 0),
}
# Sessões do Claude Code (16/12/2026: com a perícia parada, a semana subiu 53 → 59% e o log do motor mostrava ~0; o
# gasto era da sessão interativa, que este medidor não via). Cada nó imprime «ts id modelo in cw cr out» por resposta,
# só dos .jsonl mexidos nos últimos 8 dias; a mesma resposta aparece em várias linhas do .jsonl (um bloco por linha).
_SESSOES_PY = (
    "import json,glob,os,time\n"
    "lim=time.time()-8*86400\n"
    "for f in glob.glob(os.path.expanduser('~/.claude/projects/**/*.jsonl'),recursive=True):\n"
    " if os.path.getmtime(f)<lim: continue\n"
    " for l in open(f,errors='replace'):\n"
    "  if '\"usage\"' not in l: continue\n"
    "  try: d=json.loads(l); m=d['message']; u=m['usage']\n"
    "  except (ValueError, KeyError, TypeError): continue\n"
    "  print(d.get('timestamp',''),m.get('id'),m.get('model'),u.get('input_tokens',0),"
    "u.get('cache_creation_input_tokens',0),u.get('cache_read_input_tokens',0),u.get('output_tokens',0))\n")
SESSOES = {
    "vm1": ["python3", "-c", _SESSOES_PY],
    "vm2": ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", "vm2", "python3", "-"],
    "vm3": ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", "vm3", "python3", "-"],
}


def somar_sessoes(linhas, ini: datetime, fim: datetime) -> dict:
    """família → [respostas, entrada, cache gravado, cache lido, saída, 0]; ini/fim em hora de Brasília, ts em UTC."""
    out: dict = collections.defaultdict(lambda: [0] * 6)
    vistos: set = set()
    for ln in linhas:
        c = ln.split()
        if len(c) != 7 or c[1] in vistos:
            continue
        try:
            t = datetime.strptime(c[0][:19], "%Y-%m-%dT%H:%M:%S") - timedelta(hours=3)
            nums = [int(x) for x in c[3:]]
        except ValueError:
            continue
        if not ini <= t < fim:
            continue
        vistos.add(c[1])
        a = out[next((k for k in PESO if k in c[2]), "?")]
        a[0] += 1
        for i, v in enumerate(nums, 1):
            a[i] += v
    return dict(out)


_RX = re.compile(r"\[(\S+ \S+)\] tarefa=(\S+) (\S+)(?: modelo=(\S+))?")
_TOK = re.compile(r"tok in=(\d+) cw=(\d+) cr=(\d+) out=(\d+)")


def somar(linhas, ini: datetime, fim: datetime, desconto_h: int = 0) -> dict:
    """(tarefa, família) → [chamadas, entrada, cache gravado, cache lido, saída, falhas]."""
    out: dict = collections.defaultdict(lambda: [0] * 6)
    for ln in linhas:
        m = _RX.match(ln)
        if not m:
            continue
        t = datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S") - timedelta(hours=desconto_h)
        if not ini <= t < fim:
            continue
        a = out[(m[2], next((k for k in PESO if k in (m[4] or "")), "?"))]
        a[0] += 1
        if m[3] != "ok":
            a[5] += 1
            continue
        k = _TOK.search(ln)
        if k:
            for i, v in enumerate(k.groups(), 1):
                a[i] += int(v)
    return dict(out)


def peso(fam: str, a: list) -> float:
    p = PESO.get(fam, (0, 0, 0, 0))
    return (a[1] * p[0] + a[4] * p[1] + a[2] * p[2] + a[3] * p[3]) / 1e6


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--desde", required=True, help="AAAA-MM-DD HH:MM (hora de Brasília)")
    ap.add_argument("--horas", type=float, default=2.0)
    a = ap.parse_args(argv)
    ini = datetime.strptime(a.desde, "%Y-%m-%d %H:%M")
    fim = ini + timedelta(hours=a.horas)
    total: collections.Counter = collections.Counter()
    for no, (cmd, desc) in NOS.items():
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=120)
        if r.returncode != 0:
            print(f"== {no}: INDISPONÍVEL (rc {r.returncode})")      # INDISPONÍVEL ≠ 0
            continue
        print(f"== {no}")
        for (t, f), v in sorted(somar(r.stdout.replace("\x00", "").splitlines(), ini, fim, desc).items(),
                                key=lambda x: -x[1][0]):
            w = peso(f, v)
            total[t] += w
            print(f"  {t:22s} {f:6s} chamadas {v[0]:5d} falhas {v[5]:3d} in {v[1]:>10,} cw {v[2]:>11,} "
                  f"cr {v[3]:>11,} out {v[4]:>10,} peso {w:7.1f}".replace(",", "."))
    for no, cmd in SESSOES.items():
        r = subprocess.run(cmd, input=_SESSOES_PY if cmd[-1] == "-" else None, capture_output=True, text=True,
                           errors="replace", timeout=300)
        if r.returncode != 0:
            print(f"== sessões {no}: INDISPONÍVEL (rc {r.returncode})")
            continue
        for f, v in somar_sessoes(r.stdout.splitlines(), ini, fim).items():
            w = peso(f, v)
            total[f"sessao_{no}"] += w
            print(f"== sessões {no} {f:6s} respostas {v[0]:5d} in {v[1]:>10,} cw {v[2]:>11,} cr {v[3]:>13,} "
                  f"out {v[4]:>10,} peso {w:7.1f}".replace(",", "."))
    print("== peso por tarefa:", {k: round(v, 1) for k, v in total.most_common()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
