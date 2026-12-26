#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pede de novo os documentos cujo TEXTO foi cortado no teto antigo de letras.

Medido em 26/12/2026 no PG, dois cortes distintos:
  · legado: texto do arquivo antigo (`versoes.origem = 'sei_arquivo'`) parado em 20 mil (teto até 01/08) ou em 60 mil letras:
    9.233 documentos em 3.212 processos; 8.361 documentos em 2.866 processos sem leitura nova. Esse texto CONTA como captura, então
    reabrir só a árvore não o troca: é preciso `recaptura_pedida`, como em `tools/recaptura_fotos`.
  · planilha: o E4 cortou planilha/Word em 60 mil letras até 23/12 (`texto.MAX_OFFICE`): 458 documentos em 108 processos, 43 deles
    com laudo vigente. O original está guardado: basta reler o texto.

Ordem: primeiro o processo com laudo vigente, depois a OB PAGA do SIAFE, do maior para o menor.

    python -m tools.reler_texto_cortado legado|planilha                      # só mostra
    python -m tools.reler_texto_cortado legado|planilha --executar --limite 200
"""
from __future__ import annotations

import argparse
import collections
import os
import sqlite3
import sys

MOTIVO = "texto cortado no teto antigo"
# faixa do teto de 20 mil: a mesma de `sei_reparar_truncados._JANELA_CAP`
_CORTADO = "(v.chars BETWEEN 19800 AND 20005 OR v.chars BETWEEN 59900 AND 60005)"

SQL_LEGADO = f"""
SELECT v.processo, v.doc_id, '' FROM public.versoes v WHERE v.hash_de = 'texto' AND v.origem = 'sei_arquivo' AND {_CORTADO}
  AND NOT EXISTS (SELECT 1 FROM public.versoes n WHERE n.processo = v.processo AND n.doc_id = v.doc_id AND n.hash_de = 'texto'
                  AND n.origem IN ('sei:e4', 'sei:e5') AND n.chars > 0)
  AND NOT EXISTS (SELECT 1 FROM public.recaptura_pedida r WHERE r.processo = v.processo AND r.doc_id = v.doc_id)"""

SQL_PLANILHA = """
SELECT v.processo, v.doc_id, (SELECT b.sha256 FROM public.versoes b WHERE b.processo = v.processo AND b.doc_id = v.doc_id
                              AND b.hash_de = 'binario' ORDER BY b.vista_em DESC LIMIT 1)
FROM public.versoes v WHERE v.hash_de = 'texto' AND v.origem = 'sei:e4' AND v.chars BETWEEN 59990 AND 60000
  AND NOT EXISTS (SELECT 1 FROM public.versoes n WHERE n.processo = v.processo AND n.doc_id = v.doc_id AND n.hash_de = 'texto'
                  AND n.origem = 'sei:e4' AND n.chars > 60000)"""


def ob_paga(caminho: str, processos) -> dict[str, float]:
    """OB paga por processo, em todas as grafias que o SIAFE gravou."""
    from compliance_agent import ob_processo as OP
    from compliance_agent.cruzamentos_intel import _ob_paga
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        grafias, soma = OP.grafias_gravadas(con, processos), collections.Counter()
        nomes, paga = list(grafias), _ob_paga(con)
        for i in range(0, len(nomes), 400):
            lote = nomes[i:i + 400]
            for p, v in con.execute(f"SELECT processo, SUM(valor) FROM ob_orcamentaria_siafe WHERE {paga} AND processo IN "
                                    f"({','.join('?' * len(lote))}) GROUP BY 1", lote):
                soma[grafias[p]] += v or 0
        return dict(soma)
    finally:
        con.close()


def ordenar(docs, laudo: set[str], paga: dict[str, float]) -> list[tuple[str, list[tuple[str, str]]]]:
    """[(processo, [(doc_id, sha256)])]: laudo vigente primeiro, depois a OB paga."""
    por = collections.defaultdict(set)
    for p, d, sha in docs:
        por[p].add((d, sha or ""))
    return [(p, sorted(por[p])) for p in sorted(por, key=lambda p: (p not in laudo, -paga.get(p, 0.0), p))]


def pedir(con, g, tipo: str, alvo, origem: str = "texto_cortado") -> int:
    """Grava o pedido e devolve à fila. Devolve quantos jobs entraram ou voltaram."""
    from compliance_agent.fluxo import fila
    est = "E2" if tipo == "legado" else "E4"
    c, base, n = g.contrato_do_estagio(est), g.payload_do_estagio(est), 0
    for p, docs in alvo:
        jobs = [("arvore", f"arvore:{p}", {})]
        if tipo == "legado":
            for d, _ in docs:
                con.execute("INSERT INTO public.recaptura_pedida(processo, doc_id, motivo) VALUES (%s, %s, %s) "
                            "ON CONFLICT DO NOTHING", (p, d, MOTIVO))
        else:
            jobs = [("texto", f"texto:{p}|{d}|{sha[:16]}", {"doc_id": d, "sha256": sha}) for d, sha in docs if sha]
        for t, chave, extra in jobs:
            n += fila.enfileirar(con, t, chave, {**base, "processo": p, **extra, "origem": origem}, prioridade=c["prioridade"],
                                 recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
                                 correlation_id=origem, reabrir=True) is not None
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tipo", choices=("legado", "planilha"))
    ap.add_argument("--executar", action="store_true")
    ap.add_argument("--limite", type=int, default=0, help="no máximo N processos (0 = todos)")
    ap.add_argument("--db", default=os.environ.get("JFN_DB", "data/compliance.db"))
    a = ap.parse_args(argv)
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    from compliance_agent.reporting.intel_base import moeda
    con = fila.conectar()
    try:
        docs = con.execute(SQL_LEGADO if a.tipo == "legado" else SQL_PLANILHA).fetchall()
        laudo = {r[0] for r in con.execute("SELECT DISTINCT processo FROM sombra.laudos_v2 WHERE vigente")}
        paga = ob_paga(a.db, {d[0] for d in docs})
        alvo = ordenar(docs, laudo, paga)[: a.limite or None]
        for p, ds in alvo[:20]:
            print(f"  {p:<24} {len(ds):>4} doc(s)  OB R$ {moeda(paga.get(p, 0))}{'  LAUDO' if p in laudo else ''}")
        n = pedir(con, G.carregar(), a.tipo, alvo) if a.executar else 0
    finally:
        con.close()
    print(f"reler_texto_cortado {a.tipo}: {sum(len(d) for _, d in alvo)} documento(s) em {len(alvo)} processo(s); "
          + (f"{n} job(s) devolvido(s) à fila" if a.executar else "ENSAIO, nada gravado"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
