# -*- coding: utf-8 -*-
"""Arquivo guardado que nenhum índice conhece passa a valer como os outros (dono, 31/12/2026: «integrando tudo ao indice»).

`registrar_orfaos` já dizia ONDE o solto está; `obter` e `guardados_do_processo` só leem `membros` e `copias`, então o conteúdo
dele não voltava a ninguém. Medido no dia: 63 pacotes do HD2 com 26.920 arquivos de 669 processos, e 650 no Drive.
Aqui o solto vira unidade, com a data do próprio arquivo (a captura mais nova continua vencendo). O que está em nuvem entra
sem conteúdo, `nuvens_para_hd2` o traz com o md5 conferido e a passada seguinte o lê no HD2. Nada é movido nem apagado aqui, e o
que está fora de `frio/<máquina>/` não é tocado: pode ser do dono."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import sqlite3
import tarfile
import time
from collections import Counter
from pathlib import Path

from compliance_agent import armazenamento as A

CASAS = {"itcampo": "/home/iterj", "vm1": "/home/ubuntu", "vm2": "/home/ubuntu", "vm3": "/home/ubuntu"}
RECENTE_S = 2 * 86400                        # envio em curso ainda não está no índice de quem envia
CICLO = "soltos"
_SUFIXO = re.compile(r"(?:__lote_[0-9a-z_]+?)?__[0-9a-f]{12}\.tar(?:\.gz)?$")
_PACOTE = re.compile(r"\.tar(?:\.gz)?$")
_DO_SEI = re.compile(r"/(?:sei_cache|binario_cache|sei_pdfs|pdfs_escaneados)(?:/|__)")


def _classe(chave: str) -> str | None:
    """Só o que é captura do SEI. O backup do banco tem rodízio próprio, que apaga os antigos, e `.partial` é envio pela metade."""
    if chave.endswith((".partial", ".parcial")):
        return None
    if _DO_SEI.search(chave):
        return "sei_pdf"
    classe = "sei_texto" if "/sei_texto__" in chave else A.classe_por_caminho("/" + chave)
    return classe if classe in ("sei_texto", "sei_cache", "quarentena", "substituido") else None


def _origem(chave: str) -> str:
    maq, resto = chave.split("/", 1)
    base = f"/{resto}" if resto.startswith("mnt/") else f"{CASAS[maq]}/{resto}"
    return _SUFIXO.sub("", base)


def _soltos() -> list[sqlite3.Row]:
    """Os órfãos da última foto das nuvens, que só a VM-1 tira: o índice dela chega aqui pela sincronização."""
    out = {}
    for db in A.bancos():
        c = A.conectar(db)
        try:
            for r in c.execute("SELECT * FROM externos WHERE origem IN ('orfao:gdrive', 'orfao:hd2') AND status='orfao'"):
                out[r["onde"]] = r
        finally:
            c.close()
    return list(out.values())


def _membros(p: Path, chave: str) -> list[A.Membro]:
    origem = Path(_origem(chave))
    if not _PACOTE.search(chave):
        return [A.Membro(p, origem, "", p.stat().st_size, A.hashes(p)[0], p.stat().st_mtime)]
    out = []
    with tarfile.open(p) as t:
        for i in t:
            if i.isfile():
                m = hashlib.md5()
                f = t.extractfile(i)
                while b := f.read(1 << 20):
                    m.update(b)
                out.append(A.Membro(p, origem / i.name, i.name, i.size, m.hexdigest(), i.mtime))
    return out


def _registrar(con: sqlite3.Connection, chave: str, url: str, membros: list[A.Membro], nbytes: int, md5: str, sha1: str,
               quando: float, ciclo: str) -> None:
    A.journal(con, "adotar_solto", url, f"{len(membros)} arquivo(s)", ciclo)
    A.registrar_unidade(con, A.Unidade(chave, _origem(chave), "pacote" if _PACOTE.search(chave) else "arquivo", _classe(chave),
                                       Path(""), membros, nbytes, md5, sha1), f"{CICLO}-{ciclo}")
    con.execute("UPDATE unidades SET criado_em=? WHERE chave=?",
                (dt.datetime.fromtimestamp(quando).isoformat(timespec="seconds"), chave))
    con.execute("INSERT OR IGNORE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (chave, url.split(":", 1)[0], url, "ok", "md5", md5, nbytes, A.agora(), A.agora(), None, "adotado: estava solto"))
    con.commit()


def _ler(con: sqlite3.Connection, chave: str, url: str, p: Path, ciclo: str, md5: str | None = None) -> str:
    """'' = entrou; senão, por que ficou."""
    st = p.stat()
    if time.time() - st.st_mtime < RECENTE_S and md5 is None:
        return "recente"
    try:
        with A._vez_no_hd(p):
            m, s = A.hashes(p)
            if md5 and m != md5:
                return "md5 diferente"
            membros = _membros(p, chave)
    except (tarfile.TarError, OSError, EOFError) as e:
        print(f"solto ilegível: {url}: {e}", flush=True)
        return "ilegivel"
    _registrar(con, chave, url, membros, st.st_size, m, s, st.st_mtime, ciclo)
    return ""


def adotar(con: sqlite3.Connection, ate: float, ciclo: str) -> dict:
    ficam: Counter = Counter()
    out = {"adotados": 0, "a_trazer": 0}
    for r in _soltos():
        if time.time() > ate:
            break
        url, chave = r["onde"], r["caminho_original"].removeprefix("frio/")
        if chave == r["caminho_original"] or chave.split("/", 1)[0] not in CASAS:
            ficam["fora de frio/"] += 1
        elif not _classe(chave):
            ficam["nao e captura do SEI"] += 1
        elif con.execute("SELECT 1 FROM unidades WHERE chave=?", (chave,)).fetchone():
            continue                                             # a foto da VM-1 é de antes da adoção
        elif p := A._no_disco_local(url):
            motivo = _ler(con, chave, url, p, ciclo)
            out["adotados"] += not motivo
            ficam.update([motivo] if motivo else [])
        elif url.startswith("gdrive:") and r["hash"]:
            _registrar(con, chave, url, [], int(r["bytes"] or 0), r["hash"], "", time.time(), ciclo)
            out["a_trazer"] += 1
        else:
            ficam["sem disco nem md5"] += 1
    for r in con.execute("SELECT u.chave, u.md5, c.url FROM unidades u JOIN copias c USING(chave) WHERE u.ciclo LIKE ? AND "
                         "u.n_membros=0 AND c.destino='hd2' AND c.status='ok'", (CICLO + "-%",)).fetchall():
        if time.time() > ate:
            break
        if p := A._no_disco_local(r["url"]):
            motivo = _ler(con, r["chave"], r["url"], p, ciclo, r["md5"])
            out["adotados"] += not motivo
            ficam.update([motivo] if motivo else [])
    return {**out, "ficam": dict(ficam)}
