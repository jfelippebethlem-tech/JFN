# -*- coding: utf-8 -*-
"""Imposto de renda declarado na nota fiscal e não retido na liquidação: a receita é do próprio Estado.

ORIGEM (1º/01/2027, a partir da perícia de SEI-140001/057889/2025, em que a nota declara IR e contribuições retidos e a NL só retém o IR). O IR retido na
fonte sobre o que o Estado paga pertence ao Estado (Constituição, art. 157, I; STF, Tema 1130): pagar o valor cheio é abrir mão de receita própria.

SINAL: a Nota de Liquidação (SIAFE) lista as retenções e as notas que liquida. Para cada NL em que TODAS as notas foram achadas nos autos com o IR
declarado, soma-se o IR das notas e procura-se esse valor entre as retenções.
  forte = a Ordem Bancária paga daquela NL é o total menos as retenções listadas, ao centavo: o IR saiu do caixa junto, e soma R$ 1.000 ou mais; medio = valor menor, ou a OB da NL não fecha
  com a conta (duas NL numa OB, por exemplo); fraco = NL ainda sem OB, quando dá tempo de reter.
PROVA DA LEITURA (por código): a soma das notas da NL fecha com o «Total Documentos Comprobatórios», a soma das retenções fecha com o «Total Retenção», e o
IR da nota é, ao centavo, uma alíquota legal (IN RFB 1.234/2012 ou RIR: 0,24%; 1%; 1,2%; 1,5%; 2,4%; 4,8%) sobre o valor da nota na NL.
FORA (por código): optante do Simples; IR retido em outra NL do processo (mesmo valor); IR retido por outra alíquota legal (25 NL da Fundação Saúde retêm
1,2%, a alíquota de serviço hospitalar, e a nota declara 1,5%); OB que mostra o desconto feito (210001/122443/2026); IR de até R$ 10 por NL (Lei 9.430/1996,
art. 67); NL anulada; retenção de valor parecido, porém diferente (só contada: pode ser outra base).
MEDIÇÃO (1º/01/2027, 43.272 pastas, 29.885 NL lidas): em 4.619 NL com o IR em todas as notas, 4.278 o retiveram; em 45 das demais a OB saiu pelo valor cheio. As contribuições federais (PIS, COFINS, CSLL) não entram: o Estado só as retém se tiver convênio (Lei 10.833/2003, art. 33).
INOCENTES NÃO EXCLUÍDAS: fornecedor imune ou isento que preencheu o campo da nota; recolhimento posterior por outra via.
IRMÃS: `iss_declarado_retido_nao_retido`. Norma: CF art. 157, I; IN RFB 1.234/2012; Lei 4.320/1964 arts. 62 e 63.
"""
from __future__ import annotations

import collections
import itertools
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "ir_da_nota_nao_retido"
ALIQUOTAS = (0.0024, 0.01, 0.012, 0.015, 0.024, 0.048)
TETO_IR = 0.0505                                        # acima disso a retenção é de INSS
FORTE_MINIMO = 1_000.0                                  # abaixo disso o processo não merece a vez na perícia
IR_MINIMO = 10.0                                        # Lei 9.430/1996, art. 67: até aqui a retenção é dispensada
_TIT = re.compile(r"liquida|\bNL\b|nota fiscal|\bNF|DANFS|fatura", re.I)
_V = C.MOEDA
_NOTAS = re.compile(r"Documentos Comprobat[oó]rios(.*?)Total Documentos Comprobat[oó]rios ?(" + _V + ")", re.I)
_NOTA = re.compile(r"Nota Fiscal(?: de Servi[cç]os?)?(?: Eletr[oô]nica)? ?(\d{1,15})\b.{0,60}?\d{2}/\d{2}/\d{4} ?(" + _V + ")", re.I)
_RETENCAO = re.compile(r"Classifica[cç][aã]o da Reten[cç][aã]o(.*?)Total Reten[cç][aã]o \(-\) ?(?:" + _V + r" )?(" + _V + ")", re.I)
_IR = re.compile(r"\bI\.?R\.?(?:R\.?F\.?)?\b[^\d]{0,25}(?:\d{1,2},\d{1,4} ?%[^\d]{0,12})?(" + _V + ")")
_SIMPLES = re.compile(r"(?<!n[aã]o )\boptante\b(?! ?(?:n[aã]o|pelo simples nacional ?:? ?n[aã]o))", re.I)
_ANULADA = re.compile(r"anula[cç][aã]o|estorno|cancelad", re.I)


