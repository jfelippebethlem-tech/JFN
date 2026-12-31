# -*- coding: utf-8 -*-
"""As nuvens se esvaziam no HD2 quando o it-campo está ligado (dono, 28/12/2026: «quando o it campo voltar, tem que esvaziar o
drive e jogar tudo do sistema no hd2 também automaticamente» e «todos os drives devem fazer o mesmo»).

Com o it-campo desligado, o que sobe vai ao Drive; na volta, três passos, cada um com quem tem a prova:
  1. `copiar`  (it-campo) traz da nuvem ao HD2 o que algum índice referencia, confere o md5 e anota em `externos`;
  2. `adotar`  (cada máquina, no próprio índice) passa a apontar para o HD2 e marca a cópia da nuvem como 'movida';
  3. `apagar`  (it-campo) tira da nuvem só o que nenhum índice usa mais, relendo antes o md5 do arquivo no HD2.
O insubstituível fica SEMPRE com uma cópia fora do HD2, que é um disco só. O `backup_db` segue no rodízio próprio (`podar`),
e arquivo que nenhum índice conhece não é tocado: pode ser do dono.

    python -m compliance_agent.nuvens_para_hd2 [--aplicar] [--horas 0.75]
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from compliance_agent import adotar_soltos
from compliance_agent import armazenamento as A

ORIGEM = "mudou:hd2"
FICAM = ("backup_db",)
LOTE_ARQ, LOTE_BYTES = 1000, 2_000_000_000
LEITORES, BLOCO, PEQUENO = 8, 1 << 20, 16_000_000
RITMO = ("--tpslimit", "10")                 # o Drive do it-campo tem cliente próprio; o 4 geral é do cliente compartilhado
OUTRAS = ("vm1", "vm2", "vm3")


def _nuvens() -> list[str]:
    return [n for n, c in A.NUVENS["remotos"].items() if c.get("tipo") != "local"]


def _disco(rel: str) -> Path:
    d = next(d for d in A.NUVENS["discos_inteiros"] if d["nome"] == "hd2")
    return Path(d["raiz_local"]) / "porta" / rel


def _abrir(db: Path) -> sqlite3.Connection:
    if Path(db).resolve().parent == A.dir_indices_outros().resolve():
        return A.conectar(db)                 # cópia do índice de outra máquina: sem diário ao lado (29/12/2026)
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=60)
    c.row_factory = sqlite3.Row
    return c


def pendentes() -> list[dict]:
    """O que ainda está em nuvem, sem repetir endereço; o maior primeiro, que é o que abre espaço. Entra também o que já tem cópia no
    HD2 no mesmo caminho (8,5 GB em 28/12/2026): só falta conferir e soltar a da nuvem."""
    marcas = ",".join("?" * len(FICAM))
    achados: dict[str, dict] = {}
    for db in A.bancos():
        c = _abrir(db)
        try:
            for r in c.execute(
                    "SELECT k.url, k.destino, u.md5, u.bytes FROM copias k JOIN unidades u USING(chave) WHERE k.status='ok' "
                    f"AND u.md5 IS NOT NULL AND u.classe NOT IN ({marcas}) AND NOT EXISTS (SELECT 1 FROM copias h WHERE "
                    "h.chave=k.chave AND h.destino='hd2' AND h.status='ok' AND h.url<>'hd2:' || substr(k.url, instr(k.url, ':') + 1))", FICAM):
                frio = A.DESTINOS.get(r["destino"], "").rstrip("/") + "/"
                if r["destino"] in _nuvens() and frio != "/" and (r["url"] or "").startswith(frio):
                    achados[r["url"]] = {**dict(r), "rel": r["url"][len(frio):], "base": frio.rstrip("/")}
        finally:
            c.close()
    return sorted(achados.values(), key=lambda x: -int(x["bytes"] or 0))


def _md5(p: Path) -> str:
    """No HD2 (disco USB, lido ao mesmo tempo por outros trabalhos) um leitor só fazia 0,6 a 0,8 MB/s e oito pedidos seguidos juntos,
    5,3 a 7,7 (28/12/2026)."""
    m, n = hashlib.md5(), p.stat().st_size
    with A._vez_no_hd(p), open(p, "rb") as f:          # divide as vagas do disco com quem lê os pacotes
        if n <= PEQUENO:
            m.update(f.read())
            return m.hexdigest()
        with ThreadPoolExecutor(LEITORES) as ex:
            for o in range(0, n, LEITORES * BLOCO):
                for b in ex.map(lambda k: os.pread(f.fileno(), BLOCO, k), range(o, min(n, o + LEITORES * BLOCO), BLOCO)):
                    m.update(b)
    return m.hexdigest()


def _confere(p: Path, md5: str, nbytes: int) -> bool:
    return p.is_file() and p.stat().st_size == int(nbytes) and _md5(p) == md5


def _em_paralelo(fn, itens: list[dict]) -> list:
    """Os pequenos vão juntos; o grande já usa os leitores todos, e vai sozinho."""
    n = LEITORES if all(int(x["bytes"]) <= PEQUENO for x in itens) else 1
    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(fn, itens))


def _gravar(origem: Path, x: dict) -> bool:
    """Do disco rápido ao HD2: grava com outro nome, relê do HD2 e só então dá o nome certo."""
    p = _disco("frio/" + x["rel"])
    parcial = p.with_name(p.name + ".parcial")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(origem, "rb") as de, open(parcial, "wb") as para:
            shutil.copyfileobj(de, para, 4 << 20)
            para.flush()
            os.fsync(para.fileno())
        if not _confere(parcial, x["md5"], x["bytes"]) or p.exists():
            return False
        os.utime(parcial, ns=(origem.stat().st_mtime_ns,) * 2)
        parcial.rename(p)
        return True
    except OSError as e:
        print(f"HD2: {p}: {e}", file=sys.stderr)
        return False
    finally:
        with contextlib.suppress(OSError):
            parcial.unlink(missing_ok=True)      # só o pedaço desta gravação; com sucesso já mudou de nome


def _anotar(con: sqlite3.Connection, x: dict, ciclo: str) -> None:
    con.execute("INSERT OR REPLACE INTO externos VALUES(?,?,?,?,?,?,?,?)",
                (ORIGEM, x["url"], A.url("hd2", x["rel"]), "md5", x["md5"], x["bytes"], A.agora(), "copiado"))
    A.journal(con, "mudar_para_hd2", x["url"], f"md5 {x['md5']} conferido no HD2", ciclo)


def _ligadas(rc: A.Rclone) -> set[str]:
    """As nuvens que esta máquina tem configuradas; sem resposta do rclone, todas."""
    r = rc._run(["listremotes"], timeout=60)
    return {n.strip().rstrip(":") for n in (r.stdout or "").splitlines() if n.strip()} if r.returncode == 0 else set(_nuvens())


def copiar(con: sqlite3.Connection, rc: A.Rclone, ate: float, ciclo: str) -> dict:
    """Baixa no disco rápido, confere, grava no HD2 e relê uma vez. O mesmo arquivo em duas nuvens é copiado uma vez só."""
    out = {"copiados": 0, "bytes": 0, "recusas": [], "outro_no_lugar": 0}
    ja = {r[0] for r in con.execute("SELECT caminho_original FROM externos WHERE origem=?", (ORIGEM,))}
    ligadas = _ligadas(rc)
    irmaos: dict[tuple, list[dict]] = {}
    for x in pendentes():
        if x["url"] not in ja and x["destino"] in ligadas:
            irmaos.setdefault((x["rel"], x["md5"]), []).append(x)
    grupos: dict[str, list[dict]] = {}
    for xs in irmaos.values():
        x = min(xs, key=lambda k: k["destino"] != A.NUVENS["principal"])
        grupos.setdefault(x["base"], []).append(x)

    def feito(x: dict) -> None:
        for y in irmaos[(x["rel"], x["md5"])]:
            _anotar(con, y, ciclo)
        out["copiados"] += 1
    for base, itens in grupos.items():
        fila = deque(itens)
        while fila and time.time() < ate:
            lote, soma = [], 0
            while fila and len(lote) < LOTE_ARQ and (not lote or soma + int(fila[0]["bytes"]) <= LOTE_BYTES):
                x = fila.popleft()
                p = _disco("frio/" + x["rel"])
                if not p.exists():
                    lote.append(x)
                    soma += int(x["bytes"])
                elif _confere(p, x["md5"], x["bytes"]):      # nunca grava por cima: ou é o mesmo, ou o da nuvem fica onde está
                    feito(x)
                else:
                    out["outro_no_lugar"] += 1
                if time.time() >= ate:
                    break
            if not lote:
                continue
            with tempfile.TemporaryDirectory(dir=A._tmp_base()) as td:
                _, err = rc.copiar_lote(base, td, [(x["rel"], int(x["bytes"])) for x in lote], extra=RITMO)
                vieram = [x for x in lote if _confere(Path(td) / x["rel"], x["md5"], x["bytes"])]     # o rc não é prova
                bons = [x for x, ok in zip(vieram, _em_paralelo(lambda x: _gravar(Path(td) / x["rel"], x), vieram)) if ok]
            for x in bons:
                feito(x)
            out["bytes"] += sum(int(x["bytes"]) for x in bons)
            if not bons:                     # cota do dia, nuvem fora ou disco cheio: a próxima rodada tenta de novo
                out["recusas"].append(f"{base}: {err[-200:] or 'nada passou na conferência do HD2'}")
                break
    return out


def _arquivo_mudancas() -> Path:
    return A.dir_indices_outros().parent / "mudou_hd2.db"


def publicar_mudancas(con: sqlite3.Connection, rc: A.Rclone) -> str:
    """O que as outras máquinas têm de adotar, num arquivo pequeno. Pelo índice inteiro (2,6 GB) cada rodada gastava 9 min e o HD2,
    e as máquinas só o buscavam de 6 em 6 horas."""
    p = _arquivo_mudancas()
    p.unlink(missing_ok=True)
    c = sqlite3.connect(p)
    try:
        c.executescript(A.ESQUEMA)
        c.executemany("INSERT INTO externos VALUES(?,?,?,?,?,?,?,?)", [tuple(r) for r in con.execute(
            "SELECT * FROM externos WHERE origem=? AND status='copiado'", (ORIGEM,))])
        c.commit()
    finally:
        c.close()
    ok, err = rc.enviar(p, f"{A.INDICE_REMOTO[A.NUVENS['principal']]}/{p.name}")
    return "ok" if ok else f"falhou: {err[-200:]}"


def buscar_mudancas(rc: A.Rclone) -> bool:
    """Nas outras máquinas, a cada hora. True = o it-campo espera o índice desta máquina para apagar: exportar ainda que nada mude aqui."""
    if A.maquina() == "itcampo":
        return False
    p = _arquivo_mudancas()
    visto = p.with_suffix(".visto")
    ok, _ = rc.baixar(f"{A.INDICE_REMOTO[A.NUVENS['principal']]}/{p.name}", p)
    if not ok or (visto.exists() and visto.read_text() == str(p.stat().st_mtime_ns)):
        return False
    c = _abrir(p)
    try:
        return c.execute("SELECT 1 FROM externos LIMIT 1").fetchone() is not None
    finally:
        c.close()


def marcar_visto() -> None:
    """Depois de exportar o índice: a mesma lista não pede outra exportação."""
    p = _arquivo_mudancas()
    if p.exists():
        p.with_suffix(".visto").write_text(str(p.stat().st_mtime_ns))


def adotar(con: sqlite3.Connection, ciclo: str = "") -> dict:
    """No índice DESTA máquina: o que o it-campo pôs no HD2, com o mesmo md5, passa a ser lido de lá."""
    out = {"adotadas": 0, "movidas": 0}
    for db in [*A.bancos(), *(p for p in [_arquivo_mudancas()] if p.exists())]:
        c = _abrir(db)
        try:
            mudou = {r["caminho_original"]: r for r in c.execute("SELECT * FROM externos WHERE origem=?", (ORIGEM,))}
        finally:
            c.close()
        if not mudou:
            continue
        for r in con.execute("SELECT k.chave, k.destino, k.url, u.md5, u.bytes, u.natureza, u.classe FROM copias k JOIN unidades u "
                             "USING(chave) WHERE k.status='ok' AND k.destino<>'hd2' ORDER BY k.destino<>?",
                             (A.NUVENS["principal"],)).fetchall():
            m = mudou.get(r["url"])
            if not m or m["hash"] != r["md5"] or int(m["bytes"]) != int(r["bytes"]) or r["classe"] in FICAM:
                continue
            oks = {k["destino"] for k in con.execute("SELECT destino FROM copias WHERE chave=? AND status='ok'", (r["chave"],))}
            if "hd2" not in oks:
                con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (r["chave"], "hd2", m["onde"], "ok", "md5", r["md5"], r["bytes"], m["em"], m["em"], None,
                             f"veio de {r['destino']}"))
                out["adotadas"] += 1
            if r["natureza"] == "reobtivel" or oks - {"hd2", r["destino"]}:
                con.execute("UPDATE copias SET status='movida', detalhe=? WHERE chave=? AND destino=?",
                            (f"no HD2 desde {m['em']}", r["chave"], r["destino"]))
                A.journal(con, "movida", r["url"], f"→ {m['onde']}", ciclo)
                out["movidas"] += 1
        con.commit()
    return out


def _usados() -> tuple[set[str], float]:
    """Os endereços que algum índice ainda usa e a idade do índice mais velho entre as outras máquinas (0 = falta algum).
    Pela data do ARQUIVO, que é absoluta: o relógio das VMs está em UTC e o do it-campo, em Brasília."""
    usados: set[str] = set()
    datas = {}
    for db in A.bancos():
        if Path(db).resolve() != A.caminho_indice().resolve():
            datas[Path(db).stem] = Path(db).stat().st_mtime
        c = _abrir(db)
        try:
            usados |= {r[0] for r in c.execute("SELECT url FROM copias WHERE status<>'movida'")}
        finally:
            c.close()
    return usados, min(datas.get(m, 0.0) for m in OUTRAS)


def apagar(con: sqlite3.Connection, rc: A.Rclone, ate: float, ciclo: str) -> dict:
    out = {"apagados": 0, "bytes": 0, "esperam": 0, "falhas": []}
    usados, indices_de = _usados()
    filas: dict[str, deque] = {}
    for r in con.execute("SELECT * FROM externos WHERE origem=? AND status='copiado' ORDER BY bytes DESC", (ORIGEM,)).fetchall():
        if r["caminho_original"] in usados or indices_de <= dt.datetime.fromisoformat(r["em"]).timestamp():
            out["esperam"] += 1              # alguém ainda lê da nuvem, ou o índice dele é de antes da mudança
        else:
            filas.setdefault(A.nome_remoto(r["caminho_original"]), deque()).append(r)
    for nome, fila in filas.items():
        base = A.DESTINOS[nome].rstrip("/")
        while fila and time.time() < ate:
            lote, soma = [], 0
            while fila and len(lote) < LOTE_ARQ and (not lote or soma + int(fila[0]["bytes"]) <= LOTE_BYTES):
                lote.append(fila.popleft())
                soma += int(lote[-1]["bytes"])
            bons = []
            for r, ok in zip(lote, _em_paralelo(lambda r: _confere(_disco(r["onde"].partition(":")[2]), r["hash"], r["bytes"]), lote)):
                if ok:
                    bons.append(r)
                    A.journal(con, "apagar_movido", r["caminho_original"],
                              f"md5 {r['hash']} · {r['bytes']} B · fica {r['onde']}", ciclo)
                else:
                    out["falhas"].append(f"{r['onde']}: não confere no HD2; a nuvem fica")
            if not bons:
                continue
            extra = (*RITMO, *(A.NUVENS["remotos"][nome].get("sem_lixeira_flags") or []))
            ok, msg = rc.apagar_lote(base, [r["caminho_original"][len(base) + 1:] for r in bons], extra)
            if not ok:                       # o que chegou a sair é ignorado na próxima tentativa
                out["falhas"].append(f"{base}: {len(bons)} arquivo(s): {msg[-200:]}")
                break
            con.executemany("UPDATE externos SET status='apagado' WHERE origem=? AND caminho_original=?",
                            [(ORIGEM, r["caminho_original"]) for r in bons])
            con.commit()
            out["apagados"] += len(bons)
            out["bytes"] += sum(int(r["bytes"]) for r in bons)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Esvazia as nuvens no HD2 (só no it-campo)")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--horas", type=float, default=0.75)
    a = ap.parse_args(argv)
    if A.maquina() != "itcampo":
        print(json.dumps({"erro": "só no it-campo, onde o HD2 está ligado"}, ensure_ascii=False))
        return 2
    if not _disco("frio").is_dir():
        print(json.dumps({"erro": "HD2 não está montado"}, ensure_ascii=False))
        return 2
    con, rc = A.conectar(), A.Rclone()
    esperam = con.execute("SELECT 1 FROM externos WHERE origem=? AND status='copiado' LIMIT 1", (ORIGEM,)).fetchone()
    # com cópia esperando para sair da nuvem, o índice das outras máquinas vale 1 h, não 6: é ele que solta o apagar
    if A.indices_velhos(3600 if esperam else A.INDICES_VELHOS_S):
        A.sincronizar_indices(rc)
    if not a.aplicar:
        p = pendentes()
        print(json.dumps({"pendentes": len(p), "gb": round(sum(int(x["bytes"]) for x in p) / 1e9, 1)}))
        return 0
    ciclo, ate = time.strftime("nuvens-hd2-%Y%m%d-%H%M%S"), time.time() + a.horas * 3600
    rel = {"adotar": adotar(con, ciclo), "apagar": apagar(con, rc, ate, ciclo), "copiar": copiar(con, rc, ate, ciclo)}
    rel["adotar_depois"] = adotar(con, ciclo)
    rel["soltos"] = adotar_soltos.adotar(con, ate, ciclo)
    if rel["copiar"]["copiados"] or rel["apagar"]["apagados"]:
        rel["mudancas"] = publicar_mudancas(con, rc)
    print(json.dumps(rel, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
