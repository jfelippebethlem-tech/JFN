# -*- coding: utf-8 -*-
"""Arquivo de um documento gravado como conteúdo de OUTRO: acha, separa e manda baixar de novo (23/12/2026).

O sinal: os mesmos bytes em dois documentos do mesmo processo, com títulos diferentes, vindos de capturas diferentes.
O dono é quem os teve PRIMEIRO — conferido pelo «código verificador» impresso no papel, com o sha do arquivo na mão:
certo em 275 de 276. As outras ligações vão inteiras para `versoes_trocadas` (captura_009; nada se apaga) e o documento
que ficou sem versão volta à captura. Título igual = o mesmo papel juntado duas vezes: fica, salvo documento FEITO NO SEI
(número sem parênteses), que imprime o próprio código e não pode ter os bytes de outro: 95 de 95 conferidos eram do primeiro
dono, e nenhum aparece entre os 3.183 papéis repetidos de verdade (25/12/2026). Ligação que já foi separada uma vez e voltou
por download novo também fica (sem isto haveria laço de recaptura). O mesmo documento com o número cortado no cadastro
(`pos:5`, `sei:1488942`) não é troca: 59 eram baixados de novo à toa.
    python -m tools.versoes_trocadas [--executar]
"""
from __future__ import annotations

import argparse
import json
import re
import sys

_RX_NUM = re.compile(r"[\s(]*\d{6,}\)?\s*$")
_RX_FEITO_NO_SEI = re.compile(r"[^\d(]\d{6,}\s*$")
# até 24/12/2026 a retomada devolvia o arquivo errado como recém-baixado: o que voltou antes disso não é download novo
_RETOMADA_CONSERTADA = "2026-12-25"
_SQL = """
WITH b AS (SELECT processo, doc_id, sha256, titulo, vista_em, aquisicao_id FROM versoes
           WHERE hash_de = 'binario' AND origem = 'sei:e3'),
     g AS (SELECT processo, sha256 FROM b GROUP BY 1, 2
           HAVING count(DISTINCT doc_id) > 1 AND count(DISTINCT aquisicao_id) > 1)
SELECT b.processo, b.sha256, b.doc_id, b.titulo, b.vista_em FROM b JOIN g USING (processo, sha256)
WHERE NOT EXISTS (SELECT 1 FROM versoes_trocadas t WHERE (t.processo, t.doc_id, t.sha256) = (b.processo, b.doc_id, b.sha256))
   OR b.vista_em < %s
"""


def titulo_sem_numero(t: str | None) -> str:
    return _RX_NUM.sub("", t or "").strip().lower()


def mesmo_documento(d1: str, t1: str, d2: str, t2: str) -> bool:
    """O mesmo documento, uma vez com o número (e o título) cortado no cadastro. Títulos já sem número."""
    (c, tc), (n, tn) = sorted(((d1, t1), (d2, t2)), key=lambda x: (not x[0].startswith("pos:"), len(x[0])))
    a, b = sorted((tc.rstrip(" -"), tn.rstrip(" -")), key=len)
    return (c.startswith("pos:") or n.startswith(c)) and len(a) >= 20 and b.startswith(a)


def trocadas(linhas) -> list[tuple[str, str, str, str]]:
    """[(processo, sha256, doc_id, título, vista_em)] → [(processo, doc_id, sha256, dono)] das ligações erradas. Puro."""
    grupos: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    do_sei = set()
    for p, s, d, t, v in linhas:
        grupos.setdefault((p, s), []).append((str(v), d, titulo_sem_numero(t)))
        if _RX_FEITO_NO_SEI.search(t or ""):
            do_sei.add((p, d))
    out = []
    for (p, s), g in grupos.items():
        primeiro = min(v for v, _, _ in g)
        donos = sorted(d for v, d, _ in g if v == primeiro)
        dos_donos = [(d, t) for v, d, t in g if v == primeiro]
        titulos = {t for _, t in dos_donos}
        out += [(p, d, s, donos[0]) for v, d, t in g if v != primeiro and (t not in titulos or (p, d) in do_sei)
                and not any(mesmo_documento(d, t, x, tx) for x, tx in dos_donos)]
    return sorted(out)