def ler_nl(texto: str) -> dict | None:
    """{numero, notas: [(número, valor)], retencoes, total} da Nota de Liquidação impressa; None se ela não fecha a própria conta. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    if not re.search(r"Nota de Liquida[cç][aã]o", t, re.I) or not (d := _NOTAS.search(t)):
        return None
    notas = [(str(int(n)), C.num(v)) for n, v in _NOTA.findall(d[1])]
    if not notas or abs(sum(v for _, v in notas) - C.num(d[2])) > 0.02:
        return None
    ret = []
    if r := _RETENCAO.search(t):
        ret = [v for v in map(C.num, re.findall(_V, r[1])) if v > 0]
        if abs(sum(ret) - C.num(r[2])) > 0.02 or sum(ret) >= C.num(d[2]):          # base de cálculo preenchida, ou coluna partida
            return None
    elif re.search(r"Total Reten", t, re.I):
        return None
    n = re.search(r"\b20\d{2}NL\d{5}\b", t)
    return {"numero": n[0] if n else "", "notas": notas, "retencoes": ret, "total": C.num(d[2]), "anulada": bool(_ANULADA.search(t))}


def ir_da_nota(texto: str, numero: str, valor: float) -> float | None:
    """O IR que a nota `numero`, de `valor`, declara; None se não é essa nota, se é do Simples ou se o IR não é alíquota legal sobre o valor."""
    t = re.sub(r"\s+", " ", texto or "")
    if C.fmt(valor) not in t or not re.search(rf"(?<!\d)0*{numero}(?!\d)", t) or _SIMPLES.search(t):
        return None
    return next((v for v in map(C.num, _IR.findall(t)) if v > 0 and any(abs(v - valor * a) <= 0.02 for a in ALIQUOTAS)), None)


def falta(ir: float, retencoes: list[float], total: float) -> str:
    """'retido', 'outra_aliquota', 'diferente' (há retenção do tamanho de IR, de outro valor) ou 'falta'. Função pura."""
    if any(abs(sum(c) - ir) <= 0.05 for k in (1, 2, 3) for c in itertools.combinations(retencoes[:12], k)):
        return "retido"
    if any(abs(v - total * a) <= 0.05 for v in retencoes for a in ALIQUOTAS):
        return "outra_aliquota"
    return "diferente" if any(v <= TETO_IR * total for v in retencoes) else "falta"


def pela_ob(nl: dict, obs: list[dict]) -> str | None:
    """Grau pela Ordem Bancária da NL: a prova de quanto saiu. None = a OB mostra que o IR foi descontado."""
    pago = [float(o["valor"] or 0) for o in obs if nl["nl"] and o.get("nl") == nl["nl"]]
    if not pago:
        return "fraco"
    if any(abs(v - (nl["total"] - r - nl["ir"])) <= 0.05 for v in (sum(pago), *pago) for r in (0, nl["retido"])):
        return None
    return "forte" if any(abs(v - (nl["total"] - nl["retido"])) <= 0.05 for v in (sum(pago), *pago)) else "medio"


def _do_processo(pasta, man, sel):
    cob, nls, textos = collections.Counter(), {}, []
    for d in sel:
        t = C.ler(pasta, man, d, teto=60_000) or ""
        if nl := ler_nl(t):
            nls.setdefault((nl["numero"], tuple(nl["notas"])), {**nl, "doc": C.numero_doc(d)})
        elif _IR.search(re.sub(r"\s+", " ", t)):
            textos.append((C.numero_doc(d), t))
    cob["nl_lidas"] += len(nls)
    todas = [v for nl in nls.values() for v in nl["retencoes"]]
    out, vistas = [], set()
    for nl in nls.values():
        irs = [next(((doc, v) for doc, t in textos if (v := ir_da_nota(t, n, val))), None) for n, val in nl["notas"]]
        if nl["anulada"] or not all(irs) or (k := tuple(nl["notas"])) in vistas:
            continue
        vistas.add(k)
        cob["nl_com_ir_em_todas_as_notas"] += 1
        ir = round(sum(v for _, v in irs), 2)
        g = "retido" if any(abs(v - ir) <= 0.05 for v in todas) else falta(ir, nl["retencoes"], nl["total"])
        cob[f"ir_{g}"] += 1
        if g == "falta" and ir > IR_MINIMO:
            out.append({"ir": ir, "nl": nl["numero"], "doc": nl["doc"], "total": nl["total"], "retido": round(sum(nl["retencoes"]), 2),
                        "notas": [(n, val, doc, v) for (n, val), (doc, v) in zip(nl["notas"], irs)]})
    return ([{"processo": C.processo(pasta.name), "nls": out}] if out else []), cob


def achado(r: dict, obs: list[dict]) -> dict | None:
    nls = [{**nl, "grau": g} for nl in r["nls"] if (g := pela_ob(nl, obs))]
    if not nls:
        return None
    ordem = ("forte", "medio", "fraco")
    nls.sort(key=lambda n: (ordem.index(n["grau"]), -n["ir"]))
    soma = round(sum(n["ir"] for n in nls), 2)
    saiu = {"forte": "a Ordem Bancária saiu pelo valor sem esse desconto", "medio": "a Ordem Bancária não fecha com a conta", "fraco": "ainda sem Ordem Bancária"}
    return {
        "processo": r["processo"], "grau": "medio" if nls[0]["grau"] == "forte" and soma < FORTE_MINIMO else nls[0]["grau"], "valor_ir": soma, "nls": [n["nl"] for n in nls],
        "prova": f"R$ {C.fmt(soma)} de imposto de renda declarado na nota e não retido: " + " | ".join(
            f"{n['nl'] or 'NL'} ({n['doc']}), R$ {C.fmt(n['total'])}, retenções somam R$ {C.fmt(n['retido'])}; {saiu[n['grau']]}; "
            + ", ".join(f"nota {num} de R$ {C.fmt(val)} declara IR de R$ {C.fmt(v)} ({doc})" for num, val, doc, v in n["notas"][:4]) for n in nls[:4]),
        "porque": ("o IR retido na fonte pelo Estado é receita do Estado (CF, art. 157, I): pagar sem reter é renunciar a ela. Inocentes não excluídas: "
                   "fornecedor imune ou isento que preencheu o campo; recolhimento posterior por outra via. Conferir as retenções da NL no SIAFE"),
        "fonte": "Nota de Liquidação e nota fiscal nos autos (data/sei_arquivo) × Ordem Bancária do SIAFE"}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [r["processo"] for r in brutos]) if brutos else {}
    finally:
        con.close()
    achados = [a for r in brutos if (a := achado(r, obs.get(r["processo"], [])))]
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × compliance.db")
