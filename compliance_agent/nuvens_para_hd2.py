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
import datetime as dt
import json
import sqlite3
import sys
import time
from pathlib import Path

from compliance_agent import armazenamento as A

ORIGEM = "mudou:hd2"
FICAM = ("backup_db",)
LOTE_ARQ, LOTE_BYTES = 200, 5_000_000_000
OUTRAS = ("vm1", "vm2", "vm3")


def _nuvens() -> list[str]:
    return [n for n, c in A.NUVENS["remotos"].items() if c.get("tipo") != "local"]


def _disco(rel: str) -> Path:
    d = next(d for d in A.NUVENS["discos_inteiros"] if d["nome"] == "hd2")
    return Path(d["raiz_local"]) / "porta" / rel


def _abrir(db: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=60)
    c.row_factory = sqlite3.Row
    return c


def pendentes() -> list[dict]:
    """O que ainda está em nuvem e não está no HD2, sem repetir endereço; o maior primeiro, que é o que abre espaço."""
    marcas = ",".join("?" * len(FICAM))
    achados: dict[str, dict] = {}
    for db in A.bancos():
        c = _abrir(db)
        try:
            for r in c.execute(
                    "SELECT k.url, k.destino, u.md5, u.bytes FROM copias k JOIN unidades u USING(chave) WHERE k.status='ok' "
                    f"AND u.md5 IS NOT NULL AND u.classe NOT IN ({marcas}) AND NOT EXISTS (SELECT 1 FROM copias h WHERE "
                    "h.chave=k.chave AND h.destino='hd2' AND h.status='ok')", FICAM):
                frio = A.DESTINOS.get(r["destino"], "").rstrip("/") + "/"
                if r["destino"] in _nuvens() and frio != "/" and (r["url"] or "").startswith(frio):
                    achados[r["url"]] = {**dict(r), "rel": r["url"][len(frio):], "base": frio.rstrip("/")}
        finally:
            c.close()
    return sorted(achados.values(), key=lambda x: -int(x["bytes"] or 0))


def _confere(p: Path, md5: str, nbytes: int) -> bool:
    return p.is_file() and p.stat().st_size == int(nbytes) and A.hashes(p)[0] == md5


def _anotar(con: sqlite3.Connection, x: dict, ciclo: str) -> None:
    con.execute("INSERT OR REPLACE INTO externos VALUES(?,?,?,?,?,?,?,?)",
                (ORIGEM, x["url"], A.url("hd2", x["rel"]), "md5", x["md5"], x["bytes"], A.agora(), "copiado"))
    A.journal(con, "mudar_para_hd2", x["url"], f"md5 {x['md5']} conferido no HD2", ciclo)
    con.commit()


def copiar(con: sqlite3.Connection, rc: A.Rclone, ate: float, ciclo: str) -> dict:
    out = {"copiados": 0, "bytes": 0, "recusas": [], "outro_no_lugar": 0}
    ja = {r[0] for r in con.execute("SELECT caminho_original FROM externos WHERE origem=?", (ORIGEM,))}
    grupos: dict[str, list[dict]] = {}
    for x in pendentes():
        if x["url"] in ja:
            continue
        p = _disco("frio/" + x["rel"])
        if p.exists():                       # nunca grava por cima: ou é o mesmo arquivo, ou o da nuvem fica onde está
            if _confere(p, x["md5"], x["bytes"]):
                _anotar(con, x, ciclo)
                out["copiados"] += 1
            else:
                out["outro_no_lugar"] += 1
            continue
        grupos.setdefault(x["base"], []).append(x)
    for base, itens in grupos.items():
        while itens and time.time() < ate:
            lote, soma = [], 0
            while itens and len(lote) < LOTE_ARQ and (not lote or soma + int(itens[0]["bytes"]) <= LOTE_BYTES):
                lote.append(itens.pop(0))
                soma += int(lote[-1]["bytes"])
            _, err = rc.copiar_lote(base, A.DESTINOS["hd2"], [(x["rel"], int(x["bytes"])) for x in lote])
            bons = [x for x in lote if _confere(_disco("frio/" + x["rel"]), x["md5"], x["bytes"])]     # o rc não é prova
            for x in bons:
                _anotar(con, x, ciclo)
            out["copiados"] += len(bons)
            out["bytes"] += sum(int(x["bytes"]) for x in bons)
            if not bons:                     # cota do dia, nuvem fora ou disco cheio: a próxima rodada tenta de novo
                out["recusas"].append(f"{base}: {err[-200:]}")
                break
    return out


def adotar(con: sqlite3.Connection, ciclo: str = "") -> dict:
    """No índice DESTA máquina: o que o it-campo pôs no HD2, com o mesmo md5, passa a ser lido de lá."""
    out = {"adotadas": 0, "movidas": 0}
    for db in A.bancos():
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
    for r in con.execute("SELECT * FROM externos WHERE origem=? AND status='copiado' ORDER BY em", (ORIGEM,)).fetchall():
        if time.time() > ate:
            break
        if r["caminho_original"] in usados or indices_de <= dt.datetime.fromisoformat(r["em"]).timestamp():
            out["esperam"] += 1              # alguém ainda lê da nuvem, ou o índice dele é de antes da mudança
            continue
        nome = A.nome_remoto(r["caminho_original"])
        if not _confere(_disco(r["onde"].partition(":")[2]), r["hash"], r["bytes"]):
            out["falhas"].append(f"{r['onde']}: não confere no HD2; a nuvem fica")
            continue
        A.journal(con, "apagar_movido", r["caminho_original"], f"md5 {r['hash']} · {r['bytes']} B · fica {r['onde']}", ciclo)
        con.commit()
        ok, msg = rc.apagar(r["caminho_original"], tuple(A.NUVENS["remotos"][nome].get("sem_lixeira_flags") or []))
        if not ok and "object not found" not in msg:
            out["falhas"].append(f"{r['caminho_original']}: {msg[:200]}")
            continue
        con.execute("UPDATE externos SET status='apagado' WHERE origem=? AND caminho_original=?", (ORIGEM, r["caminho_original"]))
        con.commit()
        out["apagados"] += 1
        out["bytes"] += int(r["bytes"])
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
    if A.indices_velhos():
        A.sincronizar_indices()
    if not a.aplicar:
        p = pendentes()
        print(json.dumps({"pendentes": len(p), "gb": round(sum(int(x["bytes"]) for x in p) / 1e9, 1)}))
        return 0
    con, rc = A.conectar(), A.Rclone()
    ciclo, ate = time.strftime("nuvens-hd2-%Y%m%d-%H%M%S"), time.time() + a.horas * 3600
    rel = {"adotar": adotar(con, ciclo), "apagar": apagar(con, rc, ate, ciclo), "copiar": copiar(con, rc, ate, ciclo)}
    rel["adotar_depois"] = adotar(con, ciclo)
    if rel["copiar"]["copiados"] or rel["apagar"]["apagados"]:
        rel["indice"] = A.exportar_indice(con, rc)
    print(json.dumps(rel, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
