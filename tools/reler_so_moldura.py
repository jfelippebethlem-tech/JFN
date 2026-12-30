#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pede a releitura das folhas digitalizadas cujo TEXTO gravado é só a moldura (rodapé do SEI, envelope, cabeçalho do navegador).

26/12/2026: o rodapé «Proposta X (id) SEI … / pg. N» passa de 40 letras; a página virava «nativa» e nunca ia ao OCR. O e4-4
conserta a leitura nova; a antiga só muda relida. Só pede o que ainda está na leitura velha, e só com o e4-4 já no ar.

ATENÇÃO: pela fila, o texto novo reabre o E8 do processo, e o E8 lê pela ASSINATURA. Com a leitura sem cota, usar só o ensaio.

A lista vem de `moldura_lista` (JSONL: [documento, sha256 do binário, páginas, [só moldura], [folha inteira com carimbo]]).
Ordem: contrato, atesto e nota fiscal primeiro; dentro de cada grupo, a OB PAGA do SIAFE, do maior para o menor.

    python -m tools.reler_so_moldura --varrer data/sei_texto > lista.jsonl  # em cada nó: acha as folhas nos laterais do E4
    python -m tools.reler_so_moldura lista.jsonl --csv /tmp/lista.csv      # só mostra
    python -m tools.reler_so_moldura lista.jsonl --executar --limite 200   # no máximo 200 documentos
    (com --sem-reler-fatos o texto novo não reabre o E8, que lê pela assinatura; a marca fica em eventos.detalhe.encerrado)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

from tools.reler_texto_cortado import ob_paga, pedir

_PRIMEIRO = re.compile(r"contrato|termo aditivo|\baditivo\b|atest|medi[çc][ãa]o|recebimento|nota\s+fiscal|\bnfs?-?e?\b|danfe|fatura", re.I)
_NAO_E = re.compile(r"^\W*(?:guias?|comprovante|gps|darf|fgts)\b|fotogr", re.I)      # «Guia de ISS … 38ª Medição» não é a medição

SQL_DOCS = """
SELECT t.processo, t.doc_id, t.entrada_sha, coalesce(d.titulo, '') FROM public.transformacao t
LEFT JOIN public.documentos d ON d.processo = t.processo AND d.doc_id = t.doc_id
WHERE t.tipo = 'texto_nativo' AND t.entrada_sha = ANY(%s) AND NOT EXISTS (SELECT 1 FROM public.transformacao n
  WHERE n.tipo = 'texto_nativo' AND n.processo = t.processo AND n.doc_id = t.doc_id AND n.entrada_sha = t.entrada_sha
    AND (n.id > t.id OR coalesce(n.parametros->>'versao', 'e4-1') NOT IN ('e4-1', 'e4-2', 'e4-3', 'e4-4')))"""

SQL_NO_AR = "SELECT 1 FROM public.transformacao WHERE tipo = 'texto_nativo' AND parametros->>'versao' = %s AND id > (SELECT max(id) - 200000 FROM public.transformacao) LIMIT 1"


