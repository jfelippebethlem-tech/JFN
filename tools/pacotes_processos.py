# -*- coding: utf-8 -*-
"""Pacote ou arquivo guardado (HD2, HD1, Drive) sem número de processo no nome → processos que estão dentro dele.

1º/01/2027, item B6 do dono. O pacote de lote (`sei_cache__lote_<hash>.tar`) junta vários processos de propósito; quem diz quais é o índice de
membros de cada máquina. O que nenhum índice conhece (envio interrompido, lote refeito) se resolve pela lista do próprio tar, gravada à parte com
`tar -tf <pacote> > <pasta>/<nome do pacote>.lst`; o PDF solto com nome de hash, pelas tabelas de versões do banco. Só lê: não move, não renomeia, não apaga.

    python -m tools.pacotes_processos [--listas <pasta>] --saida <mapa.tsv.gz>
"""
from __future__ import annotations

import argparse
import collections
import gzip
import re
import sqlite3
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REMOTOS = ("hd", "hd2", "gdrive")
_TAG = re.compile(r"(?<!\d)(\d{6})[_/-](\d{6})[_/-](\d{4})(?!\d)")
_PACOTE = re.compile(r"\.(?:tar|tgz|zip|7z|rar)(?:\.|$)", re.I)
_SHA = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
_DE_PROCESSO = re.compile(r"sei_(?:cache|arquivo|pdfs|texto)")


def bancos() -> list[Path]:
    from compliance_agent import armazenamento as A
    return A.bancos()


def _ler(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)


def processos_do_sha(shas: list[str]) -> dict[str, set[str]]:
    from compliance_agent.fluxo import fila
    out: dict[str, set[str]] = collections.defaultdict(set)
    con = fila.conectar()
    try:
        for tabela, col in (("transformacao", "entrada_sha"), ("versoes", "sha256"), ("arquivamento", "sha256")):
            resto = [s for s in shas if s not in out]
            for i in range(0, len(resto), 2000):
                for s, p in con.execute(f"SELECT DISTINCT {col}, processo FROM public.{tabela} WHERE {col} = ANY(%s)", (resto[i:i + 2000],)).fetchall():
                    out[s].add(p)
    finally:
        con.close()
    return out


def mapear(dbs: list[Path], listas: Path | None, do_sha=processos_do_sha) -> list[dict]:
    """[{nome, onde, processos: {nº: peças}, fonte}] de cada pacote ou arquivo sem número no nome."""
    alvo: dict[str, set[str]] = collections.defaultdict(set)
    membros: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for db in dbs:
        with _ler(db) as con:
            for remoto, caminho in con.execute("SELECT remoto, caminho FROM remotos"):
                nome = caminho.removeprefix("frio/")
                if remoto in REMOTOS and not _TAG.search(nome) and (_PACOTE.search(nome) or _SHA.search(nome)):
                    alvo[nome].add(remoto)
    for db in dbs:
        with _ler(db) as con:
            for chave, processo, n in con.execute("SELECT chave, processo, COUNT(*) FROM membros WHERE processo <> '' GROUP BY 1, 2"):
                if chave in alvo:
                    membros[chave][processo] = max(membros[chave][processo], n)      # o mesmo índice copiado em duas máquinas
    shas = {n: m[0] for n in alvo if not membros[n] and (m := _SHA.search(n))}
    achados = do_sha(sorted(set(shas.values()))) if shas else {}
    out = []
    for nome in sorted(alvo):
        procs, fonte = dict(membros[nome]), "indice"
        lista = listas / (nome.split("/")[-1] + ".lst") if listas else None
        if not procs and lista and lista.is_file():
            procs, fonte = dict(collections.Counter("/".join(m.groups()) for ln in lista.read_text(errors="replace").splitlines() if (m := _TAG.search(ln)))), "lista do pacote"
        if not procs and nome in shas:
            procs, fonte = dict.fromkeys(sorted(achados.get(shas[nome], ())), 1), "hash do arquivo"
        if not procs:
            fonte = "sem prova: listar o pacote" if _DE_PROCESSO.search(nome) or nome in shas else "não é pacote de processo"
        out.append({"nome": nome, "onde": "+".join(sorted(alvo[nome])), "processos": procs, "fonte": fonte})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--listas", type=Path)
    ap.add_argument("--saida", type=Path, required=True)
    a = ap.parse_args()
    linhas = mapear(bancos(), a.listas)
    with gzip.open(a.saida, "wt", encoding="utf-8") as f:
        f.write("nome\tonde\tfonte\tprocessos (peças)\n")
        for x in linhas:
            f.write(f"{x['nome']}\t{x['onde']}\t{x['fonte']}\t" + "; ".join(f"{p} ({n})" for p, n in sorted(x["processos"].items())) + "\n")
    print(dict(collections.Counter(x["fonte"] for x in linhas)))


if __name__ == "__main__":
    main()
