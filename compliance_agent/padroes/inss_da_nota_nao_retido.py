# -*- coding: utf-8 -*-
"""INSS que a nota fiscal manda reter e a liquidação não reteve: o imposto saiu no pagamento à empresa.

ORIGEM (1º/01/2027, mesma leitura de `ir_da_nota_nao_retido`, a partir da perícia de SEI-140001/057889/2025). Quem contrata serviço com cessão de mão de obra
ou empreitada retém 11% e recolhe em nome da prestadora (Lei 8.212/1991, art. 31); sem reter, o Estado responde pela contribuição (Lei 14.133/2021, art. 121, § 2º).

SINAL: NL em que TODAS as notas foram achadas nos autos, ao menos uma com INSS retido declarado, e a soma não está entre as retenções.
  forte = a Ordem Bancária daquela NL é o total menos as retenções listadas, ao centavo, e a soma é de R$ 1.000 ou mais; medio = valor menor, OB que não fecha
  ou prestadora do Simples (só parte delas sofre a retenção); fraco = ainda sem OB.
PROVA DA LEITURA (por código): a NL fecha as próprias somas; o INSS é, ao centavo, 11% de um valor escrito na nota, ou de um múltiplo de 5% dele (a mão de
obra), ou 3,5% do total (empresa na desoneração da folha). Isso separa o INSS da COFINS (3%) e do IR (1,5%) que a extração põe na linha errada
(080002/032065/2025, 080002/012877/2026).
FORA (por código): a BASE de cálculo lida como imposto (330001/001611/2024: «base de cálculo para retenção de INSS: R$ 1.155.554,60», com R$ 127.111,01
retidos); INSS retido em outra NL do processo; retenção que não é nenhum tributo conhecido (pode ser o INSS por outra base: só contada); NL anulada.
MEDIÇÃO (1º/01/2027, 43.273 pastas, 29.724 NL lidas): em 2.247 NL com INSS na nota, 1.911 o retiveram; 69 processos acusados, 50 fortes, R$ 3.580.833,97. Oito
dos maiores são da mesma UG (404400) e da mesma construtora: não é esquecimento de uma nota só.
INOCENTES NÃO EXCLUÍDAS: recolhimento por outra via, retenção compensada em nota seguinte, decisão judicial, serviço fora da regra com o campo preenchido.
IRMÃS: `ir_da_nota_nao_retido`, `iss_declarado_retido_nao_retido`. Norma: Lei 8.212/1991, art. 31; IN RFB 2.110/2022, arts. 110 a 130; Lei 14.133/2021, art. 121.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import ir_da_nota_nao_retido as IR

ID = "inss_da_nota_nao_retido"
_INSS = re.compile(r"(?:Contribui[cç][aã]o Previdenci[aá]ria ?- ?Retida|\bCP Retido|\bI\.?N\.?S\.?S\.?(?: Retido)?(?: ?\(R\$\))?)[^\d%]{0,20}"
                   r"(?:\(? ?\d{1,2}(?:,\d{1,4})? ?% ?\)?[^\d]{0,12})?(" + C.MOEDA + ")", re.I)
_BASE = re.compile(r"base|\bb\.? ?c\b|c[aá]lculo|aproximado", re.I)
# IR, CSLL, COFINS, PIS, as três juntas, as quatro juntas, e ISS de 2% a 5%
OUTROS = (*IR.ALIQUOTAS, 0.0065, 0.03, 0.0465, 0.0585, 0.0945, 0.02, 0.025, 0.035, 0.04, 0.05)


def inss_da_nota(texto: str, numero: str, valor: float) -> tuple[float, bool] | None:
    """(INSS a reter, é do Simples) da nota `numero`, de `valor`; 0 = não declara; None = não é essa nota. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    if C.fmt(valor) not in t or not re.search(rf"(?<!\d)0*{numero}(?!\d)", t):
        return None
    valores = {C.num(v) for v in re.findall(C.MOEDA, t)} | {valor}
    for m in _INSS.finditer(t):
        v = C.num(m[1])
        if not 0 < v <= 0.1101 * valor or _BASE.search(t[max(0, m.start() - 45):m.start()]) or any(abs(v * 0.11 - w) <= 0.02 for w in valores):
            continue
        if abs(v - valor * 0.035) <= 0.02 or any(abs(v - b * p * 0.0055) <= 0.02 for b in valores if b >= v for p in range(1, 21)):
            return v, bool(IR._SIMPLES.search(t))
    return 0.0, False


