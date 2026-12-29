# -*- coding: utf-8 -*-
"""Inventário de TODO arquivo de cada nó (tabela `inventario_arquivo`, captura_007 — dono 29/11/2026: «faça índices
de tudo pra não se perder. monta second brain de tudo»).

A porta de armazenamento só sabe o que foi para a nuvem; o `binario_onde`, os PDFs capturados. O que vive SÓ num nó
(backup de banco, snapshot, base SQLite, log, planilha) não estava em índice nenhum: em 29/11 três cópias antigas da
fila de conferência na VM-1 guardavam 428 entradas dadas por perdidas. Agora cada nó varre as suas raízes, registra
caminho/tamanho/data e o sha256 dos bancos, backups e compactados (só quando o arquivo mudou); o que sumiu ganha
`sumido_em`. A busca (`buscar`) também entra no `armazenamento onde`, e `nota` regenera o resumo no vault
(~/vault/indices/ONDE-ESTA-TUDO.md), que o segundo cérebro (jfn-brain) indexa.

    python -m tools.inventario varrer --no vm1 --raiz ~
    python -m tools.inventario buscar conferencia_opus
    python -m tools.inventario nota
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import stat
import sys
import time
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# pastas que são instalação/cache regenerável, não dado do JFN
PULAR = {".git", ".venv", "venv", "node_modules", "__pycache__", ".npm", ".cargo", ".rustup", ".pytest_cache",
         ".mypy_cache", ".ruff_cache", "site-packages", ".gradle", "proc", ".nv", ".triton"}
PULAR_CAMINHO = (".cache/pip", ".cache/uv", ".cache/huggingface", ".cache/ms-playwright", ".local/share/uv",
                 ".local/lib", ".vscode-server", ".cursor-server", "snap/")
# o que merece sha256: bancos, backups, compactados, tabelas de dados
HASH_EXT = {".db", ".sqlite", ".sqlite3", ".gz", ".zst", ".xz", ".bz2", ".zip", ".tar", ".7z", ".parquet",
            ".duckdb", ".dump", ".bak", ".jsonl", ".csv", ".xlsx"}
TETO_HASH = 20 * 1024 ** 3            # acima de 20 GB não calcula (registra sem sha)
LOTE = 2000
DIAS_SEM_VER = 14
LEITORES = 8                          # consultas de arquivo ao mesmo tempo (ver `varrer`)


def _pula_pasta(raiz: str, nome: str) -> bool:
    if nome in PULAR:
        return True
    cam = f"{raiz}/{nome}/"
    return any(f"/{p}" in cam or cam.endswith(f"/{p.rstrip('/')}/") for p in PULAR_CAMINHO)


def merece_hash(p: Path) -> bool:
    suf = [s.lower() for s in p.suffixes]
    if "/JFN-Frio/porta/" in str(p):       # 29/12/2026: relia pacotes de 780 MB no disco disputado; o md5 deles está no índice da porta
        return False
    return bool(set(suf) & HASH_EXT) or ".bak" in p.name.lower()


class Pastas:
    """Pula a pasta cuja data não mudou. 29/12/2026: o HD2 tem 775 mil arquivos em 24 mil pastas; perguntar por arquivo passava das 4 h
    todo dia, a varredura era morta e recomeçava do zero, com o disco 100% ocupado e as filas à espera dele. A data da pasta
    muda quando entra ou sai arquivo; o que foi regravado no lugar aparece na releitura inteira, a cada 5 a 9 dias por pasta."""

    def __init__(self, arq: Path):
        self.arq, self.prontas, self.visitadas, self.vistas = arq, {}, set(), set()
        with contextlib.suppress(OSError, ValueError):
            self.mapa = json.loads(arq.read_text(encoding="utf-8"))
            return
        self.mapa = {}

    def andar(self, raiz: Path):
        pilha = [str(raiz)]
        while pilha:
            d = pilha.pop()
            try:
                mt = os.stat(d).st_mtime_ns
                self.vistas.add(d)
                ant = self.mapa.get(d)
                if ant and ant[0] == mt and time.time() - ant[1] < (5 + zlib.crc32(d.encode()) % 5) * 86400:
                    dirs = ant[2]
                else:
                    with os.scandir(d) as it:
                        itens = [(e.name, e.is_dir(follow_symlinks=False)) for e in it]
                    dirs = [n for n, pasta in itens if pasta and not _pula_pasta(d, n)]
                    yield d, [], [n for n, pasta in itens if not pasta]
                    self.prontas[d] = [mt, int(time.time()), dirs]
            except OSError:
                self.vistas.update(x for x in self.mapa if x == d or x.startswith(d + "/"))      # não respondeu não é sumiu
                continue
            pilha += [f"{d.rstrip('/')}/{n}" for n in dirs]

    def gravar(self) -> None:
        """Só depois de os arquivos dessas pastas estarem no banco: a varredura morta no meio continua daqui."""
        self.mapa.update(self.prontas)
        self.visitadas |= self.prontas.keys()
        self.prontas = {}
        self.arq.parent.mkdir(parents=True, exist_ok=True)
        (tmp := self.arq.with_suffix(".novo")).write_text(json.dumps(self.mapa, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.arq)

    def fechar(self) -> list[str]:
        """Pastas cujo conteúdo esta varredura sabe por inteiro: as relidas e as que deixaram de existir."""
        fora = self.mapa.keys() - self.vistas
        for d in fora:
            del self.mapa[d]
        self.gravar()
        return sorted(self.visitadas | fora)


def varrer(con, no: str, raizes: list[Path], log=print, hash_=None, reabrir=None, pastas: Pastas | None = None) -> dict:
    """Upsert de cada arquivo das raízes; sha só do que mudou (tamanho/data); o não visto ganha `sumido_em`.

    Memória limitada (9/12/2026): carregava o inventário INTEIRO do nó num dicionário antes de olhar o disco — com os
    1,95 milhão de linhas da VM-1 passou de 1 GB (o teto do recurso `disco`) e o job morreu por OOM em 6, 7, 8 e 9/12
    antes de gravar a 1ª linha. Agora compara lote a lote (só os caminhos do lote vêm do banco) e «sumido» é o que,
    sob as raízes, não foi visto nesta varredura (visto_em anterior ao início).

    `reabrir` devolve conexão nova: em 24/12/2026 ela se perdeu parada durante o sha e 2h20 de varredura foram embora."""
    import psycopg
    if hash_ is None:
        from compliance_agent.aplicacao.estagios.binario_onde import sha256_arquivo as hash_
    inicio = con.execute("SELECT clock_timestamp()").fetchone()[0]
    con.commit()
    r = {"arquivos": 0, "novos": 0, "mudados": 0, "hash": 0, "sumidos": 0, "erros": 0}
    pend: list[tuple[Path, os.stat_result]] = []
    t0 = time.time()

    def gravar():
        nonlocal con
        if not pend:
            return
        antes = {c: (b, m, s) for c, b, m, s in con.execute(
            "SELECT caminho, bytes, mtime, sha256 FROM inventario_arquivo WHERE no = %s AND caminho = ANY(%s)",
            (no, [str(p) for p, _ in pend]))}
        con.commit()          # não segura transação durante o sha, que em pacote de dezenas de GB leva horas
        lote = []
        for p, st in pend:
            cam = str(p)
            mtime = dt.datetime.fromtimestamp(int(st.st_mtime), dt.timezone.utc)
            ant = antes.get(cam)
            mudou = ant is None or ant[0] != st.st_size or ant[1] != mtime
            sha = None if ant is None else ant[2]
            if mudou:
                r["novos" if ant is None else "mudados"] += 1
                sha = None
                if merece_hash(p) and st.st_size <= TETO_HASH:
                    try:
                        sha = hash_(p)
                        r["hash"] += 1
                    except OSError:
                        r["erros"] += 1
            lote.append((no, cam, st.st_size, mtime, sha))
        for ultima in (reabrir is None, True):
            try:
                with con.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO inventario_arquivo(no, caminho, bytes, mtime, sha256, visto_em, sumido_em) "
                        "VALUES (%s,%s,%s,%s,%s,now(),NULL) ON CONFLICT (no, caminho) DO UPDATE SET bytes=excluded.bytes, "
                        "mtime=excluded.mtime, sha256=excluded.sha256, visto_em=now(), sumido_em=NULL", lote)
                con.commit()
                break
            except psycopg.OperationalError:          # o upsert se repete sem dano
                if ultima or not con.closed:
                    raise
                con = reabrir()
        pend.clear()

    def ver(p: Path) -> os.stat_result | None:
        with contextlib.suppress(OSError):
            return p.lstat()
        return None

    # 25/12/2026: o HD2 tem 744 mil arquivos e cada consulta espera a ponte do Windows; uma por vez, a varredura passava
    # das 4 h e era morta. Medido no HD2 em uso, em blocos nunca lidos: 5,6 e 9,1 ms uma a uma; 1,7 e 4,1 ms com 8.
    with ThreadPoolExecutor(LEITORES) as leitores:
        for d, dirs, nomes in (x for raiz in raizes for x in (pastas.andar(raiz) if pastas else os.walk(raiz))):
            dirs[:] = [x for x in dirs if not _pula_pasta(d, x)]
            caminhos = [Path(d) / nome for nome in nomes]
            for p, st in zip(caminhos, leitores.map(ver, caminhos)):
                if st is None:
                    r["erros"] += 1
                    continue
                # o lstat acima já diz se é arquivo comum: perguntar de novo (is_file, is_symlink) triplicava o tempo no HD2, que
                # fica atrás da ponte do Windows (28 → 9 ms por arquivo; a varredura de 4 h estourava o limite, 25/12/2026)
                if not stat.S_ISREG(st.st_mode):
                    continue
                r["arquivos"] += 1
                pend.append((p, st))
                if len(pend) >= LOTE:
                    gravar()
                    if pastas:
                        pastas.gravar()
                    log(f"  {no}: {r['arquivos']} arquivos ({time.time() - t0:.0f}s)")
    gravar()
    if pastas:
        r["pastas"], relidas = len(pastas.vistas), pastas.fechar()
        r["relidas"] = len(relidas)
        r["sumidos"] += con.execute(
            "UPDATE inventario_arquivo SET sumido_em = now() WHERE no = %s AND sumido_em IS NULL AND visto_em < %s "
            "AND regexp_replace(caminho, '/[^/]*$', '') = ANY(%s)", (no, inicio, relidas)).rowcount
    for x in [] if pastas else raizes:
        pre = str(x).rstrip("/") + "/"
        cur = con.execute("UPDATE inventario_arquivo SET sumido_em = now() WHERE no = %s AND sumido_em IS NULL "
                          "AND visto_em < %s AND left(caminho, %s) = %s", (no, inicio, len(pre), pre))
        r["sumidos"] += cur.rowcount
    # 21/12/2026: o HD1 (/mnt/d) saiu de uso em 5/12 e suas 413 mil linhas (237 GB) seguiam «vivas»: a raiz deixou de ser
    # varrida e ninguém as marcava. O que nenhuma varredura vê há DIAS_SEM_VER não existe mais para o índice.
    r["sumidos"] += con.execute("UPDATE inventario_arquivo SET sumido_em = now() WHERE no = %s AND sumido_em IS NULL "
                                "AND visto_em < now() - make_interval(days => %s)", (no, DIAS_SEM_VER)).rowcount
    con.commit()
    return r


def buscar(con, termo: str, limite: int = 200) -> list[dict]:
    """Por trecho do caminho/nome (sem caixa) ou sha256 exato; o que sumiu vem marcado."""
    termo = termo.strip()
    if len(termo) == 64 and all(c in "0123456789abcdef" for c in termo.lower()):
        rows = con.execute("SELECT no, caminho, bytes, mtime, sha256, sumido_em FROM inventario_arquivo "
                           "WHERE sha256 = %s ORDER BY sumido_em NULLS FIRST, mtime DESC LIMIT %s",
                           (termo.lower(), limite))
    else:
        rows = con.execute("SELECT no, caminho, bytes, mtime, sha256, sumido_em FROM inventario_arquivo "
                           "WHERE caminho ILIKE %s ORDER BY sumido_em NULLS FIRST, mtime DESC LIMIT %s",
                           (f"%{termo}%", limite))
    return [{"no": n, "caminho": c, "bytes": b, "mtime": m.isoformat(), "sha256": s,
             "sumido_em": su.isoformat() if su else None} for n, c, b, m, s, su in rows]


def _gb(b: int) -> str:
    return f"{b / 1024 ** 3:,.2f} GB".replace(",", "X").replace(".", ",").replace("X", ".")


def _n(x: int) -> str:
    return f"{x:,}".replace(",", ".")


def nota(con, destino: Path | None = None) -> Path:
    """Resumo por nó e por tipo no vault (o jfn-brain indexa a cada 10 min) — sempre REGENERADO, nunca empilhado."""
    destino = destino or Path.home() / "vault" / "indices" / "ONDE-ESTA-TUDO.md"
    por_no = con.execute("SELECT no, count(*), sum(bytes), max(visto_em) FROM inventario_arquivo "
                         "WHERE sumido_em IS NULL GROUP BY 1 ORDER BY 1").fetchall()
    tipos: dict[str, list] = defaultdict(list)
    for no, ext, n, b in con.execute(
            "SELECT no, lower(substring(caminho from '\\.([A-Za-z0-9]{1,8})$')) AS ext, count(*), sum(bytes) "
            "FROM inventario_arquivo WHERE sumido_em IS NULL GROUP BY 1, 2 ORDER BY 1, 4 DESC"):
        if len(tipos[no]) < 8:
            tipos[no].append((ext or "(sem extensão)", n, b))
    bancos = con.execute(
        "SELECT no, caminho, bytes, mtime FROM inventario_arquivo WHERE sumido_em IS NULL AND sha256 IS NOT NULL "
        "AND (caminho ~* '\\.(db|sqlite|duckdb|dump)(\\.gz|\\.zst)?$' OR caminho ~* '(bak|backup|snapshot)') "
        "ORDER BY bytes DESC LIMIT 40").fetchall()
    sumidos = con.execute("SELECT count(*) FROM inventario_arquivo WHERE sumido_em > now() - interval '8 days'"
                          ).fetchone()[0]
    L = ["---", "tipo: indice", "gerado_por: tools/inventario.py nota", "---", "",
         "# Onde está tudo — inventário de arquivos dos nós do JFN", "",
         f"> Gerado em {time.strftime('%d/%m/%Y %H:%M')} a partir da tabela `inventario_arquivo` (PG de evidências). "
         "Este arquivo é REGENERADO a cada varredura — não editar à mão.", "",
         "## 1. Como achar qualquer coisa", "",
         "| O que procuro | Comando |", "|---|---|",
         "| Qualquer arquivo (nome/trecho do caminho ou sha256) | `python -m tools.inventario buscar <termo>` |",
         "| O que foi para a nuvem (Drive/B2/R2/MEGA) e trazer de volta | `python -m compliance_agent.armazenamento onde <termo>` / `obter()` |",
         "| PDF capturado de um processo (por sha da versão) | tabela `binario_onde` (localizador busca sozinho) |",
         "| HD externo do it-campo | nó `itcampo-hd` neste inventário + `F:\\JFN-Frio\\_indice\\indice.jsonl` (HD2; o HD1/D: foi aposentado) |", "",
         "> Antes de dizer «não existe» ou «foi perdido»: consultar os três (inventário, armazenamento, binario_onde).", "",
         "## 2. Por nó", "", "| Nó | Arquivos | Tamanho | Última varredura |", "|---|---:|---:|---|"]
    L += [f"| {no} | {_n(n)} | {_gb(b or 0)} | {v:%d/%m/%Y %H:%M} |" for no, n, b, v in por_no]
    L += ["", "## 3. Tipos que mais pesam, por nó", ""]
    for no, lst in tipos.items():
        L += [f"**{no}**: " + " · ".join(f"{e} {_n(n)} ({_gb(b or 0)})" for e, n, b in lst), ""]
    L += ["## 4. Bancos, backups e snapshots (os 40 maiores, com sha256)", "",
          "| Nó | Caminho | Tamanho | Data |", "|---|---|---:|---|"]
    L += [f"| {no} | `{c}` | {_gb(b)} | {m:%d/%m/%Y} |" for no, c, b, m in bancos]
    L += ["", f"Arquivos que sumiram nos últimos 8 dias: **{_n(sumidos)}** "
          "(`SELECT * FROM inventario_arquivo WHERE sumido_em IS NOT NULL`).", ""]
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("\n".join(L), encoding="utf-8")
    return destino


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="inventario")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("varrer")
    v.add_argument("--no", required=True, help="vm1 | vm2 | vm3 | itcampo | itcampo-hd")
    v.add_argument("--raiz", action="append", required=True)
    v.add_argument("--so-pastas-mudadas", action="store_true", help="disco de agulha: pula a pasta cuja data não mudou")
    b = sub.add_parser("buscar")
    b.add_argument("termo")
    sub.add_parser("nota")
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import fatos as E8
    con = E8._conectar_captura({})
    try:
        if a.cmd == "varrer":
            print(f"inventario {a.no}:", varrer(con, a.no, [Path(os.path.expanduser(x)) for x in a.raiz],
                                                 log=lambda *x: print(*x, flush=True),    # sem isto o log parece parado
                                                 reabrir=lambda: E8._conectar_captura({}),
                                                 pastas=Pastas(Path.home() / ".zelador" / f"inventario-{a.no}.json")
                                                 if a.so_pastas_mudadas else None))
        elif a.cmd == "buscar":
            for x in buscar(con, a.termo):
                print(f"{x['no']:<11} {x['bytes']:>14,} {x['mtime'][:10]} {x['caminho']}"
                      + (f"  [sumiu {x['sumido_em'][:10]}]" if x["sumido_em"] else ""))
        else:
            print("nota:", nota(con))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
