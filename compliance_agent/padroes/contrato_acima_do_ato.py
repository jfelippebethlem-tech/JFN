# -*- coding: utf-8 -*-
"""Contrato assinado por valor maior que o do ato que o autorizou (inexigibilidade, dispensa ou homologação).

ORIGEM (caso do vault): Casa Civil × Imprensa Oficial, SEI-150001/004965/2025: o ato de inexigibilidade diz «VALOR TOTAL: R$ 24.793.610,70»
(99135853) e o Contrato 009/2025, da mesma contratação, sai por R$ 86.777.637,41 (99135855), 3,5 vezes.

SINAL: os dois documentos estão no mesmo processo SEI, trazem o mesmo CNPJ e citam o mesmo número de processo de contratação, e o preço do
contrato passa da SOMA dos valores que o ato dá àquele CNPJ (somar favorece a empresa: cobre lotes e a repetição mensal/anual/total).
  · forte = 10% e R$ 100 mil acima ou mais;   · medio = 5% e R$ 10 mil acima ou mais, ou o contrato imprime também o valor do ato: DEGASE × V&D,
    SEI-030002/004446/2024: R$ 691.000,00 homologados e contrato de R$ 1.051.000,00 (122814303), com até R$ 360 mil de peças que não foram disputados.
Múltiplo inteiro (12 vezes, 30 vezes) não conta: é o valor mensal ou anual do ato contra o total do contrato. Termo aditivo não é o contrato.
INOCENTES NÃO EXCLUÍDAS: segundo ato (rerratificação, nova homologação) fora dos autos lidos; contrato com prazo maior que o do ato; erro de digitação num
dos dois; lote do mesmo fornecedor homologado em outro ato. Pedir o ato que cobre a diferença e a proposta. Indício, não acusação.
Norma: Lei 14.133/2021 arts. 71, IV, 72, V a VIII, 89, §1º, e 92, II e V; Lei 8.666/1993 arts. 26, 43, VI, e 54, §§1º e 2º.
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.dominio.processo_id import analisar
from compliance_agent.padroes import _pagamento_comum as C

ID = "contrato_acima_do_ato"
MIN_MEDIO, MIN_FORTE = (1.05, 10_000.0), (1.10, 100_000.0)
JANELA = 3000                  # do CNPJ no ato até o fim dos valores dele
_TIT_ATO = re.compile(r"ato de (?:inexig|dispensa|homolog)|ratific|homolog", re.I)
_TIT_CONTRATO = re.compile(r"^(?:anexo |documento )?(?:do )?contrato\b", re.I)
_TIT = re.compile(_TIT_ATO.pattern + "|" + _TIT_CONTRATO.pattern, re.I)
_FORA_ATO = re.compile(r"parecer|despacho|minuta|solicit|pesquisa|\bata\b|atas\b|sigfis|re-?r?ratifica[cç]", re.I)
_FORA_CONTRATO = re.compile(r"soci|aditiv|apostil|minuta|siafe|siga|saldo|trabalho|publica|extrato|consulta|credenc", re.I)
_CNPJ = re.compile(r"\d{2}\s?\.\s?\d{3}\s?\.\s?\d{3}\s?/\s?\d{4}\s?-\s?\d{2}")
_CONTRATANTE = re.compile(r"contratante\s*:[^:]{0,300}?cnpj[^\d]{0,12}(" + _CNPJ.pattern + ")")
_MIL = r"((?:\d{1,3}\.)+\d{3},\d{2})"
_VALOR = re.compile(r"r\$\s*" + _MIL)
_PRECO = re.compile(r"(?:preco|valor)\s+(?:total|global|estimado|anual)(?:\s+(?:total|global|estimado|anual|maximo|do|deste|presente|contrato|e|de|em|o|a))*\s*:?\s*r\$\s*"
                    + _MIL + r"|da-se\s+(?:a|ao)\s*(?:este|presente)\s+contrato\s+o\s+valor\s+(?:\w+\s+){0,4}de\s+r\$\s*" + _MIL)
_SEI = re.compile(r"(?:sei\s*[-–]?\s*)?\d{6}\s?/\s?\d{6}\s?/\s?20\d{2}")


def _digitos(s: str) -> str:
    return re.sub(r"\D", "", s)


def _processos(t: str) -> set[str]:
    return {p.canonica for x in _SEI.findall(t) if (p := analisar(re.sub(r"\s", "", x)))}


def ler_ato(texto: str) -> dict[str, dict]:
    """{CNPJ: {valores, processos, todos}}: valores entre o CNPJ e o CNPJ seguinte; processos citados até 2.500 caracteres antes; `todos` = valores do ato inteiro;
    `contratante` = CNPJ do órgão, quando o ato o rotula."""
    t = C.norm(texto)
    ms = list(_CNPJ.finditer(t))
    todos = {C.num(v) for v in _VALOR.findall(t)}
    contratante = {_digitos(x) for x in _CONTRATANTE.findall(t)}
    out: dict[str, dict] = {}
    for k, m in enumerate(ms):
        fim = min(ms[k + 1].start() if k + 1 < len(ms) else len(t), m.end() + JANELA)
        vs = {C.num(v) for v in _VALOR.findall(t[m.end():fim])}
        if vs:
            a = out.setdefault(_digitos(m[0]), {"valores": set(), "processos": set(), "todos": todos, "contratante": contratante})
            a["valores"] |= vs
            a["processos"] |= _processos(t[max(0, m.start() - 2500):fim])
    return out


def ler_contrato(texto: str) -> dict | None:
    """{preco, cnpjs, processos} do instrumento; None se não é um contrato com cláusulas e preço."""
    t = C.norm(texto)
    if "clausula" not in t or "termo aditivo" in t[:600]:
        return None
    ps = [C.num(a or b) for a, b in _PRECO.findall(t)]
    if not ps:
        return None
    return {"preco": Counter(ps).most_common(1)[0][0], "cnpjs": {_digitos(x) for x in _CNPJ.findall(t[:9000])}, "processos": _processos(t), "todos": {C.num(v) for v in _VALOR.findall(t)}}


def julgar(preco: float, valores: set[float], no_contrato: set[float] = frozenset()) -> str | None:
    """`no_contrato` = valores impressos no contrato: se o do ato está entre eles, o próprio contrato explica a diferença (parcela à parte) e para em medio."""
    soma, maior = sum(valores), max(valores)
    vezes = preco / maior
    if round(vezes) >= 2 and abs(vezes - round(vezes)) <= 0.01 * round(vezes):
        return None
    for (razao, dif), g in ((MIN_FORTE, "forte"), (MIN_MEDIO, "medio")):
        if preco >= razao * soma and preco - soma >= dif:
            return "medio" if maior in no_contrato else g
    return None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    tit = lambda d: str(d.get("titulo") or "")  # noqa: E731
    atos = [d for d in sel if _TIT_ATO.search(tit(d)) and not _FORA_ATO.search(tit(d))]
    contratos = [d for d in sel if _TIT_CONTRATO.search(tit(d)) and not _FORA_CONTRATO.search(tit(d))]
    if not atos or not contratos:
        return [], {}
    lidos = [(d, ler_ato(C.ler(pasta, man, d, teto=200000))) for d in atos]
    comparados, achados = 0, {}
    for d in contratos:
        c = ler_contrato(C.ler(pasta, man, d, teto=400000))
        if not c:
            continue
        for cnpj in c["cnpjs"]:
            dele = [(a, x[cnpj]) for a, x in lidos if cnpj in x and x[cnpj]["processos"] & c["processos"]
                    and (not x[cnpj]["contratante"] or x[cnpj]["contratante"] & c["cnpjs"])]
            if not dele:
                continue
            comparados = 1
            valores = set().union(*(x["valores"] for _, x in dele))
            if any(abs(v - c["preco"]) <= 0.01 * v for _, x in dele for v in x["todos"]):
                continue                 # o ato traz o preço do contrato em outro ponto (total do lote, resumo do SIGA)
            g = julgar(c["preco"], valores, c["todos"])
            if g:
                achados[(cnpj, c["preco"])] = {"processo": C.processo(pasta.name), "grau": g, "contrato": C.numero_doc(d), "ato": C.numero_doc(dele[0][0]), "preco": c["preco"],
                                               "autorizado": max(valores), "parcela_a_parte": max(valores) in c["todos"],
                                               "cnpj": cnpj, "contratacao": sorted(dele[0][1]["processos"] & c["processos"])[0]}
    return list(achados.values()), {"processos_com_ato_e_contrato_comparados": comparados}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": b["processo"], "grau": b["grau"], "valor_do_contrato": b["preco"], "valor_do_ato": b["autorizado"],
        "fato": f"{b['contratacao']}|{b['cnpj']}|{b['preco']:.2f}",
        "prova": (f"{b['contrato']}: contrato de R$ {C.fmt(b['preco'])}; {b['ato']}: o ato que autorizou a contratação (processo {b['contratacao']}) traz, para o mesmo "
                  f"CNPJ, R$ {C.fmt(b['autorizado'])} ({b['preco'] / b['autorizado']:.2f} vezes)"
                  + ("; o contrato também imprime o valor do ato: a diferença é parcela somada por fora do preço disputado" if b["parcela_a_parte"] else "")),
        "porque": ("o contrato segue o valor ratificado ou homologado. Inocentes não excluídas: segundo ato fora dos autos lidos, prazo maior que o do ato, "
                   "erro de digitação, outro lote do mesmo fornecedor. Pedir o ato que cobre a diferença e a proposta"),
        "fonte": "ato de autorização e contrato nos autos (SEI) × OB do SIAFE (piso)"} for b in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_ato_e_contrato_comparados", 0), cob, achados, "data/sei_arquivo × SIAFE")
