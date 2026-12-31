# -*- coding: utf-8 -*-
"""Medição de manutenção com as mesmas linhas e as mesmas quantidades em duas unidades, no mesmo pagamento.

ORIGEM (caso do vault): Fundação Saúde × RC Construções, abril de 2024, SEI-080002/019126/2024: as planilhas da UPA Campo Grande I (81845323) e da UPA Santa Cruz
(81845661) repetem dezenas de linhas com código, quantidade e preço iguais, entre elas 29,20 m² de piso vinílico.

SINAL: no mesmo processo, duas planilhas de unidades DIFERENTES; em cada uma, linhas com unidade de medida (un, m², kg, h, mês…) em que quantidade × preço = total; 10 linhas ou mais com a
mesma descrição e a mesma quantidade nas duas, e ao menos 40% da menor. Preço igual não conta: a tabela é a mesma; a quantidade é que deveria vir da medição de cada unidade.
  · forte = 20 linhas ou mais, 60% da menor e R$ 10 mil ou mais nas linhas repetidas;   · medio = o resto.
FORA (por código): posto de trabalho e custo fixo (sem unidade de medida), a mesma unidade em duas versões ou com duas grafias, órgão e laboratório (SEI-070002/022924/2024,
SEI-260005/003310/2026), planilha sem unidade identificada.
INOCENTES NÃO EXCLUÍDAS: rotina mensal igual por contrato (fita, rebite, um mês de ajudante); planilha de estimativa, não de medição; unidade trocada no título.
Pedir a ordem de serviço, a foto e a memória de cálculo de cada linha nas duas unidades. Indício, não acusação.
Norma: Lei 4.320/1964 arts. 62 e 63; Lei 14.133/2021 arts. 117 e 140; Lei 8.666/1993 arts. 67 e 73.
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C

ID = "mesma_medicao_em_duas_unidades"
MIN_LINHAS, MIN_FRACAO = 10, 0.40
FORTE_LINHAS, FORTE_FRACAO, FORTE_VALOR = 20, 0.60, 10_000.0
_TIT = re.compile(r"planilha|medi[çc][ãa]o|\bcustos?\b", re.I)
_N = r"((?:\d{1,3}\.)*\d{1,3},\d{2,4}|\d{1,6})"
_LINHA = re.compile(r"\b(un|und|unid|m|m2|m3|m²|m³|kg|l|h|mes|cj|conj|pc|par|rl|gl|sc|t|km|lt|cm|dm3|chp|chi|txkm)\.?\s+" + _N + r"\s+(?:r\$\s*)?" + _N
                    + r"\s+(?:r\$\s*)?((?:\d{1,3}\.)*\d{1,3},\d{2})(?![\d,])")
_UNIDADE = re.compile(r"\b(upa|hospital|maternidade|policlinica|escola|colegio|ciep|creche|batalhao|delegacia|presidio|unidade prisional)\s*[-–:]?\s+"
                      r"((?:[a-z]{1,14}\s?){1,4}?)(?=\s*(?:[-–(,:;/]|\d|\b(?:eq|rv|mt|se|ad|al|es|ip|it|br|pt|et)\s\d{2}\.|$))")


def unidade(texto_norm: str) -> str | None:
    """A unidade que a planilha mais repete."""
    c = Counter(f"{a} {b.strip()}" for a, b in _UNIDADE.findall(texto_norm) if len(b.strip()) > 2)
    return c.most_common(1)[0][0] if c else None


def outra_unidade(a: str, b: str) -> bool:
    """Nomes sem palavra em comum além do tipo, ou iguais com número diferente (campo grande i × campo grande ii)."""
    pa, pb = ({w for w in x.split()[1:] if len(w) > 3} for x in (a, b))
    na, nb = (re.findall(r"\b[ivx]{1,4}$", x) for x in (a, b))
    return not pa & pb if pa != pb else bool(na and nb and na != nb)


def linhas(texto_norm: str) -> dict[tuple[str, float], float]:
    """{(fim da descrição e unidade de medida, quantidade): total} das linhas em que quantidade × preço confere com o total."""
    out: dict[tuple[str, float], float] = {}
    for m in _LINHA.finditer(texto_norm):
        q, p, t = C.num(m[2]), C.num(m[3]), C.num(m[4])
        if q > 0 and t > 0 and abs(q * p - t) <= 0.011 + 0.006 * q:
            out[re.sub(r"\W+", " ", texto_norm[max(0, m.start() - 40):m.end(1)]).strip()[-32:], q] = t
    return out


def comparar(a: dict[tuple[str, float], float], b: dict[tuple[str, float], float]) -> dict | None:
    iguais = a.keys() & b.keys()
    menor = min(len(a), len(b))
    if len(iguais) < MIN_LINHAS or len(iguais) < MIN_FRACAO * menor:
        return None
    valor = round(min(sum(a[k] for k in iguais), sum(b[k] for k in iguais)), 2)
    forte = len(iguais) >= FORTE_LINHAS and len(iguais) >= FORTE_FRACAO * menor and valor >= FORTE_VALOR
    return {"grau": "forte" if forte else "medio", "iguais": len(iguais), "menor": menor, "valor": valor}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    if len(sel) < 2:
        return [], {}
    lidas = []
    for d in sel:
        t = C.norm(C.ler(pasta, man, d, teto=400000))
        if (ls := linhas(t)) and len(ls) >= MIN_LINHAS and (u := unidade(t)):
            lidas.append((C.numero_doc(d), u, ls))
    achados: dict[tuple, dict] = {}
    for i, (da, ua, la) in enumerate(lidas):
        for db, ub, lb in lidas[:i]:
            if outra_unidade(ua, ub) and (r := comparar(la, lb)):
                k = tuple(sorted((ua, ub)))
                if k not in achados or r["iguais"] > achados[k]["iguais"]:
                    achados[k] = {"processo": C.processo(pasta.name), "a": (db, ub), "b": (da, ua), **r}
    return list(achados.values()), {"processos_com_duas_unidades_medidas": int(len({u for _, u, _ in lidas}) > 1)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": b["processo"], "grau": b["grau"], "linhas_iguais": b["iguais"], "valor_a_explicar": b["valor"],
        "fato": f"{b['processo']}|{'|'.join(sorted((b['a'][1], b['b'][1])))}",
        "prova": (f"{b['a'][0]} ({b['a'][1]}) e {b['b'][0]} ({b['b'][1]}): {b['iguais']} linhas com a mesma descrição e a mesma quantidade, de {b['menor']} na planilha menor; "
                  f"somam R$ {C.fmt(b['valor'])}, sem BDI"),
        "porque": ("a quantidade deveria vir da medição de cada unidade. Inocentes não excluídas: rotina mensal igual por contrato, planilha de estimativa, unidade trocada no título. "
                   "Pedir ordem de serviço, foto e memória de cálculo das linhas repetidas"),
        "fonte": "planilhas de medição nos autos (SEI) × OB do SIAFE (piso)"} for b in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_duas_unidades_medidas", 0), cob, achados, "data/sei_arquivo × SIAFE")