def varrer(raiz: str):
    """Linhas da lista: o que o lateral deu por «nativa» e a regra de hoje chama de folha digitalizada."""
    from compliance_agent.aplicacao.estagios import texto as T
    for f in Path(raiz).glob("*/*.e4.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"{f}: {exc}", file=sys.stderr)
            continue
        folhas = [p["pagina"] for p in d.get("paginas") or [] if p["perfil"] == T.NATIVA
                  and T.perfil_pagina(p["texto"], p.get("imagem") or 0.0, p.get("tracos") or 0) == T.ESCANEADA]
        if folhas and d.get("entrada_sha"):
            yield [d["doc_id"], d["entrada_sha"], len(d["paginas"]), [], folhas]


def carregar(arquivo: str) -> dict[str, int]:
    """{sha256: folhas a reler}; linha de erro e documento sem folha afetada ficam fora."""
    out = {}
    for ln in Path(arquivo).read_text(encoding="utf-8").splitlines():
        r = json.loads(ln)
        if len(r) == 5 and (n := len(r[3]) + len(r[4])):
            out[r[1]] = n
    return out


def ordenar(docs, folhas: dict[str, int], paga: dict[str, float]) -> list[dict]:
    """Contrato, atesto e NF primeiro; depois a OB paga do processo; depois mais folhas."""
    linhas = [{"processo": p, "doc_id": d, "sha": s, "titulo": t, "folhas": folhas[s], "ob_paga": paga.get(p),
               "primeiro": bool(_PRIMEIRO.search(t)) and not _NAO_E.search(t)} for p, d, s, t in docs]
    return sorted(linhas, key=lambda x: (not x["primeiro"], -(x["ob_paga"] or 0), -x["folhas"], x["processo"], x["doc_id"]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("lista", nargs="?")
    ap.add_argument("--varrer", metavar="RAIZ", help="escreve a lista na saída, a partir dos laterais do E4 deste nó")
    ap.add_argument("--executar", action="store_true")
    ap.add_argument("--sem-reler-fatos", action="store_true",
                    help="grava o texto novo sem reabrir o E8; o documento fica marcado para reler quando houver ordem")
    ap.add_argument("--limite", type=int, default=0, help="no máximo N documentos (0 = todos)")
    ap.add_argument("--csv", help="grava a lista inteira neste arquivo")
    ap.add_argument("--db", default=os.environ.get("JFN_DB", "data/compliance.db"))
    a = ap.parse_args(argv)
    if a.varrer:
        for linha in varrer(a.varrer):
            print(json.dumps(linha, ensure_ascii=False))
        return 0
    if not a.lista:
        ap.error("informe a lista ou --varrer RAIZ")
    from compliance_agent.aplicacao.estagios import texto as T
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    from compliance_agent.fluxo.planejador import SEM_FATOS
    from compliance_agent.reporting.intel_base import moeda
    folhas, docs = carregar(a.lista), []
    shas = sorted(folhas)
    con = fila.conectar()
    try:
        con.execute("SET statement_timeout = '50s'")
        for i in range(0, len(shas), 500):
            docs += con.execute(SQL_DOCS, (shas[i:i + 500],)).fetchall()
        linhas = ordenar(docs, folhas, ob_paga(a.db, {d[0] for d in docs}))
        if a.csv:
            with open(a.csv, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, ["processo", "doc_id", "titulo", "folhas", "ob_paga", "primeiro", "sha"])
                w.writeheader()
                w.writerows(linhas)
        alvo, n = linhas[: a.limite or None], 0
        for x in alvo[:20]:
            pago = f"R$ {moeda(x['ob_paga'])}" if x["ob_paga"] else "sem OB no retrato"
            print(f"  {x['processo']:<22} {x['doc_id']:<14} {x['folhas']:>4} folha(s)  {pago}  {x['titulo'][:60]}")
        if a.executar:
            if not con.execute(SQL_NO_AR, (T.VERSAO,)).fetchone():
                print(f"RECUSADO: nenhuma leitura {T.VERSAO} no banco; a releitura repetiria o texto velho")
                return 2
            n = pedir(con, G.carregar(), "planilha", [(x["processo"], [(x["doc_id"], x["sha"])]) for x in alvo],
                      SEM_FATOS if a.sem_reler_fatos else "so_moldura")
    finally:
        con.close()
    por, unicos = {x["processo"]: x["ob_paga"] or 0 for x in alvo}, {x["sha"] for x in alvo}
    print(f"reler_so_moldura: {len(alvo)} documento(s), {len(por)} processo(s), {sum(folhas[u] for u in unicos)} folha(s) a "
          f"ler em {len(unicos)} arquivo(s) distintos (cópia aproveita a leitura), "
          f"OB paga R$ {moeda(sum(por.values()))}; {sum(x['primeiro'] for x in alvo)} de contrato, atesto ou nota; "
          + (f"{n} job(s) devolvido(s) à fila" if a.executar else "ENSAIO, nada gravado"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
