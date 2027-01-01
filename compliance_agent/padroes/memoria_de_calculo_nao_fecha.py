# -*- coding: utf-8 -*-
"""Memória de cálculo da medição em que o percentual declarado na linha não foi aplicado: a quantidade lançada é a cheia.

ORIGEM (perícia, conferido em 1º/01/2027): SEI-260007/013202/2026, doc 143713637, item 9.1 (alvenaria): «6,77 x 4,75 x 70,00% = 32,15», quando a conta
dá 22,51; «11,90 x 4,75 x 70,00% = 56,52», quando dá 39,57. O fator de 70% foi declarado e não aplicado. No mesmo documento outras 90 linhas fecham.

SINAL: linha «a x b x p% = r» em que r é o produto SEM o percentual, em documento que se deixa conferir: 10 linhas ou mais, e 85% delas fechando.
  forte = duas linhas ou mais com percentual que nenhum multiplicador inteiro compensa (70%, 11%); medio = uma linha assim, ou percentual que um
  multiplicador oculto compensaria (50% = duas faces, 25% = quatro).
FORA (por código): qualquer outro resultado maior que a conta. MEDIÇÃO (1º/01/2027, 42.922 pastas, 2.432 memórias, 512.505 linhas): dos 303 achados da
primeira passada, 297 eram multiplicador que a planilha não escreve (repetições, lados, unidades: «4,00 x 0,40 = 9,60»), e não erro. Também fora: documento
em que outra linha prova o mesmo multiplicador oculto (020001/007423/2025: 80% e 10%, ambas vezes 10); conta com soma, subtração, divisão ou parêntese antes
do primeiro fator; documento em que menos de 85% fecha.
INOCENTES NÃO EXCLUÍDAS: erro só na memória, com a quantidade certa na planilha de medição; duas peças iguais sem dizer, no percentual de 50%.
O achado é a QUANTIDADE a mais, na unidade do item; o valor depende do preço unitário na planilha.
IRMÃS: `memoria_de_outra_medicao`, `item_medido_acima_do_contratado`. Norma: Lei 4.320/1964 art. 63; Lei 14.133/2021 arts. 117 e 140.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "memoria_de_calculo_nao_fecha"
MIN_LINHAS, FECHAM = 10, 0.85
_TIT = re.compile(r"mem[oó]ria|medi[cç][aã]o|boletim|c[aá]lculo|planilha", re.I)
_TIT_FORA = re.compile(r"proposta|cota[cç]|or[cç]amento|contrato|edital|termo de refer|parecer|despacho|folha|tribut|reten", re.I)
_N = r"\d[\d.]*(?:,\d+)?"
_CONTA = re.compile(r"(?<![\d,.])(" + _N + r" ?%?(?: ?[a-zA-Z²³]{1,5})?(?: ?[xX×*] ?" + _N + r" ?%?(?: ?(?:m|m2|m3|m²|m³|un|h|hs|dias?|meses|m[eê]s)\b)?){1,6})"
                    r" ?= ?(?:[A-Za-z²³]{1,7}\.? ?)?(" + _N + r")(?![\d,%]| ?%)")
_FATOR = re.compile(r"(" + _N + r") ?(%?)")


def _n(s: str) -> float:
    return float(s.replace(".", "").replace(",", ".")) if "," in s or re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s) else float(s)


def contas(texto: str) -> list[dict]:
    """[{trecho, produto, lancado, fecha, fator_ignorado}] de cada «a x b x c = r». Função pura."""
    t, out = re.sub(r"\s+", " ", texto or ""), []
    for m in _CONTA.finditer(t):
        if re.search(r"[-+/(–]\s?$", t[max(0, m.start() - 3):m.start()]):
            continue
        try:
            fs = [(_n(v) / (100 if p else 1), bool(p)) for v, p in _FATOR.findall(re.sub(r"m[23]\b", "m", m[1]))]
            r = _n(m[2])
        except ValueError:
            continue
        prod = 1.0
        for f, _ in fs:
            prod *= f
        if prod < 0.01 or r <= 0:
            continue
        folga = max(0.011, prod * (0.002 + sum(0.005 / f for f, p in fs if not p and f % 1)))      # fator escrito com duas casas
        ign = next((f for f, p in fs if p and 0 < f < 1 and abs(prod / f - r) <= max(0.011, folga / f if prod > 1 else 0.02 * prod / f)), None)
        out.append({"trecho": m[0], "produto": round(prod, 2), "lancado": r, "fecha": abs(prod - r) <= folga, "fator_ignorado": ign})
    return out


def avaliar(cs: list[dict]) -> dict | None:
    """{grau, linhas, a_mais} do documento que se deixa conferir; None = nada a apontar."""
    if len(cs) < MIN_LINHAS or sum(c["fecha"] for c in cs) < FECHAM * len(cs):
        return None
    def vezes(c):                                       # por quanto a planilha multiplicou sem escrever
        return round(c["lancado"] / c["produto"], 2)
    ocultos = {vezes(c) for c in cs if not c["fecha"] and not c["fator_ignorado"]}
    mais = [c for c in cs if c["fator_ignorado"] and not c["fecha"] and vezes(c) not in ocultos]
    if not mais:
        return None
    firmes = [c for c in mais if abs(1 / c["fator_ignorado"] - round(1 / c["fator_ignorado"])) > 0.01]
    return {"grau": "forte" if len(firmes) >= 2 else "medio", "linhas": sorted(mais, key=lambda c: c["produto"] - c["lancado"]),
            "a_mais": round(sum(c["lancado"] - c["produto"] for c in mais), 2), "conferidas": len(cs)}


def _do_processo(pasta, man, sel):
    cob, por, vistos = collections.Counter(), [], set()
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        cs = contas(C.ler(pasta, man, d) or "")
        if len(cs) < MIN_LINHAS:
            continue
        cob["memorias_lidas"] += 1
        cob["linhas_conferidas"] += len(cs)
        cob["memoria_com_fator_oculto"] += sum(c["fecha"] for c in cs) < FECHAM * len(cs)
        r = avaliar(cs)
        k = r and tuple(c["trecho"] for c in r["linhas"])
        if r and k not in vistos:                       # a mesma memória juntada de novo
            vistos.add(k)
            por.append({**r, "doc": C.numero_doc(d)})
    if not por:
        return [], cob
    por.sort(key=lambda r: (r["grau"] != "forte", -len(r["linhas"])))
    n = sum(len(r["linhas"]) for r in por)
    return [{
        "processo": C.processo(pasta.name), "grau": por[0]["grau"], "linhas": n, "docs": [r["doc"] for r in por][:20],
        "prova": f"{n} linha(s) da memória de cálculo com o percentual declarado e não aplicado: " + " | ".join(
            f"{r['doc']} ({r['conferidas']} linhas conferidas): " + "; ".join(
                f"\"{c['trecho']}\", a conta dá {C.fmt(c['produto'])}"
                for c in r["linhas"][:4]) for r in por[:3]),
        "porque": ("a quantidade paga sai da memória; resultado maior que a conta é medição a mais. Inocentes não excluídas: duas peças iguais sem dizer, quando o percentual é 50%; "
                   "erro só na memória, com a quantidade certa na planilha. Conferir a quantidade do item na planilha de medição e o preço unitário"),
        "fonte": "memória de cálculo da medição nos autos (data/sei_arquivo)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
