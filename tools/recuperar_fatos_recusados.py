# -*- coding: utf-8 -*-
"""Fatos que o E8 recusou por falha de citação, conferidos de novo contra o texto pela régua de 26/12/2026 (`fatos.ancorar`), sem IA.

    python -m tools.recuperar_fatos_recusados --processo 420001/002097/2026           # ensaio: só conta
    python -m tools.recuperar_fatos_recusados --lista processos.txt --executar        # grava como RECUPERADO_POR_CODIGO
    python -m tools.recuperar_fatos_recusados --processo … --promover --executar      # passa a VERIFICADO

RECUPERADO_POR_CODIGO não entra na perícia (`periciar.fatos_pg` só lê VERIFICADO): gravar não muda laudo nem chave. Promover
muda a chave do laudo: o próximo job de perícia do processo deixa de reaproveitar o laudo pago. Só promover o processo que
vai ser periciado de novo por outro motivo. O que havia na linha vai antes para `--copia` (jsonl)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from compliance_agent.aplicacao.estagios import fatos as F

RECUPERADO = "RECUPERADO_POR_CODIGO"
_COLS = ("id", "doc_id", "tipo", "valor", "descricao", "citacao", "motivo")


def conferir_recusados(recusados: list[dict], docs: dict[str, dict]) -> list[tuple[dict, dict]]:
    """(recusado, fato ancorado) dos que voltam. `docs`: todos os documentos do processo; arquivo interno de PDF só com um dono."""
    out = []
    for r in recusados:
        f = F.ancorar({k: r[k] for k in _COLS[1:6]}, docs, {})
        if f["estado"] == F.VERIFICADO:
            out.append((r, f))
    return out


def do_processo(con, con_cap, processo: str, executar: bool, copia=None) -> dict:
    rec = [dict(zip(_COLS, r)) for r in con.execute(
        f"SELECT {', '.join(_COLS)} FROM fatos WHERE processo = %s AND estado = %s AND versao = %s ORDER BY id",
        (processo, F.FALHA_CITACAO, F.PROMPT_VERSION))]
    docs = {d["doc_id"]: {**d, "texto": F.texto_citavel(d)} for d in F.acervo(processo, con_cap).docs if "texto" in d} if rec else {}
    voltam = conferir_recusados(rec, docs)
    if executar and voltam:
        for r, _f in voltam:
            copia.write(json.dumps({"processo": processo, **r}, ensure_ascii=False) + "\n")
        copia.flush()
        with con.transaction():
            con.cursor().executemany(
                "UPDATE fatos SET doc_id = %s, tipo = %s, valor = %s, citacao = %s, doc_sha = %s, pagina = %s, inicio = %s, fim = %s, "
                "contexto = %s, estado = %s WHERE id = %s AND estado = %s",
                [(f["doc_id"], f["tipo"], f["valor"], f["citacao"], f["doc_sha"], f["pagina"], f["inicio"], f["fim"], f["contexto"],
                  RECUPERADO, r["id"], F.FALHA_CITACAO) for r, f in voltam])
    return {"processo": processo, "recusados": len(rec), "voltam": len(voltam), "gravado": bool(executar and voltam)}


def promover(con, processo: str, executar: bool) -> dict:
    n = con.execute("SELECT count(*) FROM fatos WHERE processo = %s AND estado = %s", (processo, RECUPERADO)).fetchone()[0]
    if executar and n:
        con.execute("UPDATE fatos SET estado = %s, motivo = NULL WHERE processo = %s AND estado = %s", (F.VERIFICADO, processo, RECUPERADO))
    return {"processo": processo, "a_promover": n, "gravado": bool(executar and n)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--processo", action="append", default=[])
    ap.add_argument("--lista", type=Path, help="um processo por linha")
    ap.add_argument("--promover", action="store_true")
    ap.add_argument("--executar", action="store_true", help="sem isto, só conta")
    ap.add_argument("--copia", type=Path, help="jsonl com as linhas como estavam (obrigatório ao gravar)")
    a = ap.parse_args(argv)
    procs = a.processo + (a.lista.read_text(encoding="utf-8").split() if a.lista else [])
    if not procs or (a.executar and not a.promover and not a.copia):
        ap.error("informe --processo ou --lista; para gravar, também --copia")
    con, tot = F.conectar(), 0
    con_cap = None if a.promover else F._conectar_captura({})
    copia = a.copia.open("a", encoding="utf-8") if a.executar and a.copia else None
    for p in procs:
        r = promover(con, p, a.executar) if a.promover else do_processo(con, con_cap, p, a.executar, copia)
        tot += r.get("voltam", r.get("a_promover", 0))
        print(json.dumps(r, ensure_ascii=False))
    print(f"{'GRAVADO' if a.executar else 'ENSAIO, nada gravado'}: {tot} fato(s) em {len(procs)} processo(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
