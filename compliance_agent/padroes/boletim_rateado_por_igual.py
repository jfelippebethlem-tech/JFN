# -*- coding: utf-8 -*-
"""Boletim de medição em que TODOS os itens da obra avançam na mesma fração: é o preço rateado, não serviço medido.

ORIGEM (caso do vault, 26/12/2026): SEEDUC, CIEP 513, SEI-030001/086131/2024: nos boletins 1 a 12 (99506056 a 99506634), de R$ 300.000,00 cada, os 13
itens medem 7,890% do contratado; no 13º, 5,317%. Demolição, telhado e pintura não andam juntos.

SINAL: linhas com quatro valores seguidos (contratado, medido, acumulado, saldo) que fecham a conta contratado − acumulado = saldo. Oito itens ou
mais, de valores contratados distintos, com medido = fração × contratado, ao centavo, para a mesma fração (entre 1% e 95%). Linha de saldo zero não conta: o preço
com e sem BDI (80,645%) imita o rateio (SEI-330001/000749/2025); o FGTS de 8% da folha analítica também (SEI-330001/000471/2025).
31/12/2026, lidos nos autos os 5 primeiros achados: 4 eram falsos. O cronograma repete a parcela prevista pela metade (SEI-330001/000513/2025); a planilha
FOPAG é folha de pagamento (SEI-080001/000251/2025); a folha de pessoal vem DENTRO do PDF da medição (SEI-070002/022404/2025 e 007040/2024, 8,000%).
  · forte = nenhum item foge da fração;   · medio = foge até um em cada dez.
INOCENTES NÃO EXCLUÍDAS: pagamento por parcelas iguais previsto no contrato (preço global com cronograma linear); boletim refeito depois só para
repartir a nota. Serviço contínuo medido por mês fica fora quando o título ou o texto diz manutenção. Indício, não acusação.
Norma: Lei 4.320/1964 arts. 62 e 63; Lei 14.133/2021 art. 140; Lei 8.666/1993 art. 73.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "boletim_rateado_por_igual"
MIN_ITENS, FRACAO_MIN, FRACAO_MAX, FOGEM_MEDIO = 8, 0.01, 0.95, 0.10
_TIT = re.compile(r"boletim|medi[cç][aã]o|planilha", re.I)
_TIT_FORA = re.compile(r"fotogr|folha|fopag|cronograma|or[cç]ament|nota t[eé]cnica|cancelad|meteorol|ocorr", re.I)
_CONTINUO = re.compile(r"manuten[cç][aã]o (?:predial|preventiva)|servi[cç]os? cont[ií]nu", re.I)
_FGTS = 0.08
_V = r"((?:\d{1,3}\.)*\d{1,3},\d{2})(?![\d%])"
_SEP = r"\s*(?:R\$)?\s*(?:\|\s*)?(?:R\$)?\s*"
_LINHA = re.compile(r"(?<![\d.,])" + _V + "(?=" + _SEP + _V + _SEP + _V + _SEP + _V + ")")


def itens(texto: str) -> list[tuple[float, float]]:
    """[(contratado, medido no período)] das linhas cuja conta contratado − acumulado = saldo fecha."""
    t = re.sub(r"\s+", " ", texto or "")
    out = []
    for m in _LINHA.finditer(t):
        a, b, c, d = (C.num(x) for x in m.groups())
        if 0 < b <= c < a and abs(a - c - d) <= 0.02:
            out.append((a, b))
    return out


def julgar(linhas: list[tuple[float, float]]) -> dict | None:
    """Mesma fração em (quase) todos os itens → {grau, fracao, itens, fogem}; o total da planilha não conta como item."""
    its = list(dict.fromkeys(x for x in linhas if x[0] >= 100))
    maior = max((a for a, _ in its), default=0.0)
    if maior >= 0.9 * (sum(a for a, _ in its) - maior):            # é a linha do total
        its = [x for x in its if x[0] != maior]
    if len({a for a, _ in its}) < MIN_ITENS:
        return None
    a0, b0 = max(its)
    f = b0 / a0
    iguais = [x for x in its if abs(x[1] - f * x[0]) <= 0.011 + 0.006 * x[0] / a0]
    fogem = len(its) - len(iguais)
    if not FRACAO_MIN <= f <= FRACAO_MAX or len({a for a, _ in iguais}) < MIN_ITENS or fogem > FOGEM_MEDIO * len(its):
        return None
    return {"grau": "medio" if fogem else "forte", "fracao": f, "itens": len(its), "fogem": fogem}


def e_o_fgts(r: dict, texto: str) -> bool:
    """8,000% num documento que fala em FGTS: a folha de pessoal anexada à medição."""
    return abs(r["fracao"] - _FGTS) < 5e-5 and re.search(r"\bFGTS\b", texto) is not None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    achs, lidos = [], 0
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        t = C.ler(pasta, man, d, teto=200000)
        its = itens(t)
        lidos += len(its) >= MIN_ITENS
        r = julgar(its)
        if r and not e_o_fgts(r, t) and not _CONTINUO.search(f"{d.get('titulo')} {t[:5000]}"):
            achs.append({**r, "doc": C.numero_doc(d)})
    cob = {"processos_com_boletim_lido": int(lidos > 0), "boletins_lidos": lidos}
    if not achs:
        return [], cob
    return [{"processo": C.processo(pasta.name), "boletins": achs}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = []
    for b in brutos:
        bs = sorted(b["boletins"], key=lambda x: x["grau"] != "forte")
        achados.append({
            "processo": b["processo"], "grau": bs[0]["grau"], "boletins_rateados": len(bs),
            "prova": f"{len(bs)} boletins com todos os itens na mesma fração: " + "; ".join(
                f"{x['doc']}: {x['itens']} itens a {100 * x['fracao']:.3f}% do contratado".replace(".", ",")
                + (f" ({x['fogem']} fogem)" if x["fogem"] else "") for x in bs[:4]),
            "porque": ("etapas diferentes da obra não avançam na mesma fração; o boletim repartiu o valor da nota, em vez de medir. Inocentes não "
                       "excluídas: parcela fixa prevista em contrato; boletim refeito depois. Pedir memória com as quantidades do período, "
                       "diário e fotos"),
            "fonte": "boletim de medição nos autos (SEI) × OB do SIAFE (piso)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_boletim_lido", 0), cob, achados, "data/sei_arquivo × SIAFE")
