# -*- coding: utf-8 -*-
"""FICHA OFICIAL do processo para a perícia (E11) — o que as fontes OFICIAIS já sabem e os autos lidos não mostram.

Por que existe (medido 4/12/2026 nos 418 laudos julgados): o laudo recebia só o texto das peças e o TOTAL pago.
  · pontos contábeis O2/O3 (empenho prévio, OB ≤ liquidado) ficavam 88–90% `indeterminado` — as datas e as NL de cada
    OB estão no SIAFE, não na fatia;
  · contratação/preço ~85% `indeterminado` — o processo lido é, em geral, o de PAGAMENTO; a contratação e os aditivos
    moram em outros processos (a FAMÍLIA: quem ele cita e quem o cita);
  · 193 processos com 390 indícios dos detectores (E10) e NENHUM com laudo que os visse: `periciar(sinais=…)` existia
    e o handler nunca passava (186 desses achados ligam VÁRIOS processos e nem tinham `processo` preenchido).

Regra: a ficha é CONTEXTO CALCULADO (como o cérebro e os sinais) — orienta o que procurar e permite confrontar; NÃO é
documento dos autos e NÃO pode ser citada. Divergência entre ficha e autos é, ela mesma, coisa a apontar (com a citação
do documento). Fonte ausente = INDISPONÍVEL declarado (nunca "nada consta").
"""
from __future__ import annotations

import sqlite3

from compliance_agent import vigencia as V

MAX_OBS = 25            # OBs listadas (as mais recentes); o total e a contagem vêm sempre inteiros
MAX_FAMILIA = 15
MAX_SINAIS = 30
TABELA_FAMILIA = "sei_familia"          # embutida na cópia distribuída da fonte (fonte_coleta.distribuir)


