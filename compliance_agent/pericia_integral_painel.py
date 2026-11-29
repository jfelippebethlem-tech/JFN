"""Leitura das PERÍCIAS INTEGRAIS para o painel (PLANO-MESTRE-20261129 §1.9 item 6) — só leitura, sem LLM.

O painel antigo não mostrava as perícias integrais por processo (só as 60 por fornecedor de `/api/pericias`). Aqui:
  • `listar()` — uma linha por processo, na rodada VIGENTE (`pericia_integral.SQL_RODADA_VIGENTE`, a mesma régua do
    `status()`): grau global, maior grau por eixo, eixos em 🔴 (grau 2+), estado (VERIFICADO = rodada do Opus;
    NÃO JULGADO = proposta da cascata ainda na fila do Opus — nunca vale como verificado), modelo, versão do prompt,
    leitura (integral/parcial e fração lida), OB do processo como gravada (None = INDISPONÍVEL, não R$ 0,00).
  • `detalhe(processo)` — a rodada vigente com os 10 eixos (achados com citação literal, pontos, fundamento, lacunas,
    diligências, hipótese inocente) + o histórico de rodadas (quem julgou, quando, se foi substituída pelo Opus).
Tudo passa por `cpf_cnpj.mascarar_payload` (CPF nunca sai cru). Indício ≠ acusação; grau é indício interno.
"""
from __future__ import annotations

import json
import sqlite3

from compliance_agent import pericia_integral as PI
from compliance_agent.cpf_cnpj import mascarar_payload

ESTADO = {1: "VERIFICADO", 0: "NÃO JULGADO"}       # 0 = proposta da cascata na fila do Opus (decisão D3, 28/11)


def _json(x) -> dict:
    try:
        v = json.loads(x or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def listar(limite: int = 5000) -> dict:
    try:
        con = PI._ro()
    except sqlite3.Error as e:
        return {"ok": False, "erro": f"perícias integrais INDISPONÍVEIS: {type(e).__name__}"}
    try:
        linhas = con.execute(f"SELECT processo, rodada, eixo, grau, achados, modelo, versao_prompt, conferido_opus, "
                             f"valor_pago, criado_em FROM ({PI.SQL_RODADA_VIGENTE})").fetchall()
    except sqlite3.OperationalError:
        return {"ok": True, "total": 0, "itens": [], "motivo": "nenhuma perícia integral ainda"}
    finally:
        con.close()
    por: dict[str, dict] = {}
    for proc, rodada, eixo, grau, achados, modelo, versao, conf, valor, em in linhas:
        it = por.setdefault(proc, {"processo": proc, "rodada": rodada, "grau_global": None, "grau_max": None,
                                   "eixos_graves": [], "n_achados": 0, "estado": ESTADO.get(conf, "SUBSTITUÍDA"),
                                   "modelo": modelo, "versao_prompt": versao, "valor_pago": valor, "criado_em": em,
                                   "leitura": None, "fracao_lida": None, "regime": None})
        a = _json(achados)
        if eixo == "_global":
            it["grau_global"] = grau
            cob = a.get("cobertura") or {}
            it["leitura"], it["fracao_lida"], it["regime"] = cob.get("leitura"), cob.get("fracao_lida"), a.get("regime")
            continue
        if grau is not None:
            it["grau_max"] = grau if it["grau_max"] is None else max(it["grau_max"], grau)
            if grau >= 2:
                it["eixos_graves"].append(eixo)
        it["n_achados"] += len(a.get("achados") or [])
    itens = sorted(por.values(), key=lambda x: (-(x["grau_max"] if x["grau_max"] is not None else -1),
                                                -(x["valor_pago"] or 0)))[:max(1, limite)]
    for x in itens:
        x["eixos_graves"] = ", ".join(sorted(x["eixos_graves"]))
    return mascarar_payload({"ok": True, "total": len(por), "verificados": sum(1 for x in por.values() if x["estado"] == "VERIFICADO"),
                             "eixos": list(PI.NOMES_EIXOS), "itens": itens,
                             "fonte": "compliance.db › pericia_integral (rodada vigente: SQL_RODADA_VIGENTE)"})


def detalhe(processo: str) -> dict:
    processo = (processo or "").strip()
    if not processo:
        return {"ok": False, "erro": "informe ?processo="}
    try:
        con = PI._ro()
    except sqlite3.Error as e:
        return {"ok": False, "erro": f"perícias integrais INDISPONÍVEIS: {type(e).__name__}"}
    try:
        vig = con.execute(f"SELECT rodada, eixo, grau, achados, modelo, versao_prompt, conferido_opus, valor_pago, "
                          f"criado_em FROM ({PI.SQL_RODADA_VIGENTE}) WHERE processo=?", (processo,)).fetchall()
        hist = con.execute("SELECT rodada, grau, modelo, conferido_opus, versao_prompt, criado_em FROM pericia_integral "
                           "WHERE processo=? AND eixo='_global' ORDER BY id DESC LIMIT 50", (processo,)).fetchall()
    finally:
        con.close()
    if not vig:
        return {"ok": False, "erro": f"sem perícia integral para {processo}"}
    eixos, glob = {}, {}
    perguntas = {e["nome"]: e["pergunta"] for e in PI.EIXOS}
    for rodada, eixo, grau, achados, modelo, versao, conf, valor, em in vig:
        a = _json(achados)
        if eixo == "_global":
            glob = {"rodada": rodada, "grau": grau, "modelo": modelo, "versao_prompt": versao,
                    "estado": ESTADO.get(conf, "SUBSTITUÍDA"), "valor_pago": valor, "criado_em": em, **a}
        else:
            eixos[eixo] = {"grau": grau, "pergunta": perguntas.get(eixo), **a}
    ordem = [n for n in PI.NOMES_EIXOS if n in eixos]
    return mascarar_payload({"ok": True, "processo": processo, "global": glob,
                             "eixos": [{"eixo": n, **eixos[n]} for n in ordem],
                             "historico": [{"rodada": r, "grau": g, "modelo": m,
                                            "situacao": {1: "vigente/Opus", 0: "proposta (fila do Opus)",
                                                         2: "substituída pelo Opus"}.get(c, str(c)),
                                            "versao_prompt": v, "criado_em": e} for r, g, m, c, v, e in hist]})
