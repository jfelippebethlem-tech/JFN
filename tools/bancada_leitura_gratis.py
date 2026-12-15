"""Bancada da leitura integral (E8) com IA grátis contra o gabarito do motor atual (Haiku, já gravado).

Dono 20–21/11 e 28/11: grátis só entra numa tarefa de coleta se não piorar nada e der zero erro grave.
Mede, por modelo, nos MESMOS processos já lidos pelo Haiku (li-2), com a MESMA régua do E8 (`interpretar` +
`verificar`: citação literal no documento e valor dentro da citação):
  · recall  = fatos VERIFICADOS do Haiku que o modelo também trouxe (doc_id, tipo, valor normalizado)
  · extra   = VERIFICADOS do modelo que o Haiku não trouxe (não é erro: a citação existe no documento)
  · conflito (GRAVE) = mesma citação do Haiku com valor diferente
  · inválida = resposta sem JSON utilizável
Não grava em `fatos`; saída em data/bancada_leitura_gratis/<modelo>.json. Gemini só dos projetos SEM faturamento;
29/11/2026: também provedores grátis do pool por `extra:<provedor>:<modelo>` (Runcrate, AxForge, Gonka — com a guarda
anti-cobrança e o cap mensal de `free_llm`).

Uso: python -m tools.bancada_leitura_gratis --modelo gemini-4-hydrogen --processos 20
     python -m tools.bancada_leitura_gratis --modelo openrouter:z-ai/glm-5.3:free --processos 2   (50 req/dia/conta)
     python -m tools.bancada_leitura_gratis --modelo extra:runcrate:deepseek-ai/DeepSeek-V4.1-Flash --processos 10
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from compliance_agent import leitura_integral as L  # noqa: E402


def _chave(f: dict) -> tuple:
    v = str(f.get("valor") or "")
    d = re.sub(r"\D", "", v)
    return (str(f.get("doc_id") or ""), str(f.get("tipo") or ""), d.lstrip("0") if len(d) >= 3 else L._norm(v).lower())


def _gabarito(con, proc: str) -> list[dict]:
    rows = con.execute("SELECT doc_id, tipo, valor, citacao FROM fatos WHERE processo=? AND versao=? "
                       "AND estado='VERIFICADO'", (proc, L.VERSAO_PROMPT)).fetchall()
    return [{"doc_id": r[0], "tipo": r[1], "valor": r[2], "citacao": r[3]} for r in rows]


def _extra(modelo: str, sistema: str, texto: str) -> str:
    """`extra:<provedor>:<modelo>` pela porta comum do pool (guarda anti-cobrança + cap mensal de free_llm)."""
    import os
    from compliance_agent.llm import free_llm as F
    _, prov, mod = modelo.split(":", 2)
    if prov not in F._EXTRA:
        raise ValueError(f"provedor desconhecido no pool: {prov}")
    if not F.extra_available(prov):
        raise RuntimeError(f"{prov}: sem chave, desligado ou cap mensal atingido")
    os.environ[F._EXTRA[prov][3]] = mod                     # o modelo escolhido passa pela guarda de _extra_cfg
    return F.extra_chat(prov, texto, system=sistema, max_tokens=8000)


def _openrouter(modelo: str, sistema: str, texto: str) -> str:
    """`openrouter:<id>` — só `:free` (a guarda de free_llm recusa outro id antes de chamar)."""
    from compliance_agent.llm import free_llm as F
    chave = F._openrouter_key()
    if not chave:
        raise RuntimeError("sem chave do OpenRouter")
    msgs = [{"role": "system", "content": sistema}, {"role": "user", "content": texto}]
    return F._openai_compat_chat_sync_retry(F.OPENROUTER_BASE, chave, F._forcar_free(modelo.split(":", 1)[1]), msgs,
                                           max_tokens=8000, extra_headers=F.OPENROUTER_HEADERS)


def _ler(proc: str, modelo: str) -> tuple[list[dict], int, int]:
    from compliance_agent import direcionamento_cerebro as dc
    fatias, _ = L.fatiar(L._pasta_do(proc))
    docs = {d["doc_id"]: d["mascarado"] for d in L._docs_mascarados(proc)}
    fatos, invalidas = [], 0
    for f in fatias:
        texto, mapa = L.mascarar(f["texto"])
        msgs = [{"role": "system", "content": L.SISTEMA}, {"role": "user", "content": texto}]
        try:
            if modelo.startswith("extra:"):
                resp = _extra(modelo, L.SISTEMA, texto)
            elif modelo.startswith("openrouter:"):
                resp = _openrouter(modelo, L.SISTEMA, texto)
            else:
                resp = asyncio.run(dc.gerar_gemini(msgs, model=modelo, max_tokens=8000, json_saida=True,
                                                   tarefa="bancada_leitura_gratis"))
        except (RuntimeError, OSError, ValueError) as e:   # falha do provedor (TimeoutError é OSError) = inválida
            print(f"  ! {proc}: {str(e)[:120]}", flush=True)
            resp = None
        ids = {d["doc_id"] for d in f["docs"]}
        out = L.interpretar(resp, {k: v for k, v in docs.items() if k in ids}) if resp else None
        if out is None:
            invalidas += 1
            continue
        for x in out:
            if x["estado"] == "VERIFICADO":
                x["valor"] = L.desmascarar(str(x.get("valor") or ""), mapa)
                x["citacao"] = L.desmascarar(str(x.get("citacao") or ""), mapa)
                fatos.append(x)
    return fatos, invalidas, len(fatias)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--processos", type=int, default=20)
    a = ap.parse_args()
    if not a.modelo.startswith(("gemini", "extra:", "openrouter:")):
        sys.exit("só Gemini dos projetos sem faturamento, extra:<provedor>:<modelo> do pool grátis ou "
                 "openrouter:<id>:free")
    if a.modelo.startswith("openrouter:") and not a.modelo.endswith(":free"):
        sys.exit("OpenRouter só :free (regra do dono)")
    con = L._con()
    procs = [r[0] for r in con.execute(
        "SELECT processo FROM leituras WHERE versao=? AND estagio=? AND fatias BETWEEN 1 AND 4 ORDER BY processo",
        (L.VERSAO_PROMPT, L.TAREFA)) if L._pasta_do(r[0]).exists()][: a.processos]
    tot = {"gabarito": 0, "acertos": 0, "extra": 0, "conflito": 0, "invalidas": 0, "fatias": 0}
    det = []
    for p in procs:
        t0 = time.time()
        gab = _gabarito(con, p)
        fatos, inv, nf = _ler(p, a.modelo)
        g = {_chave(x) for x in gab}
        m = {_chave(x) for x in fatos}
        cit_g = {(x["doc_id"], L._norm(x["citacao"]).lower()): _chave(x) for x in gab}
        conflitos = [x for x in fatos if (k := (x.get("doc_id"), L._norm(x.get("citacao")).lower())) in cit_g
                     and cit_g[k][1] == x.get("tipo") and cit_g[k] != _chave(x)]
        linha = {"processo": p, "gabarito": len(g), "acertos": len(g & m), "extra": len(m - g),
                 "conflito": len(conflitos), "invalidas": inv, "fatias": nf, "seg": round(time.time() - t0),
                 "exemplos_conflito": [{k: x.get(k) for k in ("doc_id", "tipo", "valor", "citacao")}
                                       for x in conflitos[:3]]}
        det.append(linha)
        for k in tot:
            tot[k] += linha[k]
        print(json.dumps({k: v for k, v in linha.items() if k != "exemplos_conflito"}), flush=True)
    # 15/12/2026: GLM-5.3 deu 429 em TODAS as fatias e saía «recall 0.0» — INDISPONÍVEL ≠ 0: sem fatia válida não há medida.
    validas = tot["fatias"] - tot["invalidas"]
    tot["recall"] = round(tot["acertos"] / tot["gabarito"], 3) if tot["gabarito"] and validas > 0 else None
    saida = RAIZ / "data" / "bancada_leitura_gratis"
    saida.mkdir(exist_ok=True)
    (saida / f"{a.modelo.replace('/', '_').replace(':', '_')}.json").write_text(json.dumps({"modelo": a.modelo, "total": tot, "processos": det},
                                                       ensure_ascii=False, indent=1))
    print("TOTAL", json.dumps(tot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
