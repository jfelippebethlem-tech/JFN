# -*- coding: utf-8 -*-
"""Urgente do dono em TODA a cadeia (4/12/2026, dono: «priorizar as perícias de todos os contratos vigentes no Governo
do Estado do RJ»).

Por que existe: dentro de um estágio todo job tem a MESMA `prioridade` (a do contrato do yaml: E2 = 50, E11 = 40…) e
a fila anda por chegada (`fila.reservar`: ORDER BY prioridade, …, disponivel_em). A faixa 0 da prioridade única só
escolhe QUAIS processos o semeador do E2 põe na fila — com 8.552 árvores na frente e ~99 feitas por dia, o vigente
semeado hoje esperaria ~86 dias. Esta rotina põe o job em fila de processo de lente `urgente` UM ponto à frente do
seu estágio (prioridade do contrato − 1). Os contratos são múltiplos de 5: o −1 nunca passa outro estágio.

  · só jobs NATIVOS em 'fila' com `payload.processo` e prioridade == a do contrato do estágio (idempotente; o que o
    dono ajustou à mão fica como está);
  · `planejador.reaplicar_contrato` (yaml recarregado) devolve ao valor do contrato — a próxima rodada (10 min) refaz;
  · desligar = tirar `urgente: true` da lente em config/lentes.yaml (a rotina passa a não achar ninguém) e rodar com
    `--desfazer` (volta os ajustados ao valor do contrato).

    python -m tools.priorizar_urgentes [--aplicar] [--desfazer]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "compliance.db"


def urgentes(fonte: sqlite3.Connection) -> dict[str, frozenset[str]]:
    """{lente: processos} das lentes urgentes do dono, derivados da fonte."""
    from compliance_agent.fluxo import lentes as L
    res, _ = L.resolver(L.carregar(), fonte)
    return {n: l.processos for n, l in res.items() if l.urgente and l.processos}


# o CAMINHO até a perícia e a conferência dela; fora: E7 arquivar (guarda o original), E9/E13–E18 (manutenção/visões)
CADEIA = ("E2", "E3", "E4", "E5", "E6", "E8", "E10", "E11", "E12")


def prioridades_base() -> dict[str, int]:
    """{tipo: prioridade do contrato} dos estágios da CADEIA até a perícia."""
    from compliance_agent.fluxo import grafo as G
    g = G.carregar()
    return {g.estagios[ek].tipo: int(g.contrato_do_estagio(ek)["prioridade"]) for ek in CADEIA}


# o processo é urgente OU foi citado por um urgente (5/12/2026, perícia passo 1: a contratação de origem mora no citado
# — com ele no fim da FIFO do E2, a família do vigente nunca chegava ao acervo e a perícia lia só o pagamento)
_DO_URGENTE = ("(COALESCE(payload->>'processo', '') = ANY(%s) OR COALESCE(payload->>'citado_por', '') = ANY(%s))")


def aplicar(con, procs: set[str], base: dict[str, int], desfazer: bool = False) -> dict[str, int]:
    """Ajusta (ou desfaz) e devolve {tipo: n}. Uma instrução por tipo, só sobre 'fila'."""
    out: dict[str, int] = {}
    lista = sorted(procs)
    for tipo, pr in sorted(base.items()):
        if desfazer:
            n = con.execute("UPDATE jobs SET prioridade = %s WHERE tipo = %s AND estado = 'fila' AND prioridade = %s",
                            (pr, tipo, pr - 1)).rowcount
        else:
            n = con.execute("UPDATE jobs SET prioridade = %s WHERE tipo = %s AND estado = 'fila' AND prioridade = %s "
                            f"AND {_DO_URGENTE}", (pr - 1, tipo, pr, lista, lista)).rowcount
            # quem deixou de ser urgente (a régua mudou ou o contrato venceu) volta ao lugar do estágio
            v = con.execute("UPDATE jobs SET prioridade = %s WHERE tipo = %s AND estado = 'fila' AND prioridade = %s "
                            f"AND NOT {_DO_URGENTE}", (pr, tipo, pr - 1, lista, lista)).rowcount
            if v:
                out[f"{tipo}:devolvidos"] = v
        if n:
            out[tipo] = n
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.priorizar_urgentes")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--desfazer", action="store_true")
    ap.add_argument("--db", default=str(DB))
    a = ap.parse_args(argv)
    from compliance_agent.fluxo.fila import conectar
    fonte = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        por_lente = urgentes(fonte)
    finally:
        fonte.close()
    procs = set().union(*por_lente.values()) if por_lente else set()
    base = prioridades_base()
    con = conectar()
    try:
        if a.aplicar or a.desfazer:
            with con.transaction():
                r = aplicar(con, procs, base, desfazer=a.desfazer)
        else:
            r = {t: con.execute("SELECT count(*) FROM jobs WHERE tipo = %s AND estado = 'fila' AND prioridade = %s "
                                f"AND {_DO_URGENTE}", (t, p, sorted(procs), sorted(procs))).fetchone()[0]
                 for t, p in base.items()}
            r = {t: n for t, n in r.items() if n}
    finally:
        con.close()
    modo = "desfeito" if a.desfazer else ("aplicado" if a.aplicar else "ENSAIO")
    print(f"priorizar_urgentes: {modo} — {len(procs)} processo(s) urgente(s) {sorted(por_lente)}; "
          f"jobs ajustados por tipo {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
