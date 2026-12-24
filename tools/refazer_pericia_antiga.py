# -*- coding: utf-8 -*-
"""Laudo de modelo fraco com motivo concreto de erro volta à perícia (dono, 24/12/2026: «nada de gastar cota com repericias
desnecessarias, a menos que elas tenham sido feitas pelas ias fracas anteriores e estiverem erradas»).

Volta só quem foi julgado por modelo anterior ao Sonnet 5.6/Opus 5.5 E tem um motivo: rebaixado ou contestado na conferência;
documento lido depois do laudo; ou achado em ponto cuja regra mudou. Número de versão antigo não é motivo: é contado no log.
Só completa até `--teto` perícias prontas na fila (a nova vem antes: dono, 18/12), período Couto e maior OB paga primeiro,
prioridade do contrato do estágio. Quem rodou há menos de REPETE_DIAS não volta: seria laço.

    JFN_FATOS_FONTE=data/compliance.db .venv/bin/python -m tools.refazer_pericia_antiga [--teto 5] [--aplicar]
"""
from __future__ import annotations

import argparse
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from compliance_agent import laudos_painel as LP
from compliance_agent.aplicacao.estagios import fatos as E8
from compliance_agent.aplicacao.estagios import periciar as E11
from compliance_agent.fluxo import fila
from compliance_agent.fluxo import grafo as G
from compliance_agent.ob_processo import chave_processo

TETO = 5
REPETE_DIAS = 7
FORTES = {"sonnet": (5, 6), "opus": (5, 5), "fable": (5, 0)}
# ponto → dia em que a pergunta dele mudou (o achado anterior respondeu a outra pergunta). Conferido em 24/12/2026: do pv2 ao
# pv3 só ENTRARAM pontos (S7, O8, X7, C8), e ponto novo não tem achado antigo. Quem mudar a pergunta de um ponto anota aqui.
PONTO_MUDOU: dict[str, str] = {}
CONFERENCIA, DOCUMENTO, PONTO = "conferencia", "documento_novo", "ponto_mudou"


def fraco(modelo: str) -> bool:
    m = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2})\b)?", modelo or "")
    return not m or m[1] not in FORTES or (int(m[2]), int(m[3] or 0)) < FORTES[m[1]]


def motivos(pg, cap, esq: str) -> tuple[dict[str, str], int]:
    """({processo: motivo}, quantos laudos antigos não têm motivo para refazer)."""
    linhas = pg.execute(
        "SELECT processo, modelo, criado_em, (prompt_version, estagio_versao) IS DISTINCT FROM (%s, %s), "
        "ARRAY(SELECT jsonb_path_query(laudo, '$.eixos.*.achados[*].ponto') #>> '{}') "
        "FROM laudos_v2 WHERE vigente AND (cobertura->>'docs_julgados')::int > 0", (E11.PROMPT_VERSION, E11.VERSAO)).fetchall()
    fracos = {p: (em, pontos) for p, modelo, em, _, pontos in linhas if fraco(modelo)}
    contra = {p for p, (v, _) in LP.vereditos(pg, esq).items() if v in LP.CONTRA}
    ultimo = dict(cap.execute(
        "SELECT processo, max(em) FROM (SELECT processo, doc_id, min(criada_em) AS em FROM transformacao WHERE processo = ANY(%s) "
        "AND tipo IN ('texto_nativo', 'ocr') AND saida_sha IS NOT NULL GROUP BY 1, 2) d GROUP BY 1", (list(fracos),)).fetchall())
    out = {}
    for p, (em, pontos) in fracos.items():
        if p in contra:
            out[p] = CONFERENCIA
        elif p in ultimo and ultimo[p] > em:
            out[p] = DOCUMENTO
        elif any(em.date().isoformat() < PONTO_MUDOU.get(x, "") for x in pontos):
            out[p] = PONTO
    return out, sum(1 for p, _, _, velho, _ in linhas if (velho or p in fracos) and p not in out)


def refazer(cf, porque: dict[str, str], valores: dict, teto: int = TETO, aplicar: bool = True) -> list[str]:
    """Processos devolvidos à perícia nesta rodada, na ordem em que entram."""
    prontas = cf.execute("SELECT count(*) FROM jobs WHERE tipo = 'periciar' AND estado = 'fila' AND disponivel_em <= now()").fetchone()[0]
    if prontas >= teto:
        return []
    livres = {r[0]: r[1] for r in cf.execute(
        "SELECT chave, payload FROM jobs WHERE chave = ANY(%s) AND estado IN ('feito', 'falhou_efeito') "
        "AND concluido_em < now() - make_interval(days => %s)", ([f"periciar:{p}" for p in porque], REPETE_DIAS))}

    def ordem(p):
        ob, couto = valores.get(chave_processo(p), (0.0, False))
        return (not couto, -ob, p)
    vez = sorted((p for p in porque if f"periciar:{p}" in livres), key=ordem)[:teto - prontas]
    g = G.carregar_grafo_cache()
    ek = next(k for k, e in g.estagios.items() if e.tipo == "periciar")
    c = g.contrato_do_estagio(ek)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for p in vez if aplicar else []:
        payload = {**g.payload_do_estagio(ek), **livres[f"periciar:{p}"], "processo": p, "refazer_por": porque[p]}
        payload.pop("refazer", None)
        if porque[p] != DOCUMENTO:           # documento novo: lê só o que entrou; nos outros o que já foi julgado não vale
            payload["refazer"] = agora
        fila.enfileirar(cf, "periciar", f"periciar:{p}", payload, prioridade=c["prioridade"], recursos=c["recursos"], volta=c["volta"],
                        no_preferido=c["no_preferido"], correlation_id=f"refazer:{p}", reabrir=True)
    return vez


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--teto", type=int, default=TETO)
    ap.add_argument("--aplicar", action="store_true", help="sem isto só mostra a vez")
    a = ap.parse_args(argv)
    local = Path(__file__).resolve().parents[1] / "data" / "compliance.db"
    if not os.environ.get(E8.ENV_FONTE) and local.exists():
        os.environ[E8.ENV_FONTE] = str(local)
    f = E8.abrir_fonte(None)
    try:
        valores = E8.ob_paga_por_processo(f)
    finally:
        f.close()
    pg, cap, cf = E11.conectar(), E8._conectar_captura({}), fila.conectar()
    try:
        porque, sem_motivo = motivos(pg, cap, E11.esquema_vigente())
        vez = refazer(cf, porque, valores, a.teto, a.aplicar)
    finally:
        for c in (pg, cap, cf):
            c.close()
    print(f"refazer_pericia_antiga: {len(vez)} laudo(s) {'de volta à perícia' if a.aplicar else 'na vez (ensaio)'}: "
          f"{', '.join(f'{p} ({porque[p]})' for p in vez) or 'nenhum'}; com motivo {dict(Counter(porque.values()))}; "
          f"{sem_motivo} antigos sem motivo para refazer")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