def _tem(con, t: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None


def familia(fonte: sqlite3.Connection, processo: str) -> dict:
    """Processos que ESTE cita e que o CITAM (nº de documentos que citam), da tabela embutida na fonte."""
    con, propria = fonte, False
    if not _tem(fonte, TABELA_FAMILIA):          # nó: a família vem em arquivo próprio ao lado da fonte
        from compliance_agent.fluxo.fonte_coleta import FAMILIA_DB
        if not FAMILIA_DB.is_file():
            return {"estado": "INDISPONIVEL", "motivo": "mapa de família ausente neste nó"}
        con, propria = sqlite3.connect(f"file:{FAMILIA_DB}?mode=ro", uri=True), True
    n = V.so_digitos(processo)
    out = {"estado": "OK", "cita": [], "citado_por": []}
    try:
        rows = con.execute(
            f"SELECT outro, direcao, n_docs, no_acervo FROM {TABELA_FAMILIA} WHERE processo_norm = ? "
            f"ORDER BY n_docs DESC", (n,)).fetchall()
    finally:
        if propria:
            con.close()
    for outro, direcao, k, no_acervo in rows:
        lista = out["cita" if direcao == "cita" else "citado_por"]
        if len(lista) < MAX_FAMILIA:
            lista.append({"processo": outro, "n_docs": k, "no_acervo": bool(no_acervo)})
    return out


def obs(fonte: sqlite3.Connection, processo: str) -> dict:
    """OB PAGAS do processo (régua única `ob_processo`), com data, valor efetivo, NL e credor."""
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None
    if d is None or d.get("total") is None:
        return {"estado": "INDISPONIVEL", "motivo": "nenhuma OB paga ligada pelo nº do processo (não prova ausência)"}
    itens = sorted(({"data": V.iso(o.get("data")), "valor": float(o.get("valor_efetivo") or 0), "nl": o.get("nl"),
                     "numero_ob": o.get("numero_ob"), "credor": o.get("credor"), "ug": o.get("ug")}
                    for o in d.get("obs") or [] if float(o.get("valor_efetivo") or 0) > 0),
                   key=lambda x: x["data"] or "", reverse=True)
    return {"estado": "OK", "total": round(float(d["total"]), 2), "n": len(itens), "itens": itens[:MAX_OBS]}


def sinais_e10(processo: str, con=None) -> list[dict]:
    """Indícios dos detectores (E10) ligados ao processo — pelo `processo` único OU pelo vínculo com vários."""
    from compliance_agent.aplicacao.estagios import detectar as D
    esq = D.esquema_vigente()
    dig = V.so_digitos(processo)
    if not dig:
        return []
    proprio = con is None
    con = con or D.conectar({})
    try:
        rows = con.execute(
            f'SELECT e.regra_id, a.estado, a.observacao, a.hipoteses_alternativas FROM "{esq}".execucao_regra e '
            f'JOIN "{esq}".achado a ON a.execucao_regra_id = e.id WHERE a.status <> \'arquivado\' AND a.estado IN (\'INDICIO\', \'INCERTO\') AND '
            # pelos DÍGITOS: o E10 grava `SEI-310003/…` e `310003/…` (medido 4/12); a perícia usa a forma sem prefixo
            "(regexp_replace(coalesce(e.processo, ''), '\\D', '', 'g') = %s OR EXISTS (SELECT 1 FROM "
            "jsonb_array_elements(coalesce(e.resultado->'vinculo_processo'->'processos', '[]'::jsonb)) x "
            "WHERE regexp_replace(coalesce(x->>'processo', ''), '\\D', '', 'g') = %s)) ORDER BY e.id DESC LIMIT %s",
            (dig, dig, MAX_SINAIS * 3)).fetchall()
    finally:
        if proprio:
            con.close()
    out, vistos = [], set()
    for r in rows:                      # o mesmo indício volta por rodada/escopo: um por (detector, resumo)
        if (r[0], r[2]) in vistos:
            continue
        vistos.add((r[0], r[2]))
        out.append({"detector": r[0], "estado": r[1], "resumo": r[2],
                    "hipoteses_inocentes": [h for h in (r[3] or []) if isinstance(h, str)][:3]})
    return out[:MAX_SINAIS]


def ficha(fonte: sqlite3.Connection, processo: str) -> dict:
    return {"vigencia": V.do_processo(fonte, V.so_digitos(processo)), "obs": obs(fonte, processo),
            "familia": familia(fonte, processo)}


def _moeda(v) -> str:
    from compliance_agent.reporting.intel_base import moeda
    return f"R$ {moeda(float(v or 0))}"


def bloco(f: dict | None) -> list[str]:
    """Linhas da FICHA OFICIAL para as instruções da fatia (o chamador mascara com o mapa da fatia)."""
    if not f:
        return ["FICHA OFICIAL: INDISPONÍVEL (não montada) — não é 'nada consta'"]
    ln = ["=== FICHA OFICIAL (SIGA, TCE-RJ, SIAFE, mapa de família) — CALCULADA POR CÓDIGO; NÃO é documento dos autos e "
          "NÃO pode ser citada. Use para saber O QUE procurar e para CONFRONTAR: divergência entre ficha e autos é "
          "achado a apontar com a citação do documento ==="]
    vg = f.get("vigencia") or {}
    if vg.get("contratos"):
        ln.append(f"CONTRATOS no SIGA (situação do processo em {vg.get('hoje')}: {vg.get('situacao')}):")
        for c in vg["contratos"][:10]:
            tce, orig = c.get("tce") or {}, c.get("original")
            ln.append(f"- contratação {c.get('contratacao')} | {c.get('tipo')} | status {c.get('status')} | vigência "
                      f"{c.get('inicio') or '?'} a {c.get('fim') or '?'} | {_moeda(c.get('valor'))} | classe "
                      f"{c.get('classe')} | última OB ao contratado {c.get('ultima_ob_ao_contratado') or '—'}"
                      + (f" | TCE-RJ: {tce.get('tce_status')} até {tce.get('tce_fim') or '?'}"
                         f"{'' if tce.get('concorda', True) else ' (DIVERGE do SIGA)'}" if tce else "")
                      + f" | objeto: {str(c.get('objeto') or '')[:160]}")
            if orig:
                ln.append(f"  TERMO ORIGINAL dessa contratação no PNCP: vigência {orig['inicio']} a {orig['fim']}"
                          + (f" | {_moeda(orig['valor'])}" if orig.get("valor") else "")
                          + (f" | {orig['termos']} termo(s) posterior(es): a vigência e o valor da linha acima são os do último; o "
                             f"contrato começou em {orig['inicio']}" if orig["termos"]
                             else " | sem termo posterior no PNCP: o SIGA e o PNCP divergem")
                          + (f" | {orig['vao_dias']} dia(s) entre o fim do original e o início da linha acima: confira nos autos se "
                             "outro termo cobre" if orig["vao_dias"] else ""))
    else:
        ln.append(f"CONTRATOS no SIGA: {vg.get('situacao') or 'INDISPONIVEL'} — {vg.get('motivo') or 'nenhum pelo nº do processo'}")
    ob = f.get("obs") or {}
    if ob.get("estado") == "OK":
        ln.append(f"OB PAGAS (SIAFE): {ob['n']} OB, total {_moeda(ob['total'])}; as {len(ob['itens'])} mais recentes "
                  "(data | valor | NL | nº OB | credor | UG) — compare datas com empenho, liquidação e atesto dos autos:")
        ln += [f"- {o['data'] or '?'} | {_moeda(o['valor'])} | NL {o['nl'] or '?'} | {o['numero_ob'] or '?'} | "
               f"{o['credor'] or '?'} | {o['ug'] or '?'}" for o in ob["itens"]]
    else:
        ln.append(f"OB PAGAS (SIAFE): INDISPONÍVEL — {ob.get('motivo')}")
    fa = f.get("familia") or {}
    if fa.get("estado") == "OK" and (fa["cita"] or fa["citado_por"]):
        ln.append("FAMÍLIA (outros processos ligados por citação — a contratação, os aditivos e os pagamentos costumam "
                  "estar neles; o que só se resolve lá é LACUNA com diligência nomeando o processo):")
        ln += [f"- este processo CITA {x['processo']} ({x['n_docs']} doc.){'' if x['no_acervo'] else ' — fora do acervo'}"
               for x in fa["cita"]]
        ln += [f"- é CITADO POR {x['processo']} ({x['n_docs']} doc.){'' if x['no_acervo'] else ' — fora do acervo'}"
               for x in fa["citado_por"]]
    else:
        ln.append(f"FAMÍLIA: {fa.get('estado') or 'INDISPONIVEL'}{' — ' + fa['motivo'] if fa.get('motivo') else ' — nenhuma citação cruzada'}")
    ln.append("=== FIM DA FICHA OFICIAL ===")
    return ln
