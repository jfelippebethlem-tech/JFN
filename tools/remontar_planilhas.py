"""Remonta por código as planilhas grandes que o E4 leu ANTES de 24/12/2026 (as novas já saem do E4). De graça, sem IA: grava
`<doc>.<sha>.tab.json` ao lado do texto (`texto.gravar_planilha`). O dinheiro maior primeiro. Rodar no nó que tem os PDFs.

    python -m tools.remontar_planilhas                       # ensaio: quantas faltam
    python -m tools.remontar_planilhas --executar --minutos 40
"""
from __future__ import annotations

import argparse
import time

from compliance_agent.aplicacao.estagios import ErroPermanente
from compliance_agent.aplicacao.estagios import periciar as E11
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.sei import planilha_linhas as PL

FALHAS_SEGUIDAS = 25            # rede ou depósito fora do ar: para com erro, em vez de contar a fila toda como «sem PDF»

_SQL = """SELECT DISTINCT ON (t.processo, t.doc_id) t.processo, t.doc_id, t.entrada_sha, t.saida_sha, t.parametros->>'lateral',
       d.titulo, v.chars
  FROM transformacao t JOIN versoes v ON v.processo = t.processo AND v.doc_id = t.doc_id AND v.sha256 = t.saida_sha
  JOIN documentos d ON d.processo = t.processo AND d.doc_id = t.doc_id
 WHERE t.tipo = %s AND v.hash_de = 'texto' AND v.chars >= %s
 ORDER BY t.processo, t.doc_id, v.vista_em DESC"""


def alvos(con) -> list[dict]:
    """As planilhas pela régua da perícia (título) que ainda não têm a remontada nem a tentativa registrada."""
    nomes = ("processo", "doc_id", "sha", "texto_sha", "lateral", "titulo", "chars")
    out = []
    for r in con.execute(_SQL, (T.TIPO_TRANSFORMACAO, PL.MIN_CHARS)):
        x = dict(zip(nomes, r, strict=True))
        if E11.corte_da_planilha(str(x["titulo"] or ""), " " * x["chars"]) is None or not (p := T.lateral_local(x["lateral"])):
            continue
        if not T.existe_lateral(T._lateral_da_planilha(p)) and not T.existe_lateral(T.marca_nao_e_planilha(p)):
            out.append(x | {"caminho": p})
    return sorted(out, key=lambda x: -x["chars"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executar", action="store_true")
    ap.add_argument("--minutos", type=float, default=40)
    a = ap.parse_args(argv)
    from compliance_agent import evidencias as EV
    con = T.conectar(EV.dsn_vigente() or None)
    conta = {"remontada": 0, "nao_e_planilha": 0, "sem_pdf": 0, "por_igual": 0}
    t0, feitas, seguidas = time.monotonic(), {}, 0
    try:
        fila = alvos(con)
        print(f"remontar_planilhas: {len(fila)} planilhas sem remontar, {sum(x['chars'] for x in fila):,} caracteres")
        for x in fila if a.executar else []:
            if time.monotonic() - t0 > a.minutos * 60:
                break
            ex = {"chars": x["chars"], "texto_sha": x["texto_sha"]}
            if x["texto_sha"] in feitas:                       # a mesma planilha em outro processo não é lida de novo
                nome, lat = feitas[x["texto_sha"]]
                if lat is not None:
                    T.gravar_lateral(nome(x["caminho"]), lat)
                conta["por_igual"] += 1
                continue
            try:
                pdf = T.localizar_binario(con, x["processo"], x["doc_id"], x["sha"])
            except (ErroPermanente, RuntimeError) as e:        # sem versão no banco (permanente) ou cópia fora de alcance agora
                conta["sem_pdf"] += 1
                seguidas += 1
                print(f"  {x['processo']} {x['doc_id']}: {str(e)[:120]}")
                if seguidas >= FALHAS_SEGUIDAS:
                    break
                continue
            seguidas = 0
            if (lat := T.ler_lateral(x["caminho"])) and (lat[0].get("pacote") or not T._eh_pdf(pdf)):
                ex |= {"paginas": lat[0].get("paginas"), "pacote": lat[0].get("pacote")}
            p = T.gravar_planilha(pdf, ex, x["caminho"])
            nome = T._lateral_da_planilha if p else T.marca_nao_e_planilha
            feitas[x["texto_sha"]] = (nome, (T.ler_lateral(nome(x["caminho"])) or (None,))[0])
            conta["remontada" if p else "nao_e_planilha"] += 1
    finally:
        con.close()
    print(f"remontar_planilhas: {conta}")
    if seguidas >= FALHAS_SEGUIDAS:
        print(f"remontar_planilhas: parou com {seguidas} PDFs seguidos fora de alcance")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
