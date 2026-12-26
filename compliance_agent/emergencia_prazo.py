# -*- coding: utf-8 -*-
"""Emergência que esperou e emergência que não acabou (26/12/2026). Sem IA, só leitura.

A dispensa por emergência (Lei 14.133/2021, art. 75, VIII; Lei 8.666/93, art. 24, IV) supõe urgência e prazo curto. Três sinais:

  esperou   o contrato emergencial saiu 90 dias ou mais depois do ÚLTIMO dia do ano em que o processo foi aberto. É piso: o dia
            da abertura não está no cadastro. Com `termos`, o mesmo serviço, na mesma unidade, foi pago por Termo de Ajuste de
            Contas durante a espera: a urgência existia, o contrato é que não saiu.
  nao_acabou  depois do fim do contrato emergencial a MESMA empresa seguiu no mesmo serviço e unidade por Termo de Ajuste de
            Contas.
  recontratada  duas dispensas emergenciais, em processos diferentes, para a mesma empresa, serviço e unidade, que somadas passam
            de um ano. STF, ADI 6.890: a vedação alcança a recontratação pela mesma emergência além de um ano. `nivel` é `forte`
            com a unidade de saúde nomeada nos dois contratos; sem unidade nomeada, `a_conferir` (mesmo órgão, objeto parecido).

Cuidados medidos em 26/12/2026:
  · `vig_inicio`/`vig_fim` do SIGA recomeçam a cada aditivo publicado (324/2024 do SAMU: assinado em 16/09/2024 e, no cadastro,
    15/08/2025 a 15/08/2026). Por isso a espera usa a data da contratação e o fim vem de `vigencia.janelas_contratuais`.
  · Processo aberto como LICITAÇÃO e convertido em emergência conta espera que não houve (150001/002990/2025): só os autos dizem.
  · Objeto que lista várias unidades não prova qual é a do lote: fica fora dos termos.

    python -m compliance_agent.emergencia_prazo
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date
from pathlib import Path

from compliance_agent import tac_irregularidades as TI
from compliance_agent import tac_pago as TP
from compliance_agent.fracionamento_emergencia import _RE_ENQ_EMERGENCIA
from compliance_agent.vigencia import janelas_contratuais

DB = Path(os.environ.get("JFN_DB") or Path(__file__).resolve().parents[1] / "data" / "compliance.db")
ESPERA_MIN = 90
INTERVALO_MIN = 120       # contratos quase simultâneos são lotes ou unidades da mesma compra, não recontratação
FORA = ("Cancelado", "Em Aprovação", "Aguard. Liberação", "Rejeitado")


def emergenciais(con: sqlite3.Connection) -> list[dict]:
    """Contratos do SIGA cujo processo foi enquadrado como emergência no TCE-RJ, com a janela que tiveram de fato."""
    enq = {s for s, e in con.execute("SELECT sei_norm, enquadramento_legal FROM compras_diretas_tcerj") if s and _RE_ENQ_EMERGENCIA.search(e or "")}
    out, vistos = [], set()
    for sei, num, uni, forn, cnpj, obj, dia, valor, st in con.execute(
            "SELECT sei_norm, contratacao, unidade, fornecedor, cnpj, objeto, data_contratacao, valor_contrato, status FROM contratos_siga"):
        if sei in enq and st not in FORA and (sei, num) not in vistos and (d := TI._dia(dia)):
            vistos.add((sei, num))
            out.append({"sei_norm": sei, "contratacao": num, "unidade": uni, "empresa": forn, "cnpj": re.sub(r"\D", "", cnpj or ""),
                        "objeto": obj or "", "contratado": d, "valor": float(valor or 0)})
    janelas = janelas_contratuais(con, [c["contratacao"] for c in out]) if out else {}
    for c in out:
        c["fim"] = janelas.get(c["contratacao"], (None, None))[1]
    return out


def _preparar(cs: list[dict], ts: list[dict], nomes: list) -> None:
    """Uma vez por contrato e por termo o que a comparação usa: são dezenas de milhares de pares."""
    for c in cs:
        o = c["maiusculo"] = TP._maiusculas(c["objeto"])
        c["palavras"], c["uma_unidade"] = TI._palavras(o), TI._quantas_unidades(o, nomes) <= 1
        c["unidades"] = {rx.pattern for rx in nomes if rx.search(o)} | ({"SAMU"} if "SAMU" in o else set())
    for t in ts:
        t["rx"], t["samu"] = TI._rx_unidade(TI._lugar(t["objeto"])), "SAMU" in TP._maiusculas(t["objeto"])


def _mesmo_servico(c: dict, t: dict) -> bool:
    """Mesma unidade pelo nome inteiro, contrato de uma unidade só, e duas palavras do serviço em comum."""
    if not (c["uma_unidade"] and t["periodo"] and t["servico"]) or len(t["servico"] & c["palavras"]) < min(2, len(t["servico"])):
        return False
    return bool(t["rx"].search(c["maiusculo"])) if t["rx"] else t["samu"] and "SAMU" in c["unidades"]


def _recontratadas(cs: list[dict], ts: list[dict]) -> list[dict]:
    por: dict[tuple, list[dict]] = {}
    for c in cs:
        if c["cnpj"]:
            por.setdefault((c["cnpj"][:8], c["unidade"]), []).append(c)
    out = []
    for g in por.values():
        g.sort(key=lambda c: c["contratado"])
        for i, a in enumerate(g):
            for b in g[i + 1:]:
                if a["sei_norm"] == b["sei_norm"] or (b["contratado"] - a["contratado"]).days < INTERVALO_MIN:
                    continue
                if ((b["fim"] or b["contratado"]) - a["contratado"]).days <= 365:
                    continue
                ua, ub, pa, pb = a["unidades"], b["unidades"], a["palavras"], b["palavras"]
                if ua and ub:
                    if ua != ub or len(pa & pb) < 2:
                        continue
                elif ua or ub or len(pa & pb) < 3 or len(pa & pb) < 0.6 * min(len(pa), len(pb)):
                    continue
                meio = [t for t in ts if t["cnpj"] and t["cnpj"][:8] == b["cnpj"][:8] and _mesmo_servico(b, t)
                        and a["contratado"] <= TI._janela(t)[0] and TI._janela(t)[1] <= b["contratado"]]
                out.append(_resumo(b, meio, nivel="forte" if ua else "a_conferir", anterior=a["sei_norm"],
                                   anterior_contratado=str(a["contratado"]), anterior_valor=a["valor"], anterior_objeto=a["objeto"][:200]))
                break                       # o par seguinte de `a` é o mesmo encadeamento, contado a partir de `b`
    # um registro por contrato novo, com o anterior mais recente: somar pares repetia o mesmo valor
    unico: dict[tuple, dict] = {}
    for x in sorted(out, key=lambda x: (x["nivel"] == "forte", x["anterior_contratado"])):
        unico[(x["sei_norm"], x["contratacao"])] = x
    return sorted(unico.values(), key=lambda x: (x["nivel"] != "forte", -x["valor"]))


def _resumo(c: dict, ts: list[dict], **extra) -> dict:
    return {**{k: c[k] for k in ("sei_norm", "contratacao", "unidade", "empresa", "cnpj", "valor")}, "objeto": c["objeto"][:200],
            "contratado": str(c["contratado"]), **extra, "valor_termos": round(sum(t["valor"] for t in ts), 2),
            "termos": [{"numero": t["numero"], "processo": t["processo"], "empresa": t["empresa"], "valor": t["valor"],
                        "de": str(TI._janela(t)[0]), "ate": str(TI._janela(t)[1])} for t in ts]}


def apurar(con: sqlite3.Connection) -> dict:
    cs = emergenciais(con)
    ts = TI.termos(con) if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'doerj_tac'").fetchone() else []
    _preparar(cs, ts, TI._nomes(ts))
    esperou, nao_acabou = [], []
    for c in cs:
        ano = int(c["sei_norm"][-4:]) if c["sei_norm"][-4:].isdigit() else 0
        espera = (c["contratado"] - date(ano, 12, 31)).days if 2015 <= ano <= c["contratado"].year else -1
        meus = [t for t in ts if (espera >= ESPERA_MIN or t["cnpj"] and t["cnpj"][:8] == c["cnpj"][:8]) and _mesmo_servico(c, t)]
        if espera >= ESPERA_MIN:
            antes = [t for t in meus if TI._janela(t)[0] >= date(ano, 1, 1) and TI._janela(t)[1] <= c["contratado"]]
            esperou.append(_resumo(c, antes, espera_minima_dias=espera))
        # comparar pelo dia do fim: o termo começa depois dele
        depois = [t for t in meus if c["fim"] and t["cnpj"] and t["cnpj"][:8] == c["cnpj"][:8] and TI._janela(t)[0] >= c["fim"]]
        if depois:
            nao_acabou.append(_resumo(c, depois, fim=str(c["fim"])))
    esperou.sort(key=lambda x: (-bool(x["termos"]), -x["espera_minima_dias"]))
    nao_acabou.sort(key=lambda x: -x["valor_termos"])
    return {"emergenciais": len(cs), "esperou": esperou, "nao_acabou": nao_acabou,
            "recontratada": _recontratadas(cs, ts)}


if __name__ == "__main__":
    print(json.dumps(apurar(sqlite3.connect(f"file:{DB}?mode=ro", uri=True)), ensure_ascii=False, indent=1))
