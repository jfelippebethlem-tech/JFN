# -*- coding: utf-8 -*-
"""O próprio boletim de medição imprime saldo NEGATIVO: mediu-se de um item mais do que o contrato tinha.

ORIGEM (caso do vault): SEIOP (Cidades) × Consórcio Valplat, SEI-330001/000418/2024, 12ª medição (71019790): «M3 16,48 381,81 6.292,22 363,20
138.671,48 - - 363,20 138.671,48 (346,72) (132.379,26)»: 16,48 m³ de concreto contratados, 363,20 m³ medidos. Sete itens, R$ 279.831,37.
Segundo caso, achado pela regra: Consórcio Parque Novo Mundo, SEI-330001/000783/2025: transporte com 2.016.974,80 t.km contratadas e 3.686.730,25
medidas (99985083); o órgão só estornou R$ 1.141.409,77 na 34ª medição (119183705).

SINAL: par «(quantidade) (valor)» negativo que fecha a conta na mesma linha: acumulado − contratado = o negativo, na quantidade E no valor.
  · forte = excesso de R$ 50 mil ou mais, com um item a mais que o dobro do contratado;   · medio = excesso de R$ 10 mil ou mais;
  · havendo termo aditivo ou planilha readequada entre os títulos do processo, no máximo medio: o acréscimo pode ter sido coberto depois.
Quantidade negativa no período (estorno) não é acumulado: Omega em Caxias, SEI-330001/000433/2025, 98672641, saiu por isso.
Vale o documento de maior excesso; a mesma linha repetida conta uma vez.
INOCENTES NÃO EXCLUÍDAS: boletim posterior que estornou o excesso; rerratificação já autorizada que o boletim ainda não trazia; troca de quantidades entre itens, sem mudar o total;
planilha com quantidade contratada digitada errado. Pedir o aditivo, a memória do item e a planilha readequada. Indício, não acusação.
Norma: Lei 14.133/2021 arts. 124, 125 e 132; Lei 8.666/1993 arts. 60, parágrafo único, e 65, §§1º e 2º; Lei 4.320/1964 arts. 62 e 63.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "item_medido_acima_do_contratado"
MIN_MEDIO, MIN_FORTE, JANELA = 10_000.0, 50_000.0, 230
_TIT = re.compile(r"boletim|medi[cç][aã]o|planilha", re.I)
_TIT_FORA = re.compile(r"fotogr|folha|or[cç]ament|mem[oó]ria|cancelad|readequa|rerratific", re.I)
_TIT_ADITIVO = re.compile(r"termo aditivo|\baditivo|readequa|re-?r?ratifica", re.I)
_V = r"((?:\d{1,3}\.)*\d{1,3},\d{2,3})"
_NEGATIVO = re.compile(r"\(\s*" + _V + r"\s*\)\s*(?:R\$\s*)?\(\s*" + _V + r"\s*\)|(?<![\d,] )-\s?" + _V + r"\s+(?:R\$\s*-\s?|-\s?R\$\s*|-\s?)" + _V
                       + "|" + _V + r"\s?-\s+" + _V + r"\s?-(?=\s*R\$)")
_ESTORNO = re.compile(_V + r"\s?-\s+" + _V + r"\s?-(?=\s|R\$)")      # «5.861,84 - 5.334,27 -R$» é medição estornada, não acumulado
_NUM = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2,3}(?![\d.,]*\d)")
_INTEIRO = re.compile(r"(?<![\d.,/-])\d{1,6}(?![\d.,/-]*\d)")
_CODIGO = re.compile(r"\b\d{2}\.\d{3}\.\d{4}-[\dA-Z]\b")


def itens_negativos(texto: str) -> list[dict]:
    """[{contratado, acumulado, excesso, vezes, codigo}] das linhas em que o saldo negativo confere na quantidade e no valor."""
    t = re.sub(r"\s+", " ", texto or "")
    out: dict[tuple, dict] = {}
    for m in _NEGATIVO.finditer(t):
        nq, nv = (C.num(x) for x in [g for g in m.groups() if g])
        if nq <= 0 or nv < 100:
            continue
        antes = _ESTORNO.sub(" ", t[max(0, m.start() - JANELA):m.start()])
        ns = [C.num(x) for x in _NUM.findall(antes)]
        valor = next(((a, b) for a in ns for b in ns if a > 0 and abs(b - a - nv) <= 0.05), None)
        qtd = next(((a, b) for a in ns + [float(x) for x in _INTEIRO.findall(antes)] for b in ns if a > 0 and abs(b - a - nq) <= 0.011), None)
        if not valor or not qtd or abs(valor[1] / valor[0] - qtd[1] / qtd[0]) > 0.02 * qtd[1] / qtd[0]:
            continue
        if any(abs(C.num(x) - qtd[0]) <= 0.011 for x in _NUM.findall(t[m.end():m.end() + 40])):
            continue                     # o negativo é o estorno do período: o acumulado, logo depois, volta ao contratado
        cod = _CODIGO.findall(t[max(0, m.start() - 700):m.start()])
        out.setdefault((valor, nv), {"contratado": qtd[0], "acumulado": qtd[1], "excesso": nv, "vezes": qtd[1] / qtd[0], "codigo": cod[-1] if cod else None})
    return list(out.values())


def julgar(itens: list[dict], com_aditivo: bool = False) -> str | None:
    total = sum(x["excesso"] for x in itens)
    if total < MIN_MEDIO:
        return None
    return "forte" if total >= MIN_FORTE and max(x["vezes"] for x in itens) >= 2 and not com_aditivo else "medio"


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    melhor, com_excesso = None, 0
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        its = itens_negativos(C.ler(pasta, man, d, teto=400000))
        total = sum(x["excesso"] for x in its)
        com_excesso += total >= MIN_MEDIO
        if its and (melhor is None or total > melhor["total"]):
            melhor = {"doc": C.numero_doc(d), "itens": sorted(its, key=lambda x: -x["excesso"]), "total": round(total, 2)}
    aditivo = any(_TIT_ADITIVO.search(str(d.get("titulo") or "")) for d in C.docs(man))
    g = melhor and julgar(melhor["itens"], aditivo)
    return ([{"processo": C.processo(pasta.name), "grau": g, "aditivo": aditivo, "boletins": com_excesso, **melhor}] if g else []), {"processos_com_saldo_negativo": int(bool(melhor))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": b["processo"], "grau": b["grau"], "excesso_medido": b["total"], "itens_com_excesso": len(b["itens"]), "boletins_com_excesso": b["boletins"],
        "prova": (f"{b['doc']}: {len(b['itens'])} itens com saldo negativo, R$ {C.fmt(b['total'])} acima do contratado: " + "; ".join(
            f"{x['codigo'] or 'item'}: contratado {C.fmt(x['contratado'])}, medido {C.fmt(x['acumulado'])} (R$ {C.fmt(x['excesso'])} a mais)"
            for x in b["itens"][:4]) + (f"; o excesso aparece em {b['boletins']} boletins" if b["boletins"] > 1 else "") + ("; há aditivo ou planilha readequada nos autos: conferir se cobre" if b["aditivo"] else "")),
        "porque": ("quantidade acima da contratada só se paga com termo aditivo ou rerratificação anterior. Inocentes não excluídas: "
                   "rerratificação autorizada que o boletim não trazia; compensação entre itens; quantidade contratada digitada errado. "
                   "Pedir o aditivo, a memória do item e a planilha readequada"),
        "fonte": "boletim de medição nos autos (SEI) × OB do SIAFE (piso)"} for b in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_doc_do_tipo", 0), cob, achados, "data/sei_arquivo × SIAFE")
