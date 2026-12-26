# -*- coding: utf-8 -*-
"""Devolve à conferência (E12) os laudos já conferidos por versão ANTERIOR à de hoje (`conferir.VERSAO_LAUDO`).

Mudar a versão não reabre nada sozinho: a chave feita fica feita, porque cada conferência gasta Opus. Esta ferramenta só devolve o
job `feito` à fila; quem julga, e para no ritmo e no teto da semana, é o supervisor. Laudo que já passou pela versão de hoje fica fora:
rodar de novo não repete gasto.

    python -m tools.reconferir_laudos --nota 2                 # ensaio: só conta
    python -m tools.reconferir_laudos --nota 2 --executar      # reabre
"""
from __future__ import annotations

import argparse


def alvos(con, esq: str, nota: int, versao: str, limite: int | None = None) -> list[str]:
    """Laudos vigentes e lidos, com essa nota, cuja conferência válida é de outra versão; o maior pago primeiro."""
    return [p for (p,) in con.execute(
        f"""SELECT l.processo FROM "{esq}".laudos_v2 l JOIN (SELECT DISTINCT ON (ref) ref, em, versao FROM "{esq}".conferencia_e12
        WHERE alvo = 'laudo' AND estado = 'CONFERIDO' ORDER BY ref, em DESC) c ON c.ref = l.processo
        WHERE l.vigente AND l.grau_global = %s AND (l.cobertura->>'docs_julgados')::int > 0 AND c.em >= l.criado_em AND c.versao <> %s
        ORDER BY (l.laudo->>'ob_paga')::numeric DESC NULLS LAST, l.processo LIMIT %s""", (nota, versao, limite))]


def reabrir(fila, processos: list[str]) -> int:
    return len(fila.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = 0, erro_tipo = NULL, erro_resumo = NULL, efeito = NULL, dono = NULL, prazo = NULL, "
        "concluido_em = NULL, disponivel_em = now(), correlation_id = 'reconferir_laudos' WHERE chave = ANY(%s) AND estado = 'feito' "
        "RETURNING id", ([f"conferir:laudo:{p}" for p in processos],)).fetchall())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nota", type=int, required=True, choices=(1, 2, 3))
    ap.add_argument("--limite", type=int)
    ap.add_argument("--executar", action="store_true")
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import conferir as E12
    from compliance_agent.fluxo import fila
    con, f = E12.conectar({}), fila.conectar()
    try:
        ps = alvos(con, E12.esquema_vigente(), a.nota, E12.VERSAO_LAUDO, a.limite)
        estados = dict(f.execute("SELECT estado, count(*) FROM jobs WHERE chave = ANY(%s) GROUP BY 1", ([f"conferir:laudo:{p}" for p in ps],)).fetchall())
        n = reabrir(f, ps) if a.executar else 0
    finally:
        con.close()
        f.close()
    print(f"reconferir_laudos: nota {a.nota}, {len(ps)} laudos conferidos por versão anterior à {E12.VERSAO_LAUDO}; jobs {estados}, "
          f"{len(ps) - sum(estados.values())} sem job" + (f"; {n} devolvidos à fila" if a.executar else " (ensaio: nada gravado)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
