#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""snapshot_analitico — cópia consistente do compliance.db para as leituras ANALÍTICAS (DuckDB).

POR QUE EXISTE (medido 10/09/2026): o `sqlite_scanner` do DuckDB abre e fecha o arquivo a cada consulta;
como lock POSIX é por (pid, inode), cada `close()` dele solta TODOS os locks do processo do servidor
naquele arquivo — a guardiã do WAL e as transações em curso ficam sem lock (`/proc/locks` do servidor:
zero entradas). Sentinela não resolve (reproduzido em `tests/test_conexao_guardia_do_wal.py`). A cura é
o DuckDB nunca tocar o INODE vivo: lê uma cópia (`data/compliance_analitico.db`), com as tabelas que
ele usa, todas do mesmo instante, sem travar escritores. Análises (cartel, rodízio, calibração) toleram
um dia de atraso; a integridade do banco vivo, não.

Uso: PYTHONPATH=. .venv/bin/python -m tools.snapshot_analitico   (rotina própria da esteira, 22:30 · nice/ionice)
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
ORIGEM = _REPO / "data" / "compliance.db"
DESTINO = _REPO / "data" / "compliance_analitico.db"


# Só o que o DuckDB lê (`db.<tabela>` em quem usa `duckdb_util.conectar`; a catraca está em tests/test_duckdb_snapshot_analitico.py).
# 29/12/2026: a cópia inteira ocupava 11,2 GB, e o dobro durante a troca, com o disco da VM-1 a 81%.
TABELAS = ("ordens_bancarias", "ob_orcamentaria_siafe", "ob_anomaly", "ob_reemitida", "penalidades_tcerj", "contratos_tcerj")


def snapshot(origem: Path = ORIGEM, destino: Path = DESTINO, tabelas: tuple[str, ...] = TABELAS) -> dict:
    """Copia as tabelas numa só leitura (todas do mesmo instante), com as linhas conferidas; grava em .tmp e troca por os.replace.
    Leitura em WAL não trava quem escreve. Tabela que a origem não tem fica fora e é dita. Sem índices: o DuckDB não os usa."""
    tmp = destino.with_suffix(".db.tmp")
    for f in (tmp, tmp.with_name(tmp.name + "-journal")):
        f.unlink(missing_ok=True)
    t0 = time.time()
    con = sqlite3.connect(str(tmp), uri=True, isolation_level=None, timeout=120)
    linhas, ausentes = {}, []
    try:
        con.execute("PRAGMA journal_mode=OFF")                  # arquivo novo, descartado se algo falhar
        con.execute("PRAGMA synchronous=OFF")
        con.execute("ATTACH ? AS o", (f"file:{origem}?mode=ro",))
        con.execute("BEGIN")
        for t in tabelas:
            r = con.execute("SELECT sql FROM o.sqlite_master WHERE type = 'table' AND name = ?", (t,)).fetchone()
            if r is None:
                ausentes.append(t)
                continue
            con.execute(r[0])
            # coluna gerada (hidden 2 e 3) o próprio CREATE recalcula; inserir nela é erro
            cols = ", ".join(f'"{c[1]}"' for c in con.execute(f'PRAGMA o.table_xinfo("{t}")') if c[6] == 0)
            con.execute(f'INSERT INTO main."{t}" ({cols}) SELECT {cols} FROM o."{t}"')
            linhas[t], aqui = (con.execute(f'SELECT count(*) FROM {b}."{t}"').fetchone()[0] for b in ("o", "main"))
            if linhas[t] != aqui:
                raise RuntimeError(f"{t}: {aqui} linhas copiadas de {linhas[t]}")
        con.execute("COMMIT")
        con.execute("DETACH o")
    except BaseException:
        con.close()
        tmp.unlink(missing_ok=True)
        raise
    con.close()
    if not linhas:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"nenhuma das tabelas existe em {origem}")
    os.replace(tmp, destino)
    return {"ok": True, "bytes": destino.stat().st_size, "segundos": round(time.time() - t0, 1), "destino": str(destino),
            "linhas": linhas, "ausentes": ausentes}


def main() -> int:
    if not ORIGEM.exists():
        print(f"[snapshot] origem ausente: {ORIGEM}"); return 1
    r = snapshot()
    print(f"[snapshot] {r['bytes'] / 1e9:.2f} GB em {r['segundos']} s → {r['destino']} · linhas {r['linhas']}"
          + (f" · ausentes {r['ausentes']}" if r["ausentes"] else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
