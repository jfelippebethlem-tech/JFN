# -*- coding: utf-8 -*-
"""Reindexa a porta única depois da cópia HD1 → HD2 (5/12/2026, `deploy/itcampo/hd1_para_hd2.py`).

Dono 5/12: «tem que reindexar tudo pro sistema saber onde os arquivos todos foram parar». A cópia nunca apaga o HD1;
aqui só se ACRESCENTA ao índice: cada cópia `hd` (D:/JFN-Frio/porta/…) cujo arquivo o manifesto da cópia diz
`copiado`/`ja_igual` com o MESMO md5 da unidade ganha a cópia `hd2` (F:/JFN-Frio/porta/…), status ok, detalhe com a
origem da prova. Cópia `hd2` que já existe não é tocada; md5 diferente ou arquivo fora do manifesto = relatado, nunca
gravado. Cada linha nova passa antes pelo journal.

`--aposentar-hd1` (só DEPOIS de `deploy/itcampo/hd1_esvaziar.py --aplicar`, dono 5/12: «libera todo o hd1»): a cópia
`hd` que tem `hd2` ok passa a status `hd1_esvaziado` (o `obter` só baixa de status ok); a que não tem fica e é relatada.

    python -m tools.hd1_para_hd2_reindexar --manifesto <hd1_para_hd2_20261205.jsonl> [--indice <db>] [--aplicar]
                                           [--aposentar-hd1]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

PORTA_HD1 = "D:/JFN-Frio/porta/"
OK = ("copiado", "ja_igual")
CICLO = "hd1_para_hd2_reindexar"


def ler_manifesto(caminho: Path) -> dict[str, dict]:
    """`de` (D:/…) → registro conferido. Linha cortada é ignorada; o último registro de um arquivo vale."""
    out: dict[str, dict] = {}
    for ln in Path(caminho).read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("de"):
            out[r["de"]] = r
    return out


def planejar(con: sqlite3.Connection, man: dict[str, dict]) -> dict:
    rows = con.execute("SELECT c.chave, c.url, c.bytes, u.md5 FROM copias c JOIN unidades u USING(chave) "
                       "WHERE c.destino='hd' AND c.status='ok'").fetchall()
    ja = {r[0] for r in con.execute("SELECT chave FROM copias WHERE destino='hd2'")}
    novas, sem_manifesto, divergentes, ja_tinha = [], [], [], 0
    for chave, url, nbytes, md5 in rows:
        if chave in ja:
            ja_tinha += 1
            continue
        rel = str(url).split(":", 1)[1]                       # 'hd:frio/<chave>' → 'frio/<chave>'
        reg = man.get(PORTA_HD1 + rel)
        if reg is None or reg.get("estado") not in OK:
            sem_manifesto.append(chave)
        elif reg.get("md5") != md5 or int(reg.get("bytes") or -1) != int(nbytes or -2):
            divergentes.append({"chave": chave, "md5_indice": md5, "md5_manifesto": reg.get("md5")})
        else:
            novas.append((chave, "hd2:" + rel, md5, int(nbytes), reg.get("em")))
    return {"novas": novas, "sem_manifesto": sem_manifesto, "divergentes": divergentes, "ja_tinha_hd2": ja_tinha,
            "copias_hd": len(rows)}


def aplicar(con: sqlite3.Connection, plano: dict, agora: str, maquina: str) -> int:
    for chave, url, md5, nbytes, em in plano["novas"]:
        con.execute("INSERT INTO journal(quando, maquina, ciclo, acao, alvo, detalhe) VALUES(?,?,?,?,?,?)",
                    (agora, maquina, CICLO, "indexar_copia", url, f"md5 do manifesto HD1→HD2 ({em}) = md5 da unidade"))
        con.execute("INSERT OR IGNORE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (chave, "hd2", url, "ok", "md5", md5, nbytes, em, agora, CICLO,
                     "cópia HD1→HD2 conferida por md5 (manifesto hd1_para_hd2_20261205.jsonl)"))
    con.commit()
    return len(plano["novas"])


def aposentar_hd1(con: sqlite3.Connection, agora: str, maquina: str) -> dict:
    sem_hd2 = [c for (c,) in con.execute(
        "SELECT chave FROM copias WHERE destino='hd' AND status='ok' AND chave NOT IN "
        "(SELECT chave FROM copias WHERE destino='hd2' AND status='ok')")]
    chaves = [c for (c,) in con.execute(
        "SELECT chave FROM copias WHERE destino='hd' AND status='ok' AND chave IN "
        "(SELECT chave FROM copias WHERE destino='hd2' AND status='ok')")]
    for c in chaves:
        con.execute("INSERT INTO journal(quando, maquina, ciclo, acao, alvo, detalhe) VALUES(?,?,?,?,?,?)",
                    (agora, maquina, CICLO, "aposentar_copia", c, "hd: HD1 esvaziado; a cópia vale no hd2"))
        con.execute("UPDATE copias SET status='hd1_esvaziado', detalhe='HD1 esvaziado 5/12/2026 (hd1_esvaziar.py); "
                    "cópia conferida no hd2' WHERE chave=? AND destino='hd'", (c,))
    con.commit()
    return {"aposentadas": len(chaves), "sem_hd2": len(sem_hd2), "exemplo_sem_hd2": sem_hd2[:5]}


def main(argv=None) -> int:
    from compliance_agent import armazenamento as A
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifesto", required=True, type=Path)
    ap.add_argument("--indice", type=Path, default=None)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--aposentar-hd1", action="store_true")
    a = ap.parse_args(argv)
    con = A.conectar(a.indice) if a.indice else A.conectar()
    plano = planejar(con, ler_manifesto(a.manifesto))
    n = aplicar(con, plano, A.agora(), A.maquina()) if a.aplicar else 0
    apos = aposentar_hd1(con, A.agora(), A.maquina()) if a.aplicar and a.aposentar_hd1 else None
    print(json.dumps({"modo": "aplicar" if a.aplicar else "ensaio", "copias_hd": plano["copias_hd"],
                      "ja_tinha_hd2": plano["ja_tinha_hd2"], "novas": len(plano["novas"]), "gravadas": n,
                      "sem_manifesto": len(plano["sem_manifesto"]), "divergentes": plano["divergentes"][:20],
                      "exemplo_sem_manifesto": plano["sem_manifesto"][:5], "aposentar_hd1": apos}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
