# -*- coding: utf-8 -*-
"""Captura dada por «feita» com documento sem PDF e sem motivo: reabre (24/12/2026).

Medido: 131 processos «feitos» com 4.173 documentos só com o texto do arquivo antigo (sem PDF), que a perícia exige.
Quem pedia o PDF era o E8, parado junto com a cota — a falta só apareceria ao religar. Aqui o pedido não gasta IA.
Fica de fora: restrito, anexo que o órgão nunca subiu, o que falhou 3 vezes (`capturar.motivos_irrecuperaveis`) e o processo com
`TETO` capturas em 7 dias (sem isto, falta sem motivo viraria laço).

    python -m tools.capturas_incompletas [--aplicar] [--max 300]
"""
from __future__ import annotations

import argparse
import json
from collections import Counter

from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import capturar as C

TETO = 3
PRIORIDADE = 28          # nunca < 26 a volume (faixa das rotinas)
# 26/12/2026: a conta de capturas era refeita para cada um dos 2 milhões de documentos e a consulta passou dos 180 s (5 tentativas,
# quarentena). Contada uma vez por processo: 25 s, mesma resposta.
# 26/12/2026: linha da carga de 24/11 sem nº do SEI (`pos:N`, fora da árvore lida) ou repetida (`sei:N#2`, o mesmo nº já baixado)
# não é peça que falta: 270003/002373/2024 tinha os 110 da árvore e era recapturado por 126 dessas.
_SQL = """
WITH feitos AS MATERIALIZED (
  SELECT substr(j.chave, 10) AS processo FROM {f}.jobs j WHERE j.tipo = 'capturar' AND j.estado IN ('feito', 'falhou_efeito')
  AND j.concluido_em < now() - interval '3 hours'),
no_teto AS MATERIALIZED (
  SELECT a.detalhe->>'processo' AS processo FROM {e}.aquisicao a WHERE a.fonte = %s AND a.criada_em > now() - interval '7 days'
  GROUP BY 1 HAVING count(*) >= %s),
sem_pdf AS MATERIALIZED (       -- 26/12/2026: `doc_id IN (d.doc_id, split_part(...))` impedia o hash e a consulta passava de 180 s; em 2 etapas, 16 s
  SELECT d.processo, d.doc_id FROM feitos JOIN {e}.documentos d USING (processo) WHERE NOT coalesce(d.restrito, false)
  AND NOT EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = d.processo AND v.doc_id = d.doc_id AND v.hash_de = 'binario'))
SELECT d.processo, array_agg(d.doc_id) FROM sem_pdf d
WHERE NOT EXISTS (SELECT 1 FROM no_teto t WHERE t.processo = d.processo)
  AND NOT EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = d.processo AND v.hash_de = 'binario'
                  AND v.doc_id = split_part(d.doc_id, '#', 1))
  AND (left(d.doc_id, 4) <> 'pos:' OR EXISTS (SELECT 1 FROM {e}.arvore_leitura l WHERE l.processo = d.processo
       AND l.docs @> jsonb_build_array(jsonb_build_object('doc_id', d.doc_id))))
GROUP BY 1 ORDER BY count(*), 1"""


def incompletos(con, esquema: str = "public", fluxo: str = "fluxo") -> dict[str, set[str]]:
    """{processo: documentos sem PDF e sem explicação}, do que falta menos para o que falta mais."""
    out = {}
    for proc, docs in con.execute(_SQL.format(e=esquema, f=fluxo), (C.FONTE, TETO)).fetchall():
        falta = set(docs) - set(C.motivos_irrecuperaveis(con, proc, set(docs)))
        if falta:
            out[proc] = falta
    return out


def reabrir(con, processos: list[str], fluxo: str = "fluxo") -> int:
    return con.execute(
        f"UPDATE {fluxo}.jobs SET estado = 'fila', tentativas = 0, disponivel_em = now(), erro_tipo = NULL, erro_resumo = NULL, "
        "efeito = NULL, dono = NULL, prazo = NULL, concluido_em = NULL, correlation_id = 'captura-incompleta', "
        "prioridade = least(prioridade, %s) WHERE tipo = 'capturar' AND chave = ANY(%s) "      # como `fila.enfileirar(reabrir)`
        "AND estado IN ('feito', 'falhou_efeito')", (PRIORIDADE, [f"capturar:{p}" for p in processos])).rowcount


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--max", type=int, default=300)
    a = ap.parse_args(argv)
    con = A.conectar()
    try:
        con.execute("SET statement_timeout = '180s'")
        alvo = incompletos(con)
        vez = list(alvo)[:a.max]
        n = reabrir(con, vez) if a.aplicar and vez else 0
        if not con.autocommit:
            con.commit()
    finally:
        con.close()
    faixa = Counter("até 10" if len(v) <= 10 else "11 a 100" if len(v) <= 100 else "mais de 100" for v in alvo.values())
    print(json.dumps({"ok": True, "processos": len(alvo), "documentos": sum(map(len, alvo.values())), "reabertos": n,
                      "por_tamanho": dict(faixa)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
