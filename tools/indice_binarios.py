# -*- coding: utf-8 -*-
"""Varredura inicial do índice de onde está cada binário (`binario_onde`, captura_006; dono 29/11/2026: «tem que ter
índice nisso tudo»).

Pelo SHA, não pelo manifesto: os manifestos dos nós diferem e o HD externo guarda PDFs sem manifesto. Carrega do PG
o conjunto de sha256 das versões capturadas, calcula o sha de cada arquivo das pastas dadas e registra o que bate.
Já indexado (mesmo nó + caminho) é pulado SÓ se o arquivo é o mesmo (tamanho igual e não regravado depois de visto):
23/12/2026, a numeração da captura anda (`144.pdf` passa a ser outro documento) e o arquivo novo ficava fora do índice
para sempre, «não está no disco». Linha de arquivo que sumiu fica: é por ela que a nuvem é achada. Leitura pesada de disco: rodar com nice/ionice, um nó por vez.

    python -m tools.indice_binarios --no vm2 --pasta ~/JFN-worker/data/sei_cache
    python -m tools.indice_binarios --no itcampo-hd --pasta /mnt/f/JFN-Frio/sei/integras_cache
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

EXTENSOES = {".pdf", ".html", ".htm"}


def varrer(con, no: str, pastas: list[Path], limite: int | None = None, log=print, todos: bool = False) -> dict:
    """`todos` (4/12/2026): registra também o que não tem versão capturada — a fila legada de OCR não tem sha e acha
    o PDF pelo caminho relativo (`ocr.localizar_pdf`); 2.769 PDFs movidos ao frio em 24/11 ficaram fora do índice."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    shas = {s for (s,) in con.execute("SELECT DISTINCT sha256 FROM versoes WHERE hash_de = 'binario'")}
    ja: dict[str, list[tuple]] = {}
    for c, sha, tam, visto in con.execute("SELECT caminho, sha256, bytes, extract(epoch FROM visto_em) FROM binario_onde "
                                          "WHERE no = %s", (no,)):
        ja.setdefault(c, []).append((sha, tam, float(visto)))
    r = {"arquivos": 0, "ja_indexados": 0, "trocados": 0, "registrados": 0, "sem_versao": 0, "erros": 0}
    t0 = time.time()
    for pasta in pastas:
        for raiz, _dirs, nomes in os.walk(pasta):
            for nome in nomes:
                if Path(nome).suffix.lower() not in EXTENSOES:
                    continue
                p = (Path(raiz) / nome).resolve()
                r["arquivos"] += 1
                antes = ja.get(str(p), [])
                try:
                    st = p.stat()
                    if len(antes) == 1 and antes[0][1] in (None, st.st_size) and st.st_mtime <= antes[0][2]:
                        r["ja_indexados"] += 1
                        continue
                    sha = BO.sha256_arquivo(p)
                except OSError:
                    r["erros"] += 1
                    continue
                for velho, _tam, _visto in antes:
                    if velho != sha:
                        BO.esquecer(con, velho, no, p)
                        r["trocados"] += 1
                if todos or sha in shas:
                    BO.registrar(con, sha, no, p, "varredura", p.stat().st_size)
                    r["registrados"] += 1
                else:
                    r["sem_versao"] += 1
                if r["arquivos"] % 2000 == 0:
                    con.commit() if hasattr(con, "commit") else None
                    log(f"  {r['arquivos']} arquivos, {r['registrados']} registrados ({time.time() - t0:.0f}s)")
                if limite and r["arquivos"] >= limite:
                    return r
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="indice_binarios")
    ap.add_argument("--no", required=True, help="vm1 | vm2 | itcampo | itcampo-hd")
    ap.add_argument("--pasta", action="append", required=True)
    ap.add_argument("--limite", type=int)
    ap.add_argument("--todos", action="store_true", help="registra mesmo sem versão capturada (fila legada)")
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import fatos as E8
    con = E8._conectar_captura({})
    try:
        r = varrer(con, a.no, [Path(os.path.expanduser(x)) for x in a.pasta], a.limite, todos=a.todos)
    finally:
        con.close()
    print(f"indice_binarios {a.no}: {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