def falta(inss: float, retencoes: list[float], total: float, notas: list[float]) -> str:
    """'retido', 'diferente' (há retenção que nenhum outro tributo explica) ou 'falta'. Função pura."""
    if IR.falta(inss, retencoes, float("inf")) == "retido":
        return "retido"
    return "falta" if all(any(abs(v - b * a) <= 0.05 for b in (total, *notas) for a in OUTROS) for v in retencoes) else "diferente"


def _do_processo(pasta, man, sel):
    cob, nls, textos = collections.Counter(), {}, []
    for d in sel:
        t = C.ler(pasta, man, d, teto=60_000) or ""
        if nl := IR.ler_nl(t):
            nls.setdefault((nl["numero"], tuple(nl["notas"])), {**nl, "doc": C.numero_doc(d)})
        elif re.search(r"NFS-?e|nota fiscal", t, re.I):
            textos.append((C.numero_doc(d), t))
    cob["nl_lidas"] += len(nls)
    todas = [v for nl in nls.values() for v in nl["retencoes"]]
    out, vistas = [], set()
    for nl in nls.values():
        if nl["anulada"] or (k := tuple(nl["notas"])) in vistas:
            continue
        lidas = [max(((v[0], doc, v[1]) for doc, t in textos if (v := inss_da_nota(t, n, val))), default=None) for n, val in nl["notas"]]
        if not all(lidas):
            continue
        ja = set()                                      # um documento com várias notas repete o mesmo INSS (070002/010583/2026): conta uma vez
        lidas = [(0.0, *x[1:]) if x[:2] in ja else (ja.add(x[:2]), x)[1] for x in lidas]
        if not (inss := round(sum(x[0] for x in lidas), 2)):
            continue
        vistas.add(k)
        cob["nl_com_inss_na_nota"] += 1
        g = "retido" if any(abs(v - inss) <= 0.05 for v in todas) else falta(inss, nl["retencoes"], nl["total"], [v for _, v in nl["notas"]])
        cob[f"inss_{g}"] += 1
        if g == "falta":
            out.append({"ir": inss, "nl": nl["numero"], "doc": nl["doc"], "total": nl["total"], "retido": round(sum(nl["retencoes"]), 2),
                        "simples": any(x[2] for x in lidas), "notas": [(n, val, doc, v) for (n, val), (v, doc, _) in zip(nl["notas"], lidas) if v]})
    return ([{"processo": C.processo(pasta.name), "nls": out}] if out else []), cob


def achado(r: dict, obs: list[dict]) -> dict | None:
    nls = [{**nl, "grau": "medio" if g == "forte" and nl["simples"] else g} for nl in r["nls"] if (g := IR.pela_ob(nl, obs))]
    if not nls:
        return None
    nls.sort(key=lambda n: (("forte", "medio", "fraco").index(n["grau"]), -n["ir"]))
    soma = round(sum(n["ir"] for n in nls), 2)
    saiu = {"forte": "a Ordem Bancária saiu sem esse desconto", "medio": "a conferir na Ordem Bancária e no enquadramento", "fraco": "ainda sem Ordem Bancária"}
    return {
        "processo": r["processo"], "grau": "medio" if nls[0]["grau"] == "forte" and soma < IR.FORTE_MINIMO else nls[0]["grau"], "valor_inss": soma,
        "nls": [n["nl"] for n in nls],
        "prova": f"R$ {C.fmt(soma)} de INSS que a nota manda reter e a liquidação não reteve: " + " | ".join(
            f"{n['nl'] or 'NL'} ({n['doc']}), R$ {C.fmt(n['total'])}, retenções somam R$ {C.fmt(n['retido'])}; {saiu[n['grau']]}; "
            + ", ".join(f"nota {num} de R$ {C.fmt(val)} declara INSS de R$ {C.fmt(v)} ({doc})" for num, val, doc, v in n["notas"][:4]) for n in nls[:4]),
        "porque": ("quem contrata retém 11% da mão de obra e recolhe em nome da prestadora (Lei 8.212/1991, art. 31); sem reter, o Estado responde pela contribuição. "
                   "Inocentes não excluídas: recolhimento por outra via, compensação em nota seguinte, decisão judicial. Pedir a guia de recolhimento da competência"),
        "fonte": "Nota de Liquidação e nota fiscal nos autos (data/sei_arquivo) × Ordem Bancária do SIAFE"}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(IR._TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [r["processo"] for r in brutos]) if brutos else {}
    finally:
        con.close()
    achados = [a for r in brutos if (a := achado(r, obs.get(r["processo"], [])))]
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × compliance.db")
