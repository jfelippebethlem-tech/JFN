# -*- coding: utf-8 -*-
"""Alívio de disco do nó: apaga do cache de captura o PDF que JÁ TEM cópia conferida no arquivo frio.

12/12/2026 (dono: «automatize isso. nada é pra ficar sem storage»): o disco da VM-2 chegou a 100% (o PG parou de
aceitar conexão) com 101 GB de PDF em `data/sei_cache`. Um terço era DUPLICATA byte a byte de documento que outro nó
capturou e o E7 já arquivou no HD2 (`arquivamento`: cópias ok, apagado) — o E7 só apaga o arquivo do nó que arquivou,
e a cópia deste nó ficava para sempre. Aqui: md5 + tamanho iguais aos de um `arquivamento` com TODA cópia «ok» ⇒ o
local sai (quem precisar acha pelo sha em `binario_onde`/porta única). Nada é enviado; nada sem cópia é tocado.

    python -m tools.alivio_disco --ensaio                 # só conta
    python -m tools.alivio_disco --aplicar --se-precisar 80 [--ate 70]

rc 0 = rodou (ou não precisava); rc 75 = não mediu (PG ou pasta ausentes) — pular não é concluir.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CACHE = RAIZ / "data" / "sei_cache"
NOS = ("vm1", "vm2", "vm3", "itcampo")
DIARIO = RAIZ / "data" / "logs" / "alivio_disco.jsonl"
# 16/12/2026 (medido): 21 arquivos liberados em 15 min — todo ciclo recomeçava do mais antigo e recalculava o md5 dos
# PDFs SEM cópia (o tamanho quase sempre bate com algum dos 173 mil arquivados): dezenas de GB relidos por hora para
# nada. O md5 fica guardado por caminho + tamanho + mtime; arquivo mudado é recalculado.
MEMO = RAIZ / "data" / "alivio_md5.db"
IDADE_MIN_S = 6 * 3600                     # captura em curso não é candidata
# 27/12/2026: a VM-2 recebeu 28 GB de PDF trazido em 6 h e, com a carência de 6 h, o alívio não achava o que tirar: 95%
# de disco e a máquina parada no freio. Cópia TRAZIDA tem o original em outro nó; com o disco apertado basta passar do
# trabalho mais longo que a lê (3.660 s).
IDADE_TRAZIDA_APERTADO_S = 4500
DISCO_APERTADO_PCT = 75.0


def disco_pct(alvo: Path = RAIZ) -> float:
    u = shutil.disk_usage(alvo)
    return 100.0 * u.used / u.total


def md5_arquivo(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def abrir_memo(caminho: Path = MEMO) -> sqlite3.Connection:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    m = sqlite3.connect(caminho)
    m.execute("CREATE TABLE IF NOT EXISTS md5 (caminho TEXT PRIMARY KEY, bytes INTEGER, mtime REAL, md5 TEXT)")
    return m


def md5_memo(memo: sqlite3.Connection | None, p: Path, tam: int, mtime: float) -> str:
    if memo is None:
        return md5_arquivo(p)
    r = memo.execute("SELECT md5 FROM md5 WHERE caminho = ? AND bytes = ? AND mtime = ?", (str(p), tam, mtime)).fetchone()
    if r:
        return r[0]
    h = md5_arquivo(p)
    with memo:
        memo.execute("INSERT OR REPLACE INTO md5 VALUES (?, ?, ?, ?)", (str(p), tam, mtime, h))
    return h


def arquivados(con) -> dict[tuple[str, int], str]:
    """(md5, bytes) → chave da cópia, só de arquivamento apagado na origem com TODAS as cópias «ok»."""
    out = {}
    for md5, tam, chave, copias in con.execute(
            "SELECT md5, bytes, chave, copias FROM public.arquivamento WHERE apagado AND md5 IS NOT NULL"):
        c = copias if isinstance(copias, dict) else json.loads(copias or "{}")
        if c and all(v == "ok" for v in c.values()):
            out[(md5, int(tam))] = chave
    return out


# 01/01/2027: recaptura grava outro documento no mesmo `030.pdf`; a linha antiga dizia que o original «segue na origem», e a cópia
# boa daqui era apagada. Endereço só vale se ninguém foi registrado depois naquele caminho.
_ORIGEM_VALE = ("NOT EXISTS (SELECT 1 FROM public.binario_onde n WHERE n.caminho = o.caminho AND n.no = o.no "
                "AND n.sha256 <> o.sha256 AND n.visto_em > o.visto_em)")


def trazidas(con, no: str) -> dict[str, str]:
    """caminho → sha256 das cópias que ESTE nó trouxe de outro (15/12/2026: a captura do it-campo deixou de ser espelhada
    na VM-2; o E4–E7 de outro nó traz a pasta da origem e a cópia ficava para sempre). Só conta como trazida a cópia cujo
    sha tem registro `e3` (a captura original) em OUTRO nó — o original segue lá e o índice aponta para ele."""
    return {c: s for c, s in con.execute(
        "SELECT b.caminho, b.sha256 FROM public.binario_onde b WHERE b.no = %s AND b.fonte <> 'e3' AND EXISTS ("
        "SELECT 1 FROM public.binario_onde o WHERE o.sha256 = b.sha256 AND o.no <> b.no AND o.fonte = 'e3' AND "
        + _ORIGEM_VALE + ")", (no,))}


def originais(con, no: str) -> dict[str, tuple[str, int]]:
    """caminho relativo a `sei_cache` → (sha256, bytes) das capturas ORIGINAIS (`e3`) de OUTROS nós. 16/12/2026
    (medido): até ae6c6038 trazer um documento copiava a PASTA inteira da captura (até 955 arquivos) e só o documento
    pedido entrava no índice — 8.724 PDFs (10,8 GB) da VM-1 sem registro, que o alívio contava como «sem cópia»."""
    out = {}
    for cam, sha, b in con.execute("SELECT o.caminho, o.sha256, o.bytes FROM public.binario_onde o WHERE o.fonte = 'e3' AND o.no <> %s "
                                   "AND " + _ORIGEM_VALE, (no,)):
        i = cam.find("sei_cache/")
        if i >= 0:
            out[cam[i + len("sei_cache/"):]] = (sha, int(b or 0))
    return out


def sha256_arquivo(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def candidatos(cache: Path, idade_s: float | None = None, agora: float | None = None):
    agora = agora or time.time()
    arqs = []
    # 16/12/2026: o HTML da captura (documento interno do SEI) também vinha com a pasta inteira — 16.256 (3,14 GB)
    # na VM-1 iguais ao original de outro nó; sai pelas mesmas regras do PDF
    for p in [*cache.glob("integra_*/*.pdf"), *cache.glob("integra_*/*.html")]:
        try:
            st = p.stat()
        except OSError:
            continue
        if p.is_symlink() or agora - st.st_mtime < (IDADE_MIN_S if idade_s is None else idade_s):
            continue
        arqs.append((st.st_mtime, st.st_size, p))
    return sorted(arqs)                     # o mais antigo primeiro


def rodar(con, cache: Path, aplicar: bool, ate_pct: float | None, diario: Path = DIARIO, pct=disco_pct,
          trazida: dict[str, str] | None = None, no: str | None = None, memo: sqlite3.Connection | None = None,
          con_bo=None, origem: dict[str, tuple[str, int]] | None = None) -> dict:
    """`con_bo`: conexão no esquema dos estágios (onde mora `binario_onde`). 16/12/2026: o `esquecer` ia pela conexão
    do fluxo (search_path = fluxo), estourava DEPOIS do unlink e derrubava a rodada — 1 arquivo por rodada, 6 falhas em
    24 h, e a linha do índice apontando para o que não existia mais."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    con_bo = con_bo or con
    copia = arquivados(con)
    tamanhos = {t for _, t in copia}
    trazida, origem = trazida or {}, origem or {}
    r = {"vistos": 0, "com_copia": 0, "apagados": 0, "bytes": 0, "sem_copia": 0, "trazidas": 0, "esquecidas": 0,
         "trazidas_sem_registro": 0}
    if aplicar:                                   # cópia trazida que já não existe aqui: o índice deixa de apontar
        for cam, sha in list(trazida.items()):
            if not Path(cam).exists():
                BO.esquecer(con_bo, sha, no, cam)
                r["esquecidas"] += 1
    carencia = min(IDADE_MIN_S, IDADE_TRAZIDA_APERTADO_S) if pct(cache) >= DISCO_APERTADO_PCT else IDADE_MIN_S
    diario.parent.mkdir(parents=True, exist_ok=True)
    with open(diario, "a", encoding="utf-8") as log:
        for mtime, tam, p in candidatos(cache, carencia):
            if aplicar and ate_pct is not None and r["vistos"] % 200 == 0 and pct(cache) <= ate_pct:
                break
            r["vistos"] += 1
            sha = trazida.get(str(p.resolve()))
            orig = origem.get(str(p.relative_to(cache))) if sha is None else None
            if orig is not None and orig[1] == tam:   # sem registro aqui: só sai se for o MESMO conteúdo do original
                try:
                    sha = orig[0] if sha256_arquivo(p) == orig[0] else None
                except OSError:
                    sha = None
                if sha is not None:
                    r["trazidas_sem_registro"] += 1
            if sha is not None:                   # cópia trazida de outro nó: o original segue na origem (índice)
                # a idade é a da CHEGADA a este disco (ctime): o rsync preserva o mtime da captura na origem
                try:
                    if time.time() - p.stat().st_ctime < carencia:
                        continue
                except FileNotFoundError:         # 27/12/2026: o arquivamento tirou o arquivo no meio e derrubava a rodada
                    continue
                r["trazidas"] += 1
                r["bytes"] += tam
                if aplicar:
                    log.write(json.dumps({"em": time.strftime("%Y-%m-%d %H:%M:%S"), "arquivo": str(p), "sha256": sha,
                                          "bytes": tam, "copia": "origem (binario_onde e3)"}, ensure_ascii=False) + "\n")
                    log.flush()
                    p.unlink(missing_ok=True)
                    BO.esquecer(con_bo, sha, no, p.resolve())
                    r["apagados"] += 1
                continue
            if time.time() - mtime < IDADE_MIN_S:  # o que não é cópia trazida segue com a carência inteira
                continue
            if tam not in tamanhos:
                r["sem_copia"] += 1
                continue
            try:
                md5 = md5_memo(memo, p, tam, mtime)
            except OSError:
                continue
            chave = copia.get((md5, tam))
            if chave is None:
                r["sem_copia"] += 1
                continue
            r["com_copia"] += 1
            r["bytes"] += tam
            if aplicar:
                log.write(json.dumps({"em": time.strftime("%Y-%m-%d %H:%M:%S"), "arquivo": str(p), "md5": md5,
                                      "bytes": tam, "copia": chave}, ensure_ascii=False) + "\n")
                log.flush()
                p.unlink(missing_ok=True)
                if memo is not None:
                    with memo:
                        memo.execute("DELETE FROM md5 WHERE caminho = ?", (str(p),))
                r["apagados"] += 1
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--ensaio", action="store_true")
    g.add_argument("--aplicar", action="store_true")
    ap.add_argument("--se-precisar", type=float, default=None, help="só age com o disco neste %% ou acima")
    ap.add_argument("--ate", type=float, default=None, help="para quando o disco chegar a este %%")
    a = ap.parse_args(argv)
    antes = disco_pct()
    if a.se_precisar is not None and antes < a.se_precisar:
        print(json.dumps({"disco_pct": round(antes, 1), "agiu": False, "motivo": f"abaixo de {a.se_precisar:g}%"}))
        return 0
    if not CACHE.is_dir():
        print(json.dumps({"erro": f"pasta ausente: {CACHE}"}))
        return 75
    import psycopg
    from compliance_agent.fluxo import fila
    try:
        con = fila.conectar()
    except (psycopg.Error, OSError, KeyError, RuntimeError) as e:   # sem PG não sei o que tem cópia: não mediu
        print(json.dumps({"erro": f"PG inacessível: {type(e).__name__}"}))
        return 75
    from compliance_agent.aplicacao.estagios import arvore, binario_onde as BO
    no = BO.no_atual()
    # 22/12/2026: rodado à mão sem JFN_NO, o nó virava o hostname («jfn-vm3» ≠ «vm3»), a máquina não se reconhecia e as
    # capturas ORIGINAIS dela (83 GB) entravam como «cópia de outro nó». Nó que o índice não conhece não apaga nem conta.
    if no not in NOS:
        print(json.dumps({"erro": f"nó desconhecido: {no!r} — defina JFN_NO ({', '.join(NOS)})"}, ensure_ascii=False))
        return 75
    con_bo = arvore.conectar()                    # esquema dos estágios (binario_onde)
    r = rodar(con, CACHE, a.aplicar, a.ate, trazida=trazidas(con, no), no=no, memo=abrir_memo(), con_bo=con_bo,
              origem=originais(con, no))
    print(json.dumps({"disco_pct_antes": round(antes, 1), "disco_pct_depois": round(disco_pct(), 1), "agiu": a.aplicar,
                      **r, "gb": round(r["bytes"] / 1e9, 2)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