def separar(con, alvo: list[tuple[str, str, str, str]]) -> list[str]:
    """Move as ligações (numa transação) e devolve os processos com documento que ficou sem versão nenhuma do E3."""
    if not alvo:
        return []
    p, d, s, dono = (list(x) for x in zip(*alvo))
    with con.transaction():
        con.execute("INSERT INTO versoes_trocadas(processo, doc_id, sha256, dono, linha) "
                    "SELECT v.processo, v.doc_id, v.sha256, a.dono, to_jsonb(v) FROM versoes v JOIN "
                    "unnest(%s::text[], %s::text[], %s::text[], %s::text[]) a(processo, doc_id, sha256, dono) "
                    "USING (processo, doc_id, sha256) ON CONFLICT DO NOTHING", (p, d, s, dono))
        con.execute("DELETE FROM versoes v USING unnest(%s::text[], %s::text[], %s::text[]) a(processo, doc_id, sha256) "
                    "WHERE (v.processo, v.doc_id, v.sha256) = (a.processo, a.doc_id, a.sha256) AND EXISTS "
                    "(SELECT 1 FROM versoes_trocadas t WHERE (t.processo, t.doc_id, t.sha256) = "
                    "(v.processo, v.doc_id, v.sha256))", (p, d, s))
        # o texto do acervo antigo contaria como «já capturado» e a árvore diria que nada falta (46 de 115 em 23/12/2026)
        con.execute("INSERT INTO recaptura_pedida(processo, doc_id, motivo) SELECT DISTINCT a.processo, a.doc_id, "
                    "'arquivo era de outro documento' FROM unnest(%s::text[], %s::text[]) a(processo, doc_id) "
                    "WHERE NOT EXISTS (SELECT 1 FROM versoes v WHERE v.processo = a.processo AND v.doc_id = a.doc_id AND "
                    "v.hash_de = 'binario') ON CONFLICT DO NOTHING", (p, d))
    return [x for (x,) in con.execute(
        "SELECT DISTINCT a.processo FROM unnest(%s::text[], %s::text[]) a(processo, doc_id) WHERE NOT EXISTS (SELECT 1 "
        "FROM versoes v WHERE v.processo = a.processo AND v.doc_id = a.doc_id AND v.hash_de = 'binario') ORDER BY 1",
        (p, d))]


def separar_textos(con) -> int:
    """O texto tirado do arquivo errado também sai de `versoes` (1.905 em 23/12/2026): ele responderia por um documento que
    não é o seu. Fica o texto que o arquivo certo do documento também dá."""
    n = 0
    for (p,) in con.execute("SELECT DISTINCT processo FROM versoes_trocadas ORDER BY 1").fetchall():
        # um processo por vez: de uma vez só o banco varria a `transformacao` inteira (parado aos 2 min em 23/12/2026)
        n += con.execute("""WITH errado AS (
            SELECT DISTINCT ON (v.doc_id, v.sha256) v.processo, v.doc_id, v.sha256, t.dono, to_jsonb(v) AS linha
            FROM versoes_trocadas t
            JOIN transformacao tr ON (tr.processo, tr.doc_id, tr.entrada_sha) = (t.processo, t.doc_id, t.sha256)
            JOIN versoes v ON (v.processo, v.doc_id, v.sha256) = (t.processo, t.doc_id, tr.saida_sha) AND v.hash_de = 'texto'
            WHERE t.processo = %(p)s AND tr.processo = %(p)s AND v.processo = %(p)s
              AND NOT EXISTS (SELECT 1 FROM transformacao u JOIN versoes b ON b.processo = u.processo AND b.doc_id = u.doc_id
                              AND b.sha256 = u.entrada_sha AND b.hash_de = 'binario'
                              WHERE u.processo = %(p)s AND u.doc_id = t.doc_id AND u.saida_sha = tr.saida_sha)),
          guardado AS (INSERT INTO versoes_trocadas(processo, doc_id, sha256, dono, linha) SELECT * FROM errado
                       ON CONFLICT DO NOTHING)
          DELETE FROM versoes v USING errado e WHERE (v.processo, v.doc_id, v.sha256) = (e.processo, e.doc_id, e.sha256)
            AND v.hash_de = 'texto'""", {"p": p}).rowcount
    return n


def reabrir_arvores(cf, processos: list[str]) -> int:
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    g = G.carregar()
    c, base = g.contrato_do_estagio("E2"), g.payload_do_estagio("E2")
    return sum(1 for p in processos if fila.enfileirar(
        cf, "arvore", f"arvore:{p}", {**base, "processo": p, "origem": "versoes_trocadas"}, prioridade=c["prioridade"],
        recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
        correlation_id="versoes_trocadas", reabrir=True) is not None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--executar", action="store_true")
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.fluxo import fila
    con = A.conectar()
    try:
        alvo = trocadas(con.execute(_SQL, (_RETOMADA_CONSERTADA,)).fetchall())
        r = {"ligacoes": len(alvo), "processos": len({x[0] for x in alvo}), "executado": a.executar}
        if a.executar:
            sem = separar(con, alvo)
            cf = fila.conectar()
            try:                       # o texto sai mesmo sem ligação nova: ele pode nascer depois de o arquivo ser separado
                r.update(textos=separar_textos(con), sem_versao=len(sem), arvores_reabertas=reabrir_arvores(cf, sem))
            finally:
                cf.close()
    finally:
        con.close()
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
