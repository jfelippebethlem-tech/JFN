# -*- coding: utf-8 -*-
"""A/B do FUNIL da perícia (E11) × perícia atual do Opus — obrigatório antes de ligar `JFN_PERICIA_FUNIL`.

Critério do dono (29/11/2026): em 20 processos estratificados (valor alto incluso), funil + Sonnet × Opus:
concordância de grau global ≥ 95%, ZERO grau 2 perdido, tokens medidos (entrada, saída, cache).

REFERÊNCIA (não se paga o Opus de novo): o grau global da perícia integral do Opus já gravada em `compliance.db`,
tabela `pericia_integral` (eixo `_global`, modelo `claude:claude-opus*` ou `agente Claude Code*`), máximo por processo.

    python tools/ab_pericia_funil.py selecionar [--n 20]        # custo zero: estratos + estado da camada de regras
    python tools/ab_pericia_funil.py estimar                    # custo zero: tokens do funil × E11 inteiro
    python tools/ab_pericia_funil.py rodar --lote 3             # GASTA a assinatura (respeita a trava de ritmo)
    python tools/ab_pericia_funil.py relatorio

Estado em `data/ab_pericia_funil.json`. Nada é gravado no PG (laudo com `gravar=False`).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
ESTADO = RAIZ / "data" / "ab_pericia_funil.json"
DB = RAIZ / "data" / "compliance.db"
_SQL_OPUS = ("SELECT processo, max(grau), max(valor_pago) FROM pericia_integral WHERE eixo = '_global' AND "
             "(modelo LIKE 'claude:claude-opus%' OR modelo LIKE 'agente Claude Code%') GROUP BY processo")
_RX_TOK = re.compile(r"tarefa=pericia_integral ok modelo=(\S+) .*?tok in=(\d+) cw=(\d+) cr=(\d+) out=(\d+)")


def _ler() -> dict:
    try:
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"itens": []}


def _gravar(d: dict) -> None:
    ESTADO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _fatos(pg, processo: str) -> list[dict]:
    from compliance_agent.aplicacao.estagios import fatos as E8
    return [{"doc_id": r[0], "tipo": r[1], "valor": r[2], "descricao": r[3], "citacao": r[4]} for r in pg.execute(
        "SELECT doc_id, tipo, valor, descricao, citacao FROM fatos WHERE processo = %s AND estado = %s",
        (processo, E8.VERIFICADO)).fetchall()]


def _cnpj(fatos):
    return next((f["valor"] for f in fatos if f["tipo"] == "cnpj" and
                 len(re.sub(r"\D", "", str(f["valor"] or ""))) == 14), None)


def estratos(cands: list[dict], n: int) -> list[dict]:
    """Todos os grau 2 (até metade), depois os de maior valor, depois grau 0/1 de valor baixo — determinístico."""
    g2 = sorted([c for c in cands if c["grau_opus"] == 2], key=lambda c: -(c["ob"] or 0))[: n // 2]
    resto = [c for c in cands if c not in g2]
    alto = sorted([c for c in resto if (c["ob"] or 0) >= 1e7], key=lambda c: -(c["ob"] or 0))[: max(1, n // 5)]
    baixo = sorted([c for c in resto if c not in alto], key=lambda c: c["processo"])
    out = g2 + alto
    for c in baixo:
        if len(out) >= n:
            break
        out.append(c)
    return out[:n]


def selecionar(n: int) -> int:
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
    pg = E8.conectar(None)
    com = {chave_processo(r[0]): r[0] for r in pg.execute(
        "SELECT DISTINCT processo FROM fatos WHERE estado = %s", (E8.VERIFICADO,)).fetchall()}
    cands = []
    for proc, g, _v in con.execute(_SQL_OPUS).fetchall():
        k = chave_processo(proc)
        if k not in com or g not in (0, 1, 2):
            continue
        from compliance_agent.aplicacao.estagios import periciar as P
        try:
            if P.preparar(com[k], []).fora_da_porta:       # texto à espera na origem: nem o E11 julga — fora do A/B
                continue
        except (P.ErroPermanente, OSError, ValueError, KeyError):   # sem acervo neste nó: fora do A/B
            continue
        d = obs_por_processo(con, [com[k]], autos=True, so_pagos=True).get(k)
        cands.append({"processo": com[k], "grau_opus": g, "ob": None if not d else d.get("total"),
                      "datas_ob": (d or {}).get("datas")})
    sel = estratos(cands, n)
    _gravar({"criado": time.strftime("%Y-%m-%d %H:%M"), "candidatos": len(cands), "itens": sel})
    print(f"{len(sel)} de {len(cands)} candidatos (grau 2: {sum(c['grau_opus'] == 2 for c in sel)})")
    return 0


def estimar() -> int:
    """Custo zero: tamanho do pedido do funil (1 chamada) × do E11 atual (todas as fatias)."""
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent import pericia_regras as PR
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import pericia_funil as F
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm.claude_api import _tokens_aprox
    d = _ler()
    pg = E8.conectar(None)
    for it in d["itens"]:
        fatos = _fatos(pg, it["processo"])
        try:
            p = P.preparar(it["processo"], fatos)
        except (P.ErroPermanente, OSError, ValueError, KeyError) as e:   # acervo ausente no nó: declarado
            it["estimativa"] = {"erro": f"{type(e).__name__}: {str(e)[:120]}"}
            continue
        rs = PR.avaliar(fatos, ob_paga=it["ob"], datas_ob=it.get("datas_ob"), cnpj=_cnpj(fatos))
        tri = F.triar(rs, ob_paga=it["ob"], chave=it["processo"])
        e11 = P.estimar([p])["tokens_entrada"]
        fun = 0
        if tri["vai_ao_juizo"] and not p.fora_da_porta:
            fa = F.montar_fatia(p, F.docs_das_bandeiras(p, rs, fatos), fatos)
            fun = int((_tokens_aprox(P.sistema(p.eixos)) + sum(_tokens_aprox(x.texto) for x in fa.documentos)
                       + _tokens_aprox(PR.premissas(rs)) + 400) * 1.0)
        it["estimativa"] = {"e11_tokens_entrada": e11, "e11_fatias": len(p.fatias), "funil_tokens_entrada": fun,
                            "triagem": tri, "bandeiras": [r.regra for r in PR.bandeiras(rs)]}
    _gravar(d)
    ok = [i["estimativa"] for i in d["itens"] if "e11_tokens_entrada" in i.get("estimativa", {})]
    a, b = sum(x["e11_tokens_entrada"] for x in ok), sum(x["funil_tokens_entrada"] for x in ok)
    print(f"{len(ok)} processos estimados: E11 {a:,} tokens de entrada × funil {b:,} "
          f"({(1 - b / a) * 100 if a else 0:.1f}% a menos); vão ao juízo "
          f"{sum(x['triagem']['vai_ao_juizo'] for x in ok)}")
    return 0


def _tokens_desde(pos: int) -> list[dict]:
    from compliance_agent.llm import claude_motor as M
    arq = M._log_arq()
    try:
        with arq.open(encoding="utf-8", errors="replace") as fh:
            fh.seek(pos)
            texto = fh.read()
    except OSError:
        return []
    # 14/12/2026: só as linhas DESTE processo — a produção escreve no mesmo log e inflava o peso do braço
    meu = f" pid={os.getpid()} "                 # com o espaço: depois do pid a linha ganhou o campo `job=`
    return [{"modelo": m[1], "in": int(m[2]), "cw": int(m[3]), "cr": int(m[4]), "out": int(m[5])}
            for lin in texto.splitlines() if meu in lin + ' ' for m in _RX_TOK.finditer(lin)]


def rodar(lote: int) -> int:
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import pericia_funil as F
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_motor as M
    d = _ler()
    pg = E8.conectar(None)
    feitos = 0
    for it in d["itens"]:
        if feitos >= lote:
            break
        if "funil" in it:
            continue
        m = M.motivo_desligado(tarefa=P.TAREFA)
        if m:
            print(f"parado pela trava da assinatura: {m}")
            break
        try:
            pos = M._log_arq().stat().st_size
        except OSError:
            pos = 0
        fatos = _fatos(pg, it["processo"])
        ini = time.monotonic()
        try:
            r = F.periciar_funil(None, it["processo"], F.juiz_modelo(F.MODELO_SONNET), F.juiz_modelo(P.MODELO),
                                 fatos=fatos, ob_paga=it["ob"], datas_ob=it.get("datas_ob"), cnpj=_cnpj(fatos),
                                 gravar=False)
        except P.SemCota as e:
            print(f"sem cota: {e}")
            break
        it["funil"] = {"grau": r["grau_global"], "estado": r["estado_global"], "julgamentos": r["julgamentos"],
                       "triagem": r["funil"]["triagem"], "segundos": round(time.monotonic() - ini, 1),
                       "tokens": _tokens_desde(pos)}
        feitos += 1
        _gravar(d)
        print(f"{it['processo']}: Opus {it['grau_opus']} × funil {r['grau_global']} ({r['estado_global']})")
    return relatorio()


def relatorio() -> int:
    d = _ler()
    feitos = [i for i in d["itens"] if "funil" in i]
    conc = sum(1 for i in feitos if i["funil"]["grau"] == i["grau_opus"])
    perdidos = [i["processo"] for i in feitos if i["grau_opus"] == 2 and i["funil"]["grau"] != 2]
    tok = {k: sum(t[k] for i in feitos for t in i["funil"]["tokens"]) for k in ("in", "cw", "cr", "out")}
    out = {"feitos": len(feitos), "de": len(d["itens"]), "concordancia": round(conc / len(feitos), 3) if feitos else None,
           "grau2_perdidos": perdidos, "tokens": tok,
           "passa": bool(feitos) and len(feitos) == len(d["itens"]) and conc / len(feitos) >= 0.95 and not perdidos}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selecionar")
    s.add_argument("--n", type=int, default=20)
    sub.add_parser("estimar")
    r = sub.add_parser("rodar")
    r.add_argument("--lote", type=int, default=3)
    sub.add_parser("relatorio")
    a = ap.parse_args(argv)
    if a.cmd == "selecionar":
        return selecionar(a.n)
    if a.cmd == "estimar":
        return estimar()
    if a.cmd == "rodar":
        return rodar(a.lote)
    return relatorio()


if __name__ == "__main__":
    raise SystemExit(main())
