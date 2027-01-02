# -*- coding: utf-8 -*-
"""Cotação do cargo de responsável técnico, mais caro, usada como preço de referência do cargo comum.

ORIGEM: SEI-080002/024038/2026 (Fundação Saúde, Hemorio, pagamento sem contrato): o despacho 144558994 manda usar, «como pesquisa por similaridade», "BIOLOGO DIARISTA RT" como "BIOLOGO/
FARMACEUTICO/BIOMÉDICO DIARISTA 40H". O responsável técnico ganha mais, e a estimativa contra a qual o cobrado é comparado sobe (R$ 554.082,21 naquele mês, caso hemorio-conserv no vault).

SINAL: despacho do processo PAGO com a lista «"X" como "Y"» (pesquisa por similaridade) em que X é responsável técnico (RT), coordenador, chefe ou supervisor e Y não é. medio, sempre.
FORA (por código): chefia dos dois lados (supervisor como vigilante líder, 080002/014259/2026); RT só no cargo pago (aí a referência é mais barata); pago abaixo de R$ 50 mil.
INOCENTES NÃO EXCLUÍDAS: a planilha final não usou o par; o preço cotado do RT é igual ao do comum; o cobrado segue abaixo da estimativa refeita (foi assim na origem).
Norma: Lei 14.133/2021 art. 23; Decreto estadual 48.816/2023.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "cotacao_de_responsavel_tecnico_para_cargo_comum"
PISO = 50_000.0
_TIT = re.compile(r"despacho|pesquisa de pre|an[áa]lise t[ée]cnica", re.I)
_PAR = re.compile(r"[\"“”]([^\"“”]{3,90})[\"“”]\s+como\s+[\"“”]([^\"“”]{3,90})[\"“”]", re.I)
_SIMILAR = re.compile(r"similaridade|pesquisa de pre[çc]o|cargos? como", re.I)
_CHEFIA = re.compile(r"\bR\.?T\b|respons[áa]vel t[ée]cnic|coordenador|\bchef[ei]|supervisor|l[íi]der|encarregad", re.I)


def trocas(texto: str) -> list[tuple[str, str]]:
    """Pares (cargo cotado, cargo pago) em que só o cotado é de chefia ou responsável técnico. Função pura."""
    t = re.sub(r"(?:\\n|\s)+", " ", (texto or "").replace('\\"', '"'))
    if not _SIMILAR.search(t):
        return []
    return sorted({(x.strip(), y.strip()) for x, y in _PAR.findall(t) if _CHEFIA.search(x) and not _CHEFIA.search(y)})


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    out = [{"processo": C.processo(pasta.name), "doc": C.numero_doc(d), "titulo": str(d.get("titulo") or "")[:80], "trocas": ts}
           for d in sel if (ts := trocas(C.ler(pasta, man, d, 80_000) or ""))]
    return out, {"processos_lidos": 1, "com_troca": int(bool(out))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, sorted({b["processo"] for b in brutos})) if brutos else {}
    finally:
        con.close()
    achados, vistos, cob["sem_ob_paga"] = [], set(), 0
    for b in sorted(brutos, key=lambda b: -len(b["trocas"])):   # fica o despacho com mais trocas
        if b["processo"] in vistos:
            continue
        vistos.add(b["processo"])
        o = obs.get(b["processo"], [])
        cob["sem_ob_paga"] += not o
        pago = C.pago(o)
        if pago is None or pago < PISO:
            continue
        ex = "; ".join(f"«{x}» como «{y}»" for x, y in b["trocas"][:3])
        achados.append({"processo": b["processo"], "grau": "medio", "fato": f"{b['processo']}|{b['doc']}", "trocas": len(b["trocas"]),
                        "prova": f"{b['titulo']}, {b['doc']}: {len(b['trocas'])} cargo(s) comum(ns) com preço de referência de responsável técnico ou chefia: {ex}",
                        "porque": ("o cargo de responsável técnico custa mais que o comum, e a estimativa que aprova o preço fica inflada. Abrir a planilha, trocar pela cotação do cargo comum e refazer a comparação. "
                                   "Inocentes não excluídas: a planilha final não usou o par; os dois cargos foram cotados pelo mesmo preço; o cobrado segue abaixo da estimativa refeita. Norma: Lei 14.133/2021 art. 23; "
                                   "Decreto estadual 48.816/2023"),
                        "fonte": "despacho nos autos (SEI) × SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_lidos", 0), cob, achados, "data/sei_arquivo × SIAFE")
