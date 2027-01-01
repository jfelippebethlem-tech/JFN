# -*- coding: utf-8 -*-
"""Medição acumulada maior que o valor da ordem de serviço, na conta da própria planilha.

ORIGEM (perícia, 01/01/2027): Corpo de Bombeiros, SEI-270006/016375/2026 (133622808), 8ª medição da OS 064/2025: ordem de R$ 1.602.875,60, acumulado de R$ 2.016.141,91,
«125,78%» impresso na planilha. A medição do mês, de R$ 425.241,29, cabia em R$ 11.974,98 de saldo.

SINAL: na linha «VALOR TOTAL DA ORDEM DE SERVIÇO COM BDI E DESCONTO», um valor acumulado maior que o da ordem, confirmado pelo percentual impresso ao lado (valor ÷ ordem, ao centésimo).
Se a planilha traz também o valor revisto da ordem, o excesso conta do maior dos dois.
  forte = excesso de R$ 50.000,00 ou mais e processo com OB paga; medio = de R$ 10.000,00 até isso, ou sem OB, ou com aditivo ou ordem revista entre os títulos; fraco = menos.
FORA (por código): acumulado dentro da ordem revista (270006/001698/2024); percentual que não confirma a conta (leitura partida).
MEDIÇÃO (1º/01/2027, 16.594 pastas da VM-1; o acervo inteiro falta): 199 planilhas, 5 processos: 2 fortes (270006/000828/2024 e 000894/2024, mesma OS 018, 9ª e 10ª medições: o excesso de
R$ 200.735,89 é um só), 2 médios (270042/000214/2023 e 000507/2023, mesma OS 033, sem OB encontrada) e 1 fraco. A origem tem o texto vazio no acervo da VM-1; lida por fora, forte.
Quase acesos abertos: 270006/001698/2024 (100,74%), 270006/003202/2024 (112,00%) e 270042/000149/2023 (103,78%), todos dentro da ordem revista.
INOCENTES NÃO EXCLUÍDAS: ordem de serviço ampliada em outro processo; planilha que estornou o excesso depois.
NÃO LÊ: outro modelo de planilha. É o do Corpo de Bombeiros (UG 270006 e 270042).
IRMÃS: `execucao_acima_do_valor_antes_do_aditivo` (contrato), `item_medido_acima_do_contratado` (item). Norma: Lei 14.133/2021 art. 132 (o aditivo vem antes da execução) e art. 140;
Lei 8.666/1993 art. 60, parágrafo único, nos contratos antigos; Lei 4.320/1964 art. 63.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "medicao_acima_da_ordem_de_servico"
FORTE, MEDIO, FOLGA = 50_000.0, 10_000.0, 1.005
_TIT = re.compile(r"planilha|medi[cç]|\bmed\b|or[cç]ament", re.I)
_TIT_FORA = re.compile(r"fotogr|di[aá]rio|nota fiscal|solicita", re.I)
_TIT_ADITIVO = re.compile(r"aditiv|rerratific|re-ratific|replanilh|apostil", re.I)
_LINHA = re.compile(r"valor total da ordem de servico com bdi e desconto(.{0,420})")
_FIM = re.compile(r"administracao local|local da prestacao")
_VALOR = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})*,\d\d)(?!\d| ?%)")
_PCT = re.compile(r"(\d{1,3},\d\d) ?%")


def ler(texto: str) -> dict | None:
    """{ordem, acumulado, pct, excesso} do maior acumulado acima da ordem de serviço, ou None. Função pura."""
    achados = []
    for m in _LINHA.finditer(C.norm(texto)):
        linha = _FIM.split(m[1])[0]
        vs, ps = [C.num(v) for v in _VALOR.findall(linha)], [C.num(p) for p in _PCT.findall(linha)]
        if len(vs) < 2 or not vs[0]:
            continue
        ordem = max(vs[:2]) if len(vs) > 2 else vs[0]
        for v in vs[1:]:
            pct = next((p for p in ps if p > 100 and min(abs(v / base * 100 - p) for base in {vs[0], ordem}) < 0.01), None)
            if pct and v > ordem * FOLGA:
                achados.append({"ordem": ordem, "acumulado": v, "pct": pct, "excesso": round(v - ordem, 2)})
    return max(achados, key=lambda a: a["excesso"], default=None)


def grau(excesso: float, pago: bool, aditivo: bool) -> str:
    if excesso < MEDIO:
        return "fraco"
    return "forte" if excesso >= FORTE and pago and not aditivo else "medio"


def _do_processo(pasta, man, sel):
    docs = [d for d in sel if not _TIT_FORA.search(str(d.get("titulo") or ""))]
    lidas = [(d, t) for d in docs if "ORDEM DE SERVIÇO COM BDI" in (t := re.sub(r"\s+", " ", C.ler(pasta, man, d) or "").upper())]
    rs = [{**r, "doc": C.numero_doc(d)} for d, t in lidas if (r := ler(t))]
    cob = {"planilhas_de_ordem_de_servico": len(lidas)}
    if not rs:
        return [], cob
    r = max(rs, key=lambda r: r["excesso"])
    return [{"processo": C.processo(pasta.name), "grau": "", "valor_da_ordem": r["ordem"], "valor_medido_acumulado": r["acumulado"], "excesso": r["excesso"],
             "aditivo_nos_titulos": any(_TIT_ADITIVO.search(str(d.get("titulo") or "")) for d in C.docs(man)), "docs": [x["doc"] for x in rs][:10],
             "prova": f"{r['doc']}: ordem de serviço de R$ {C.fmt(r['ordem'])} e medição acumulada de R$ {C.fmt(r['acumulado'])} ({C.fmt(r['pct'])}%), R$ {C.fmt(r['excesso'])} acima",
             "porque": ("serviço medido além do que a ordem autorizou, sem aumento anterior nos autos. Inocentes não excluídas: ordem ampliada em outro processo; estorno em medição "
                        "posterior. Pedir o ato que ampliou a ordem de serviço"),
             "fonte": "planilha da medição nos autos (SEI)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    for a in achados:
        a["grau"] = grau(a["excesso"], bool(a.get("valor_pago_ob")), a["aditivo_nos_titulos"])
    return C.resultado(ID, cob.get("planilhas_de_ordem_de_servico", 0), cob, achados, "data/sei_arquivo × SIAFE")
