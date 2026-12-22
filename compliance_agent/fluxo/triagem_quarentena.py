# -*- coding: utf-8 -*-
"""Triagem automática da quarentena — o remédio `quarentena` do E18 (fluxo/remedios.REMEDIOS, SLO fila_quarentena).

Gabarito: a triagem manual de 4/12/2026 (1.255 jobs presos, um por um — vault/refatoracao/UNTANGLE-2026-12-04.md).
Só as classes que lá se mostraram MECÂNICAS viram regra; o resto continua «só por gente» e a saúde as nomeia.

  R1 superado        rotina da AGENDA ou do religar (chave `…:agenda:…`/`…:religar:…`) com execução POSTERIOR do mesmo tipo em `feito`
                     ⇒ cancelado (o horário seguinte já fez o trabalho; a linha antiga só sujava a saúde)
  R2 trava_ocupada   «trava … ocupada (a rotina já roda fora deste job)» ⇒ cancelado (correto: rodou fora)
  R3 transitorio     tempo estourado, SIGTERM/SIGKILL (também o do governador), rede caída, WSL sem instância, 5xx do provedor, GPU em falha
                     (CUDA), lease vencido (nó caiu), e o que o próprio código marca «tento de novo» ⇒ volta à fila,
                     no MÁXIMO `MAX_REABERTURAS` vezes por chave (contador em payload.triagem) e só depois de `ESPERA_S`
                     na quarentena — nunca laço

  R4 binario_achado  «… não é a versão …» de um sha que o índice `binario_onde` SABE onde está ⇒ volta à fila (mesmo teto). 22/12/2026:
                     ~240 presos do dia em que a VM-3 não estava nas rotas; o arquivo certo estava lá

NÃO toca (fica para gente): `fora_de_alcance` (SEI RESTRITO etc.), ErroPermanente de conteúdo («não é a versão»,
«sha256 diferente») sem o binário no índice, decisão do dono (calibrar sem fonte), rotina de agenda sem execução posterior boa (defeito vivo:
a folha do Estado ficou 8 dias assim — reabrir esconderia). Nunca apaga linha (runbook do SLO).

    python -m compliance_agent.fluxo.triagem_quarentena            # simula: o que faria e por quê
    python -m compliance_agent.fluxo.triagem_quarentena --aplicar
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter

MAX_REABERTURAS = 2
ESPERA_S = 3600
_RX_TRAVA = re.compile(r"trava \S+ ocupada \(a rotina já roda fora deste job\)")
_RX_TRANSITORIO = re.compile(
    r"rc=(?:124|-15|-9)\b|tempo estourado|timed out after|Connection timed out|not responding|Connection reset"
    r"|E_ILLEGAL_STATE_CHANGE|Internal Server Error|\b50[234]\b|chrome-error://"
    r"|ERR_CONNECTION_(?:CLOSED|RESET|REFUSED)|ERR_TIMED_OUT|UNEXPECTED_EOF_WHILE_READING|Broken pipe"  # 9/12: rajada SEI
    r"|\[Errno 19\] No such device"  # 9/12: HD2 (/mnt/f) obsoleto após reinício do it-campo — 643 OCR presos
    # 11/12: queda da GPU do it-campo (TDR 09/12) — o próprio código já declara o transitório na mensagem
    r"|tento de novo|HD desligado\?|CUDA error\(\d+\)|cudaError|lease vencido"
    # 16/12: SIGKILL do governador por pressão de memória do NÓ (31 confirmar_ocr presos; a causa — 1,5 GB de páginas
    # por job — saiu em 6e1409c8). A morte diz da máquina naquela hora, não do documento
    r"|morto pelo governador"
    # 21/12: VM-2 caiu à tarde de 20/12 — o texto não puxou o binário dela (rsync rc=12 «connection unexpectedly
    # closed», rc=255 ssh). ~570 presos. É a rede daquela hora; rc=23 (arquivo ausente na origem) NÃO entra
    r"|rsync falhou: \S+ rc=(?:12|255)\b")
_RX_VERSAO = re.compile(r"não é a versão")
_RX_NUNCA = re.compile(r"\[fora_de_alcance\]|não é a versão|sha256 diferente|não está no config/fluxo\.yaml"
                       r"|fonte de conferidos inexistente")


def classificar(tipo: str, chave: str, erro: str, reaberturas: int, feito_depois: bool,
                 binario_achado: bool = False) -> str | None:
    """A regra que vale para o job, ou None (fica para gente). Puro."""
    erro = erro or ""
    if binario_achado and _RX_VERSAO.search(erro) and reaberturas < MAX_REABERTURAS:
        return "R4_binario_achado"
    if _RX_NUNCA.search(erro):
        return None
    if (":agenda:" in chave or ":religar:" in chave) and feito_depois:      # religar = disparo único (O9.0)
        return "R1_superado"
    if _RX_TRAVA.search(erro):
        return "R2_trava_ocupada"
    if _RX_TRANSITORIO.search(erro) and reaberturas < MAX_REABERTURAS and ":agenda:" not in chave:
        return "R3_transitorio"            # rotina de agenda transitória espera o próximo horário (R1 a encerra)
    return None


# 21/12/2026: o EXISTS por linha varria 1,3 milhão de jobs para CADA um dos 4 mil em quarentena (> 3 min com o PG
# ocupado, toda rodada). «Feito depois» só decide agenda/religar (`classificar`): um máximo por tipo, só desses tipos.
_SQL_CANDIDATOS = """
WITH q AS MATERIALIZED (
  SELECT id, tipo, chave, erro_resumo, payload, concluido_em, (chave LIKE '%%:agenda:%%' OR chave LIKE '%%:religar:%%') AS unico
  FROM jobs WHERE estado = 'quarentena' AND concluido_em < now() - make_interval(secs => %s)),
