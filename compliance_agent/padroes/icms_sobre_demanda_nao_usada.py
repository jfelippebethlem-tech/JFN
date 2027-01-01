# -*- coding: utf-8 -*-
"""Conta de luz de alta tensão que cobra ICMS sobre a demanda contratada inteira, inclusive a que não foi usada.

ORIGEM (perícia, 01/01/2027): Instituto Vital Brazil × Enel, SEI-080004/001101/2026 (fatura 141037140: 440 kW faturados na ponta, 379,68 medidos, ICMS de 24% sobre tudo) e
SEI-080004/002028/2026 (141077682). O mesmo na CEASA, SEI-020004/000084/2024 (82249233: 40 kW faturados, 7,81 medidos, ICMS de R$ 514,27).

SINAL: linha «Demanda Ativa», «Demanda Ponta» ou «Demanda Fora Ponta» da fatura com ICMS destacado e demanda medida no mesmo medidor mais de 5% abaixo da faturada
(a folga é a perda de transformação). Indevido = ICMS da linha × (faturada − medida) / faturada. Na tarifa verde a medida é a maior dos dois postos; na azul, a do próprio posto.
  medio = R$ 500,00 ou mais no processo; fraco = menos. Nunca forte: o ICMS volta em parte ao próprio Estado, e a cobrança pode estar em discussão.
FORA (por código): linha sem ICMS (órgão isento: SEEDUC, SEI-030001/004945/2026); ultrapassagem, que é demanda usada; conta sem a leitura do medidor; 2ª via.
MEDIÇÃO (1º/01/2027, 16.594 pastas da VM-1; o acervo inteiro falta): 3 processos, todos médios: DER 330002/002701/2026, R$ 10.113,25 em 40 linhas; SEAP 210098/000108/2023,
R$ 4.767,62 em 18; CEASA 020004/000084/2024, R$ 1.364,68 em 3. Os dois da perícia não têm texto na VM-1: só o teste os cobre.
INOCENTES NÃO EXCLUÍDAS: cobrança já contestada ou compensada em conta seguinte; decisão ou convênio próprio do órgão. Mostra pagamento a mais na conta do órgão, recuperável; não
dano ao Estado inteiro, que é quem recebe o imposto (25% vão aos municípios).
Norma: STF, Tema 176 (RE 593.824): só integra a base do ICMS a demanda efetivamente consumida; STJ, Súmula 391; Lei 4.320/1964 art. 63.
NÃO LÊ: a conta da Light, que nas faturas de órgão estadual lidas não destaca ICMS.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "icms_sobre_demanda_nao_usada"
MEDIO = 500.0
FOLGA = 0.05
_TIT = re.compile(r"fatura(?!mento)|\bcontas?\b|energia|\blight\b|\benel\b|\bluz\b|nota fiscal|\bnf|demonstrativo|anexo", re.I)
_N = r"([\d.]+,\d+)"
_LINHA = re.compile(r"demanda faturada-kw (?P<posto>fora ponta|ponta) [\d.,]+ [\d.,]+ [\d.,]+ (?P<med>[\d.]+,\d+)"
                    r"|demanda (?P<item>ativa|ponta|fora ponta) kw (?P<fat>[\d.]+,\d+) " + _N + " " + _N + " " + _N + " " + _N + r" (?P<aliq>\d{1,2},\d\d) ?% ?(?P<icms>[\d.]+,\d\d)")


def itens(texto: str) -> list[dict]:
    """[{faturada, medida, aliquota, icms, indevido, item, trecho}] das linhas de demanda com ICMS cobrado além do que o medidor registrou. Função pura."""
    t = C.norm(texto)
    out, medido, fechado = [], {}, False
    for m in _LINHA.finditer(t):
        if m["posto"]:
            if fechado:                                       # começou a unidade seguinte da fatura agrupada
                medido, fechado = {}, False
            medido[m["posto"]] = max(medido.get(m["posto"], 0), C.num(m["med"]))
            continue
        fechado = True
        usada = max(medido.values(), default=None) if m["item"] == "ativa" else medido.get(m["item"])
        fat, icms = C.num(m["fat"]), C.num(m["icms"])
        if usada is not None and icms > 0 and usada < fat * (1 - FOLGA):
            out.append({"item": m["item"], "faturada": fat, "medida": usada, "aliquota": C.num(m["aliq"]), "icms": icms, "indevido": round(icms * (fat - usada) / fat, 2),
                        "trecho": C.trecho(t, m.start(), m.end(), 0)})
    return out


def juntar(docs: list[tuple[str, str]]) -> list[dict]:
    """As linhas de todas as faturas, cada uma uma vez: a mesma demanda, medida e imposto em outro documento é a 2ª via (piso)."""
    vistos: dict[tuple, dict] = {}
    for doc, texto in docs:
        aqui: dict[tuple, int] = {}
        for i in itens(texto):
            k = (i["item"], i["faturada"], i["medida"], i["icms"])
            aqui[k] = aqui.get(k, 0) + 1
            vistos.setdefault((*k, aqui[k]), {**i, "doc": doc})
    return list(vistos.values())


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ls = juntar([(C.numero_doc(d), t) for d in sel if "demanda" in (t := C.ler(pasta, man, d) or "").lower()])
    if not ls:
        return [], {}
    soma, pior = round(sum(i["indevido"] for i in ls), 2), max(ls, key=lambda i: i["indevido"])
    return [{"processo": C.processo(pasta.name), "grau": "medio" if soma >= MEDIO else "fraco", "valor_indevido": soma, "linhas": len(ls),
             "prova": (f"R$ {C.fmt(soma)} de ICMS sobre demanda contratada e não usada, em {len(ls)} linha(s) de fatura. A maior, no {pior['doc']}: {C.fmt(pior['faturada'])} kW "
                       f"faturados, {C.fmt(pior['medida'])} kW medidos, ICMS de {C.fmt(pior['aliquota'])}% = R$ {C.fmt(pior['icms'])}; excesso R$ {C.fmt(pior['indevido'])}"),
             "porque": ("o ICMS só incide sobre a demanda efetivamente usada (STF, Tema 176; STJ, Súmula 391). Inocentes não excluídas: cobrança contestada ou compensada depois. "
                        "É valor recuperável na conta do órgão; o imposto entra no próprio Estado"),
             "fonte": "fatura de energia nos autos (SEI)"}], {}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × SIAFE")
