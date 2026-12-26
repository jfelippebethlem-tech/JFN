#!/usr/bin/env python3
"""Runner: baixa os editais do RJ que faltam, do maior valor para o menor. Uso: tools/editais_corpus.py [--limite N]"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compliance_agent.coleta_lock import coleta_lock  # noqa: E402
from compliance_agent.editais import corpus  # noqa: E402
from compliance_agent.editais import db as ed  # noqa: E402


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--reler-cortados", action="store_true", help="só os editais que o teto de 400 mil letras cortou")
    args = ap.parse_args()
    with coleta_lock():
        con = ed.conectar()
        ed.init_schema(con)
        r = await corpus.coletar_corpus(con, limite=args.limite, fila=corpus.cortados if args.reler_cortados else None)
        print("editais_corpus:", json.dumps(r, ensure_ascii=False), flush=True)
        # tudo falhou = fonte fora do ar, não «nada novo»
        return 1 if r["processados"] and r["falhas"] == r["processados"] else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
