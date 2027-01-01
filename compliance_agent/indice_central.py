# -*- coding: utf-8 -*-
"""Índice ÚNICO do que a porta de armazenamento guardou, no PostgreSQL da VM-2 (dono, 28/12/2026: «o índice não pode ficar no
it-campo»).

Cada máquina grava no índice local (SQLite). Até aqui as outras liam CÓPIAS dele pelo Drive, e cópia velha virava «não
existe»: em 28/12/2026 o it-campo procurava com índices de um dia e meio antes, e 190 documentos guardados foram à quarentena.

  · `preparar`  gatilhos no SQLite: o que muda em unidades, membros ou cópias anota a chave em `a_publicar`. Nenhum dos ~25
                pontos que gravam precisa saber disto. Na primeira vez, anota tudo;
  · `publicar`  manda as chaves anotadas (unidade, cópias e membros juntos, numa transação) e só então as desanota;
  · `recorte`   um SQLite pequeno, com o mesmo esquema, só com o que o banco sabe do que foi pedido: quem lia as
                cópias dos outros índices lê este arquivo com o mesmo SQL.

Banco fora do ar, ou alguma máquina ainda na primeira carga: `recorte` devolve None e quem chama segue com as cópias.

    python -m compliance_agent.indice_central publicar [--segundos 240]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

log = logging.getLogger(__name__)

LOTE, MEMBROS_POR_LOTE = 200, 20_000
COMPLETO = "__completo__"                   # chave que a máquina publica quando a primeira carga termina
MAQUINAS = ("vm1", "vm2", "vm3", "itcampo")
# `conferido_em` muda a cada conferência das cópias (270 mil por dia no it-campo) e ninguém de fora o lê: não republica
_GATILHOS = "CREATE TABLE IF NOT EXISTS a_publicar(chave TEXT PRIMARY KEY);\nCREATE TABLE IF NOT EXISTS carga_inicial(em TEXT);\n"
_GATILHOS += "\n".join(f"CREATE TRIGGER IF NOT EXISTS pub_{t}_{op[:3].lower()} AFTER {op} ON {t} BEGIN "
                       f"INSERT OR IGNORE INTO a_publicar VALUES({linha}.chave); END;"
                       for t in ("unidades", "membros", "copias")
                       for op, linha in (("INSERT", "NEW"), ("DELETE", "OLD"), ("UPDATE OF url, status, chave", "NEW"))
                       if t == "copias" or not op.startswith("UPDATE"))
_M = ("caminho", "maquina", "nome", "bytes", "md5", "processo", "cnpj", "local_apagado_em")


def ligado() -> bool:
    return os.environ.get("JFN_INDICE_CENTRAL") == "1"


def _pg():
    from compliance_agent.aplicacao.estagios.arvore import conectar
    return conectar()


def preparar(con: sqlite3.Connection) -> None:
    con.executescript(_GATILHOS)
    if con.execute("SELECT 1 FROM carga_inicial LIMIT 1").fetchone() is None:
        con.execute("INSERT OR IGNORE INTO a_publicar SELECT chave FROM unidades")
        con.execute("INSERT INTO carga_inicial VALUES(datetime('now'))")
        con.commit()


def _que_cabem(con: sqlite3.Connection, chaves: list[str]) -> list[str]:
    """Um pacote pode ter milhares de membros: o lote para antes de prender o índice local por muito tempo."""
    out, soma = [], 0
    for k in chaves:
        soma += con.execute("SELECT count(*) FROM membros WHERE chave = ?", (k,)).fetchone()[0]
        if out and soma > MEMBROS_POR_LOTE:
            break
        out.append(k)
    return out


def publicar(con: sqlite3.Connection, maquina: str, segundos: float = 240, pg=None, so: list[str] | None = None) -> dict:
    """Manda o que mudou no índice DESTA máquina, o mais novo primeiro (`so` = só estas chaves). A desanotação e a leitura são a
    mesma transação do SQLite, confirmada depois do COMMIT do banco: queda no meio repete o envio, nunca o perde."""
    con.commit()
    preparar(con)
    fim, n = time.time() + segundos, 0
    proprio = pg is None
    pg = pg or _pg()
    try:
        while time.time() < fim:
            chaves = so if so is not None else [
                r[0] for r in con.execute("SELECT chave FROM a_publicar ORDER BY rowid DESC LIMIT ?", (LOTE,))]
            if not chaves:
                break
            chaves = _que_cabem(con, chaves)
            so = so[len(chaves):] if so is not None else None
            marcas = ",".join("?" * len(chaves))
            con.execute("BEGIN IMMEDIATE")                    # ninguém grava no índice local entre a leitura e a desanotação
            try:
                con.execute(f"DELETE FROM a_publicar WHERE chave IN ({marcas})", chaves)
                unidades = [dict(r) for r in con.execute(f"SELECT * FROM unidades WHERE chave IN ({marcas})", chaves)]
                copias: dict[str, list] = {}
                for r in con.execute(f"SELECT * FROM copias WHERE chave IN ({marcas})", chaves):
                    copias.setdefault(r["chave"], []).append(dict(r))
                membros = [tuple(r) for r in con.execute(
                    f"SELECT chave, {', '.join(_M)} FROM membros WHERE chave IN ({marcas})", chaves)]
                with pg.transaction():
                    for t in ("guardado_membros", "guardado_unidades"):
                        pg.execute(f"DELETE FROM {t} WHERE maquina = %s AND chave = ANY(%s)", (maquina, chaves))
                    with pg.cursor() as cur:
                        with cur.copy("COPY guardado_unidades(maquina, chave, unidade, copias) FROM STDIN") as cp:
                            for u in unidades:
                                cp.write_row((maquina, u["chave"], json.dumps(u, ensure_ascii=False),
                                              json.dumps(copias.get(u["chave"], []), ensure_ascii=False)))
                        with cur.copy("COPY guardado_membros(maquina, chave, caminho, dono, nome, bytes, md5, processo, cnpj, "
                                      "local_apagado_em) FROM STDIN") as cp:
                            for m in membros:
                                cp.write_row((maquina, *m))
                con.commit()
            except BaseException:
                con.rollback()
                raise
            n += len(chaves)
        faltam = con.execute("SELECT count(*) FROM a_publicar").fetchone()[0]
        if not faltam:
            pg.execute("INSERT INTO guardado_unidades(maquina, chave, unidade, copias) VALUES (%s, %s, '{}', '[]') "
                       "ON CONFLICT DO NOTHING", (maquina, COMPLETO))
    finally:
        if proprio:
            pg.close()
    return {"publicadas": n, "faltam": faltam}


def _falhas() -> tuple:
    """Banco, rede ou índice local fora; erro de programação sobe."""
    import psycopg
    return psycopg.Error, sqlite3.Error, OSError, RuntimeError      # RuntimeError: sem DSN na máquina


def publicar_ja(con: sqlite3.Connection, maquina: str, chave: str) -> None:
    """Antes de o original sair do disco: o banco já sabe onde ele está. Banco fora não segura a limpeza (a rotina manda depois)."""
    if not ligado():
        return
    try:
        publicar(con, maquina, 30, so=[chave])
    except _falhas() as e:  # a chave segue anotada
        log.warning("índice central: %s não publicada agora: %s: %s", chave, type(e).__name__, str(e)[:160])


def recorte(maquina: str, processos=(), chaves=(), md5s=(), pg=None) -> Path | None:
    """SQLite temporário com o que as OUTRAS máquinas guardaram dos processos, das chaves ou dos conteúdos pedidos."""
    from compliance_agent import armazenamento as A
    if pg is None and not ligado():
        return None
    proprio, pedido = pg is None, (maquina, list(processos), list(chaves), list(md5s))
    try:
        pg = pg or _pg()
        prontas = {r[0] for r in pg.execute("SELECT maquina FROM guardado_unidades WHERE chave = %s", (COMPLETO,))}
        if not set(MAQUINAS) - {maquina} <= prontas:
            return None
        memb = pg.execute("SELECT dono, caminho, chave, nome, bytes, md5, processo, cnpj, local_apagado_em FROM guardado_membros "
                          "WHERE maquina <> %s AND (processo = ANY(%s) OR chave = ANY(%s) OR md5 = ANY(%s))", pedido).fetchall()
        unid = pg.execute("SELECT unidade, copias FROM guardado_unidades WHERE maquina <> %s AND chave = ANY(%s)",
                          (maquina, list({m[2] for m in memb}))).fetchall()
    except _falhas() as e:  # sem banco, valem as cópias dos índices
        log.warning("índice central fora: %s: %s", type(e).__name__, str(e)[:160])
        return None
    finally:
        if proprio and pg is not None:
            pg.close()
    base = A.cache_frio() / "central"
    base.mkdir(parents=True, exist_ok=True)
    for velho in base.glob("*.db"):
        try:
            if time.time() - velho.stat().st_mtime > 3600:
                velho.unlink(missing_ok=True)
        except FileNotFoundError:           # outro trabalhador o tirou entre a listagem e a consulta (29/12/2026)
            continue
    fd, nome = tempfile.mkstemp(suffix=".db", dir=base)
    os.close(fd)
    con = sqlite3.connect(nome)
    try:
        # o arquivo é descartável: 1º/01/2027, no it-campo, esperar o disco a cada tabela custava de 0,07 a 5,1 s, três vezes por documento
        con.execute("PRAGMA synchronous = OFF")
        con.execute("PRAGMA journal_mode = MEMORY")
        con.executescript(A.ESQUEMA)
        for u, cs in unid:
            for tabela, linha in [("unidades", u), *(("copias", c) for c in cs)]:
                con.execute(f"INSERT OR IGNORE INTO {tabela}({', '.join(linha)}) VALUES({','.join('?' * len(linha))})",
                            list(linha.values()))
        con.executemany("INSERT OR IGNORE INTO membros VALUES(?,?,?,?,?,?,?,?,?)", memb)
        con.commit()
    finally:
        con.close()
    return Path(nome)


def main(argv=None) -> int:
    from compliance_agent import armazenamento as A
    ap = argparse.ArgumentParser(description="Índice único do armazenamento no PostgreSQL")
    ap.add_argument("acao", choices=["publicar"])
    ap.add_argument("--segundos", type=float, default=240)
    a = ap.parse_args(argv)
    r = publicar(A.conectar(), A.maquina(), a.segundos)
    print("indice_central: " + json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
