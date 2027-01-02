# -*- coding: utf-8 -*-
"""Glosa ou desconto escrito nos autos, e a Nota de Liquidação da mesma nota fiscal saiu pelo valor cheio.

ORIGEM: SEI-030002/012642/2025 (DEGASE × Le Card): a nota fiscal 67366, doc 7 (120461987), traz R$ 1.240.850,00, desconto de 3% (R$ 37.225,50) e líquido de R$ 1.203.624,50; a Nota de Liquidação
2025NL02117, doc 10 (120586917), saiu por R$ 1.240.850,00 brutos. Pago por OB: R$ 1.225.959,80.

SINAL: o mesmo papel traz valor cheio, abatimento e valor devido, e cheio − abatido = devido ao centavo; a NL que liquida a nota citada no papel tem «Valor Bruto» igual ao cheio; e nenhuma NL do processo
traz o abatimento nem o devido, sozinho ou repartido em duas notas de liquidação. Todo achado é forte.
FORA (por código): glosa «N/A»; «abatimento» maior que metade da nota (é a soma de dois serviços); dedução de material da base do ISS; glosa de outro mês com o mesmo valor mensal (o número da nota não bate).
MEDIÇÃO (02/01/2027): antes, 0. Nas 1.014 pastas da VM-1 com glosa em reais ou desconto na nota, 949 têm NL, 231 têm abatimento escrito (499 no total). A primeira versão acendia 5 e, abertos os 5, 4 eram
falsos: duas somas de dois serviços, uma glosa de outro mês (SEI-270006/000003/2022) e uma repartida em duas NLs (SEI-030001/002593/2025). Calibrada, acende 1: o caso de origem. Não achou caso novo, e a taxa de
acerto não se mede com um só. Nos demais processos com abatimento escrito a regra não prova falta.
LIMITES: só processo com NL legível e número da nota nos dois papéis; multa por desempenho suspensa sem aditivo e multa simbólica não entram.
INOCENTES NÃO EXCLUÍDAS: acerto em processo ou mês seguinte; nota fiscal substituída.
Norma: Lei 4.320/1964 art. 63, §1º, II (apurar a importância exata a pagar); Lei 14.133/2021 arts. 92, VI, e 143.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "abatimento_fora_da_liquidacao"
MIN_RS, METADE = 100.0, 0.5
_TIT_NL = re.compile(r"nota de liquida|\bNL\b|\d{4}NL\d+", re.I)
_TIT_FORA = re.compile(r"edital|contrato|minuta|termo de refer|conv[eê]n[cç]|conven[çc]|estudo t[eé]c|proposta|folha de pag|parecer|presta[çc][ãa]o de contas|f[íi]sico.financeiro", re.I)
_V = rf"(?<![\d.,])({C.MOEDA})(?!\d|,\d)"
_MOEDA = re.compile(_V)
_GLOSA = re.compile(rf"\bglosa\w*\b[^\n]{{0,120}}?\n?[^\n]{{0,60}}?{_V}", re.I)
_DESCONTO = re.compile(rf"\bdesconto\w*\s+(?:incondicion\w+\s+)?(?:concedido\s+)?(?:no\s+valor\s+)?(?:de\s+)?R\$\s*{_V}", re.I)
_PCT = re.compile(r"taxa\s+de\s+(?:desconto|administra[çc][ãa]o)[^\n%]{0,80}?-\s*(\d{1,2}(?:,\d{1,4})?)\s*%", re.I)
_NOTA_NL = re.compile(r"(?:\bDOCUMENTOS?\s*(?:\(\s*S\s*\))?|\bNota\s+Fiscal|\bNF(?:S?-?e)?)\s*(?:n[º°o.]*\s*)?:?\s*((?:\d{2,9}(?![\d.,/A-Za-z])[\s,;e]*)+)", re.I)
_BRUTO = re.compile(rf"valor\s+bruto\s+valor\s+l[íi]quido\s+({C.MOEDA})", re.I)


def abatimentos(texto: str) -> list[dict]:
    """[{tipo, cheio, abatido, devido, pos}] em que o próprio papel traz os três números e cheio − abatido = devido, ao centavo. Função pura."""
    texto = texto or ""
    todos = {C.num(v) for v in _MOEDA.findall(texto)}
    cands = [("glosa", C.num(m[1]), None, m.start()) for m in _GLOSA.finditer(texto)]
    cands += [("desconto", C.num(m[1]), None, m.start()) for m in _DESCONTO.finditer(texto)]
    cands += [("desconto", None, C.num(m[1]), m.start()) for m in _PCT.finditer(texto)]
    out, vistos = [], set()
    for tipo, v, pct, pos in cands:
        for cheio in sorted(todos, reverse=True):
            ab = v if v is not None else round(cheio * pct / 100, 2)
            devido = round(cheio - ab, 2)
            if ab >= MIN_RS and ab <= METADE * cheio and devido in todos and (cheio, ab) not in vistos and (tipo == "glosa" or _liquido(texto, devido)):
                vistos.add((cheio, ab))
                out.append({"tipo": tipo, "cheio": cheio, "abatido": ab, "devido": devido, "pos": pos})
    return out


def _liquido(texto: str, v: float) -> bool:
    """A nota chama o número de valor líquido: a dedução de material da base do ISS não é desconto no preço."""
    return bool(re.search(rf"l[íi]quid\w*[^\d]{{0,80}}{re.escape(C.fmt(v))}(?!\d)", texto, re.I))


def bruto_da_nl(texto: str) -> float | None:
    """O «Valor Bruto» do cabeçalho da Nota de Liquidação do SIAFE."""
    m = _BRUTO.search(texto or "")
    return C.num(m[1]) if m else None


def notas_da_nl(texto: str) -> set[str]:
    """Os números das notas fiscais que a NL liquida."""
    return {n.lstrip("0") for m in _NOTA_NL.finditer(texto or "") for n in re.findall(r"\d{2,9}", m[1])}


def julgar(abats: list[dict], nls: list[tuple[str, str]]) -> list[dict]:
    """Os abatimentos que nenhuma NL do processo registra, havendo NL pelo valor cheio. Função pura."""
    notas = {doc: notas_da_nl(t) for doc, t in nls}
    brutos = {doc: b for doc, t in nls if (b := bruto_da_nl(t)) is not None}
    por_nota: dict[frozenset, float] = {}
    for doc, b in brutos.items():
        por_nota[frozenset(notas[doc])] = por_nota.get(frozenset(notas[doc]), 0) + b
    somas = {round(v, 2) for v in por_nota.values()}                   # a mesma nota repartida em duas NLs
    numeros = somas | {C.num(v) for _, t in nls for v in _MOEDA.findall(t)}
    out = []
    for a in abats:
        doc = next((d for d, b in brutos.items() if b == a["cheio"] and notas[d] & a["numeros"]), None)
        if doc and a["devido"] not in numeros and a["abatido"] not in numeros:
            out.append({**a, "nl": doc})
    return out


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    cob = {"processos_com_nl": 1}
    nls = [(C.numero_doc(d), C.ler(pasta, man, d, 20_000) or "") for d in sel]
    abats, vistos = [], set()
    for d in C.docs(man):
        tit = str(d.get("titulo") or "")
        if _TIT_NL.search(tit) or _TIT_FORA.search(tit):
            continue
        t = C.ler(pasta, man, d) or ""
        if len(t) > 200_000 or not re.search(r"glosa|desconto", t, re.I):
            continue
        for a in abatimentos(t):
            if (a["cheio"], a["abatido"]) not in vistos:
                vistos.add((a["cheio"], a["abatido"]))
                abats.append({**a, "numeros": {n.lstrip("0") for n in re.findall(r"(?<![\d.,/-])\d{2,9}(?![\d.,/-]\d)", t)}, "doc": C.numero_doc(d), "titulo": tit[:80], "trecho": C.trecho(t, a["pos"], a["pos"] + 120, 100)})
    if not abats:
        return [], cob
    cob["processos_com_abatimento_escrito"] = 1
    cob["abatimentos_escritos"] = len(abats)
    js = julgar(abats, nls)
    return ([{"processo": C.processo(pasta.name), "js": js}] if js else []), cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT_NL, _do_processo, so, limite)
    achados = []
    for b in brutos:
        j = max(b["js"], key=lambda x: x["abatido"])
        achados.append({"processo": b["processo"], "grau": "forte", "valor_nao_abatido": round(sum(x["abatido"] for x in b["js"]), 2),
                        "prova": (f"{j['titulo']}, {j['doc']}: valor cheio R$ {C.fmt(j['cheio'])}, {j['tipo']} R$ {C.fmt(j['abatido'])}, devido R$ {C.fmt(j['devido'])} («{j['trecho'][:240]}»); "
                                  f"a Nota de Liquidação, {j['nl']}, da mesma nota fiscal, saiu pelo valor bruto de R$ {C.fmt(j['cheio'])}" + (f"; há mais {len(b['js']) - 1} no processo" if len(b["js"]) > 1 else "")),
                        "porque": ("o abatimento está escrito nos autos e não chegou à liquidação: nenhuma Nota de Liquidação do processo traz o valor devido nem o abatimento. "
                                   "Inocentes não excluídas: acerto em processo ou mês seguinte; nota fiscal substituída. "
                                   "Norma: Lei 4.320/1964 art. 63, §1º, II; Lei 14.133/2021 arts. 92, VI, e 143."),
                        "fonte": "nota fiscal ou relatório de fiscalização × Nota de Liquidação nos autos (SEI)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_nl", 0), cob, achados, "data/sei_arquivo × SIAFE")
