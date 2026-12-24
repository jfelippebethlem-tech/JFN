# -*- coding: utf-8 -*-
"""Leva as memórias do Claude desta máquina ao segundo cérebro, para os Claudes das outras (24/12/2026).

Medido: 516 arquivos na VM-1 e só 203 no cérebro. Quem os mandava era a sonda do despachante, desligado em 24/11, e ela só
via arquivo ALTERADO. Aqui a passada é completa e barata: o registro local só reenvia o que mudou.
Vai a descrição e o corpo (as outras máquinas não abrem o arquivo). Corpo com CPF, e-mail ou cara de segredo: só a descrição;
descrição recusada: não vai. Memória sobre WhatsApp: só a descrição (é regra, nunca conteúdo).

    python -m tools.memorias_no_cerebro vm1 [--ver]
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from compliance_agent import cerebro_compartilhado as C
from compliance_agent.propagacao import _fato_da_memoria

PASTA = Path.home() / ".claude/projects/-home-ubuntu/memory"


def fato(arq: Path) -> tuple[str, str] | None:
    """(tipo, texto) da memória: a descrição e, quando pode, o corpo."""
    base = _fato_da_memoria(arq)
    if not base:
        return None
    txt = arq.read_text(encoding="utf-8")
    corpo = " ".join((txt.partition("\n---\n")[2] if txt.startswith("---") else "").split())
    if not corpo or "whatsapp" in txt.lower() or C.recusar(corpo):
        return base
    return base[0], f"{base[1]} — {corpo}"


def registrar(no: str, con, pasta: Path = PASTA) -> Counter:
    """Põe na fila o que é novo ou mudou. A VM-1 fica com a chave antiga (`memoria:<nome>`); as outras levam a máquina."""
    n = Counter()
    for arq in sorted(pasta.glob("*.md")):
        if arq.name == "MEMORY.md" or arq.name.startswith("indice-"):
            continue
        f = fato(arq)
        chave = f"memoria:{arq.stem}" if no == "vm1" else f"memoria:{no}:{arq.stem}"
        n["sem texto" if not f else C.registrar(chave, f[1], f[0], arq.stem, con=con).partition(":")[0]] += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("no")
    ap.add_argument("--ver", action="store_true", help="só conta; não envia")
    a = ap.parse_args(argv)
    C.FONTE = f"claude-{a.no}"
    con = C.conectar()
    try:
        n, enviados, erro = registrar(a.no, con), Counter(), None
        while not a.ver:
            r = C.enviar_pendentes(50, con)
            feitas = r["enviadas"] + r["corrigidas"] + r["duplicadas"]
            enviados.update({k: r[k] for k in ("enviadas", "corrigidas", "duplicadas")})
            erro = r["erro"]
            if not feitas or erro:
                break
    finally:
        con.close()
    print(json.dumps({"ok": not erro, "memorias": dict(n), "envio": dict(enviados), "erro": erro}, ensure_ascii=False))
    return 1 if erro else 0


if __name__ == "__main__":
    raise SystemExit(main())
