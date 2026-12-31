# -*- coding: utf-8 -*-
"""Memória de cálculo que repete, uma a uma, as quantidades de OUTRA medição, em outro processo de pagamento.

ORIGEM (caso do vault, 26/12/2026): Seappa × G. S. Gouvêa: a memória da 2ª medição de 2025 (SEI-020001/001534/2025, 96974545) é a da 4ª medição de
2024 (SEI-020001/000893/2024, 70778736), até no título; soma R$ 323.045,18 e a nota atestada é de R$ 349.288,17.
Segundo caso, mais fraco, achado pela regra: Seappa × RPS Empresarial, contrato 014/2023: a memória da medição 21 (02 a 21/01/2026,
SEI-020001/000570/2026) repete todas as quantidades da medição 20 (04 a 28/11/2025, SEI-020001/001022/2025). O texto foi editado: a base dos
caminhões caiu de 480 para 416 horas e as horas calculadas ficaram as mesmas (96 e 48).

SINAL: duas memórias de cálculo de obra ou máquina (com código EMOP ou horas de equipamento), em processos diferentes, com as mesmas quantidades
(20 ou mais valores distintos com centavos, todos iguais).
  · forte = todos os outros números do texto também são iguais (cópia) e os números SEI distam 3 milhões ou mais (meses entre uma e outra);
  · medio = só as quantidades se repetem (texto editado), ou as juntadas são próximas.
A quantidade medida num mês dificilmente se repete inteira em outro. No MESMO processo a cópia costuma ser a peça da empresa rejuntada pela fiscalização (38 dos
41 grupos medidos em 31/12/2026), e memória por posto de trabalho é fixa: as duas ficam fora.
31/12/2026, lidos nos autos os 5 primeiros achados: 3 eram falsos. O reajuste da medição, pago em outro processo, repete a memória dela (SEI-070001/000537 e
000536/2026); o quadro com uma coluna por medição traz as anteriores (SEI-330001/000453 e 000313/2026). Os dois ficam fora.
INOCENTES NÃO EXCLUÍDAS: a mesma medição reapresentada em processo novo, com o anterior cancelado; aluguel por mês cheio, em que a quantidade é
fixa. Pedir a memória verdadeira e as partes diárias das máquinas. Indício, não acusação.
Norma: Lei 4.320/1964 arts. 62 e 63, §2º; Lei 14.133/2021 art. 140; Lei 8.666/1993 art. 73.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "memoria_de_outra_medicao"
MIN_NUMEROS, DISTANCIA_SEI = 20, 3_000_000
_TIT = re.compile(r"mem[oó]rias?\s+(?:de\s+|do\s+)?c[aá]lculo", re.I)
_TIT_FORA = re.compile(r"reaj|repactu|or[cç]ament|estimat|INSS|ISS|impost|folha|rescis|projeto|cancelad", re.I)
_NUM = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})*,\d{2,3}(?!\d)")
_OBRA = re.compile(r"\b\d{2}\.\d{3}\.\d{4}-[\dA-Z]\b|hora/dia|hora (?:im)?produtiv", re.I)
_POSTO = re.compile(r"n[º°o]\s*de postos|valor unit[aá]rio mensal", re.I)

_VARIAS = re.compile(r"medi[cç][aã]o\s*\d+\s+medi[cç][aã]o\s*\d+", re.I)       # quadro com uma coluna por medição: traz sempre as anteriores


def assinatura(texto: str) -> tuple[str, ...] | None:
    """Os números com centavos da memória, em ordem; None se não é memória de obra ou se traz poucos."""
    if not _OBRA.search(texto or "") or _POSTO.search(texto) or _VARIAS.search(texto):
        return None
    ns = _NUM.findall(texto)
    return tuple(sorted(ns)) if len(set(ns)) >= MIN_NUMEROS else None


def todos_os_numeros(texto: str) -> tuple[str, ...]:
    """Todos os números do texto, sem o cabeçalho «[título (número SEI)]»: iguais só quando a peça é cópia."""
    return tuple(sorted(re.findall(r"\d[\d.,]*", re.sub(r"^\s*\[[^\]]*\]", "", texto or ""))))


def repetidas(memorias: list[dict]) -> list[dict]:
    """[{processo, sei, doc, numeros, todos}] → a segunda aparição da mesma memória em outro processo."""
    grupos: dict[tuple, list[dict]] = {}
    for m in memorias:
        grupos.setdefault(m["numeros"], []).append(m)
    out = []
    for g in grupos.values():
        g = sorted(g, key=lambda m: m["sei"])
        for m in g[1:]:
            if m["processo"] != g[0]["processo"]:
                out.append({"antes": g[0], "depois": m, "copia": m["todos"] == g[0]["todos"],
                            "grau": "forte" if m["todos"] == g[0]["todos"] and m["sei"] - g[0]["sei"] >= DISTANCIA_SEI else "medio"})
                break
    return out


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    out = []
    for d in sel:
        tit = str(d.get("titulo") or "")
        sei = re.search(r"\((\d{7,10})\)\s*$", tit)
        if sei and not _TIT_FORA.search(tit) and (a := assinatura(t := C.ler(pasta, man, d))):
            out.append({"processo": C.processo(pasta.name), "sei": int(sei[1]), "doc": C.numero_doc(d), "numeros": a, "todos": todos_os_numeros(t)})
    return out, {"memorias_lidas": len(out)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    memorias, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = []
    for r in repetidas(memorias):
        a, b = r["antes"], r["depois"]
        achados.append({
            "processo": b["processo"], "grau": r["grau"], "outro_processo": a["processo"],
            "prova": (f"{b['doc']}: memória de cálculo com as mesmas quantidades ({len(set(b['numeros']))} valores distintos) da memória {a['doc']} do processo "
                      f"{a['processo']}; " + ("todos os números do texto são iguais: é a mesma peça" if r["copia"]
                                                  else "o texto foi editado, as quantidades não")),
            "porque": ("a quantidade medida num mês dificilmente se repete inteira em outro. Inocentes não excluídas: a mesma medição reapresentada em "
                       "processo novo; aluguel por mês cheio. Comparar com a planilha e a nota de cada processo e pedir a memória do período"),
            "fonte": "memórias de cálculo nos autos (SEI) × OB do SIAFE (piso)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("memorias_lidas", 0), cob, achados, "data/sei_arquivo × SIAFE")