u AS MATERIALIZED (
  SELECT tipo, max(concluido_em) AS em FROM jobs
  WHERE estado = 'feito' AND tipo = ANY(ARRAY(SELECT DISTINCT tipo FROM q WHERE unico)) GROUP BY tipo)
SELECT q.id, q.tipo, q.chave, coalesce(q.erro_resumo, ''), coalesce((q.payload->'triagem'->>'n')::int, 0),
       q.unico AND coalesce(u.em > q.concluido_em, false), q.payload->>'sha256'
FROM q LEFT JOIN u USING (tipo)"""


def _achados(con, linhas) -> set[str]:
    """Dos sha256 dos jobs «não é a versão», os que o índice de binários sabe onde estão (sem o índice: nenhum)."""
    shas = sorted({x[6] for x in linhas if x[6] and _RX_VERSAO.search(x[3])})
    if not shas or con.execute("SELECT to_regclass('public.binario_onde')").fetchone()[0] is None:
        return set()
    return {x[0] for x in con.execute("SELECT DISTINCT sha256 FROM public.binario_onde WHERE sha256 = ANY(%s)", (shas,))}


def triar(con, aplicar: bool = False, espera_s: int = ESPERA_S) -> dict:
    regras: dict[int, tuple[str, str, str]] = {}
    linhas = con.execute(_SQL_CANDIDATOS, (espera_s,)).fetchall()
    achados = _achados(con, linhas)
    for jid, tipo, chave, erro, n, depois, sha in linhas:
        r = classificar(tipo, chave, erro, n, depois, sha in achados)
        if r:
            regras[jid] = (r, tipo, chave)
    por = Counter(r for r, _, _ in regras.values())
    if aplicar and regras:
        with con.transaction():
            for jid, (r, _, _) in regras.items():
                nota = json.dumps({"regra": r})
                if r in ("R3_transitorio", "R4_binario_achado"):
                    con.execute(
                        "UPDATE jobs SET estado = 'fila', tentativas = 0, dono = NULL, prazo = NULL, concluido_em = NULL, "
                        "disponivel_em = now(), erro_tipo = 'reaberto', "
                        "payload = jsonb_set(payload, '{triagem}', jsonb_build_object('n', "
                        "coalesce((payload->'triagem'->>'n')::int, 0) + 1, 'ultima', %s::jsonb, 'em', now()::text)), "
                        "erro_resumo = 'triagem_quarentena ' || %s || ': ' || left(coalesce(erro_resumo, ''), 300) "
                        "WHERE id = %s AND estado = 'quarentena'", (nota, r, jid))
                else:
                    con.execute(
                        "UPDATE jobs SET estado = 'cancelado', erro_resumo = 'triagem_quarentena ' || %s || ': ' || "
                        "left(coalesce(erro_resumo, ''), 300) WHERE id = %s AND estado = 'quarentena'", (r, jid))
    return {"aplicado": aplicar, "total": len(regras), "por_regra": dict(por),
            "amostra": [{"regra": r, "tipo": t, "chave": c[:90]} for r, t, c in list(regras.values())[:10]]}


def remediar(_mundo=None, aplicar: bool = True) -> dict:
    """Assinatura de `remedios.REMEDIOS`: devolve {acao, motivo}. `curado` quando agiu, `nada` sem candidato."""
    from compliance_agent.fluxo.fila import conectar
    con = conectar()
    try:
        r = triar(con, aplicar=aplicar)
    finally:
        con.close()
    return {"acao": "curado" if r["total"] else "nada",
            "motivo": f"{r['total']} job(s) da quarentena triado(s) {r['por_regra']}" if r["total"]
            else "nenhum job da quarentena casa com R1–R4 (o resto é só por gente)"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m compliance_agent.fluxo.triagem_quarentena")
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)
    from compliance_agent.fluxo.fila import conectar
    con = conectar()
    try:
        print(json.dumps(triar(con, aplicar=a.aplicar), ensure_ascii=False, indent=1))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
