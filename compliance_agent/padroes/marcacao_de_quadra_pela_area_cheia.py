# -*- coding: utf-8 -*-
"""Pintura das LINHAS da quadra (EMOP 17.040.0020 e 0021) medida pela área do piso inteiro.

ORIGEM (perícia, conferido em 1º/01/2027): FAETEC, SEI-260005/002605/2026, doc 128108826 (Nova Friburgo, 39ª medição): «37,80 m × 25,20 m = 952,56 m²» a
R$ 72,32, R$ 68.889,13. É a quadra toda, já paga como pintura epóxi no item anterior com os mesmos 952,56 m². O próprio item manda medir
«PELA AREA REAL DE PINTURA», com fita crepe «COMO LIMITADOR DE LINHAS».

SINAL, na memória de cálculo do item: linha com comprimento e largura de 5 m ou mais.
  forte = 100% dessa área; medio = percentual redondo arbitrado sobre ela (SEI-260005/001192/2026, doc 125079155: 20% de 63 × 21 m e de 30 × 18 m).
Linha de quadra tem de 5 a 8 cm de largura: a área real vem do comprimento das linhas. Item sem quantidade no mês e pintura de piso (17.040.0024) ficam fora.
INOCENTES NÃO EXCLUÍDAS: a pintura colorida das áreas internas da quadra (garrafão, áreas de gol) lançada neste item por falta de outro; percentual tirado de
levantamento que não está nos autos; estorno em medição posterior. O valor é o do item medido, não o do excesso: quanto sobra depende do levantamento das linhas.
Norma: Lei 4.320/1964 art. 63; Lei 14.133/2021 arts. 117 e 140 (Lei 8.666/1993 arts. 67 e 73); catálogo EMOP, descrição do item.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "marcacao_de_quadra_pela_area_cheia"
LADO_MINIMO = 5.0            # m: nenhuma linha de quadra tem essa largura
_TIT = re.compile(r"medi|mem[oó]ria|boletim|planilha|c[aá]lculo|anexo|or[cç]amento", re.I)
_COD = re.compile(r"17\.040\.002[01]")
_ITEM = re.compile(r"(17\.040\.002[01])(?:-\w)? MARCA[CÇ][AÃ]O DE QUADRA.{0,300}? M2 (?:R\$ ?)?(" + C.MOEDA + r")(?: R\$)? (" + C.MOEDA + r") (?:R\$ ?)?(" + C.MOEDA + r")", re.I)
_MEMORIA = re.compile(r"(17\.040\.002[01])(?:-\w)? M2 (" + C.MOEDA + r") (COMPRIMENTO.{0,1500}?)(?= \d\d\.\d\d(?:\.\d\d)? |\Z)", re.I)
_LINHA = re.compile(r"(" + C.MOEDA + r") m (" + C.MOEDA + r") m (?:[―—-]+ |" + C.MOEDA + r" m )?(?:" + C.MOEDA + r" und )?(?:(\d{1,3})% )?(" + C.MOEDA + r") m²", re.I)


def medir(texto: str) -> list[dict]:
    """Itens de marcação de quadra medidos pelo piso: {codigo, preco, quantidade, valor, base, percentual, conta}. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    itens = {(m[1], C.num(m[3])): (C.num(m[2]), C.num(m[4])) for m in _ITEM.finditer(t)}
    out = {}
    for m in _MEMORIA.finditer(t):
        q = C.num(m[2])
        piso = [x for x in _LINHA.finditer(m[3]) if min(C.num(x[1]), C.num(x[2])) >= LADO_MINIMO and C.num(x[4]) > 0]
        if not piso or (m[1], q) not in itens:
            continue
        pct = [min(100.0, round(100 * C.num(x[4]) / (C.num(x[1]) * C.num(x[2])))) for x in piso]      # a memória nem sempre escreve o percentual
        preco, valor = itens[(m[1], q)]
        out[(m[1], q)] = {"codigo": m[1], "preco": preco, "quantidade": q, "valor": valor, "base": "area_cheia" if max(pct) >= 99 else "percentual", "percentual": max(pct),
                          "conta": " + ".join(f"{x[1]} m × {x[2]} m" + (f" × {p:.0f}%" if p < 99 else "") for x, p in zip(piso, pct))}
    return list(out.values())


def _do_processo(pasta, man, sel):
    cob, por = collections.Counter(), {}
    for d in sel:
        t = C.ler(pasta, man, d) or ""
        if not _COD.search(t):
            continue
        cob["documentos_com_o_item"] += 1
        for m in medir(t):
            por.setdefault((m["codigo"], m["conta"], m["quantidade"]), {**m, "doc": C.numero_doc(d)})      # o boletim costuma estar duas vezes nos autos
    if not por:
        return [], cob
    ms = sorted(por.values(), key=lambda m: (m["base"] != "area_cheia", -m["valor"]))
    total = round(sum(m["valor"] for m in ms), 2)
    return [{
        "processo": C.processo(pasta.name), "grau": "forte" if ms[0]["base"] == "area_cheia" else "medio", "valor_medido": total, "docs": [m["doc"] for m in ms][:20],
        "prova": f"R$ {C.fmt(total)} de pintura de linhas de quadra medidos pelo piso: " + " | ".join(
            f"{m['doc']}: item {m['codigo']}, {m['conta']} = {C.fmt(m['quantidade'])} m² a R$ {C.fmt(m['preco'])}, R$ {C.fmt(m['valor'])}" for m in ms[:4]),
        "porque": ("o item manda medir pela área real de pintura, que são as linhas de 5 a 8 cm, e não pelo piso; pedir o levantamento das linhas e glosar o excesso. Inocentes não "
                   "excluídas: pintura colorida interna lançada neste item; percentual com levantamento fora dos autos; estorno posterior"),
        "fonte": "boletim e memória de cálculo da medição (data/sei_arquivo)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, sorted(achados, key=lambda a: -a["valor_medido"]), "data/sei_arquivo")
