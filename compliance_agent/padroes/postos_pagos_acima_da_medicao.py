# -*- coding: utf-8 -*-
"""Planilha comparativa da Administração, que dá o valor a pagar, conta mais postos de trabalho do que a medição da própria empresa no mesmo processo.

ORIGEM: pedido do dono (B4), postos contratados contra postos cobrados e pagos. SEI-080002/025034/2026 (CEDI Baixada, agosto de 2026, TAC): a medição da empresa soma 87 postos
(140698330) e a planilha da Fundação paga sobre 92 (141492472): 2 de nível médio III e 3 maqueiros a mais, R$ 33.644,20 no mês antes dos descontos.

SINAL: a linha é a mesma nas duas planilhas quando o preço unitário é igual no centavo; são precisos quatro preços iguais. Forte = 3 postos ou mais; medio = 1 ou 2.
FORA (por código): a Administração corrige a medição para menos; remanejamento com a mesma soma; comparativa ou medição refeita depois; medição por unidade, em folhas ou linhas diferentes;
proposta no lugar da medição.
MEDIÇÃO (02/01/2027): 61 processos de cinco empresas de mão de obra, com texto na VM-2 e na VM-3: 13 com comparativa, 1 aceso, aberto e confirmado. Na VM-1, os 1.509 processos da Fundação Saúde
ou com TAC publicado: 91 com comparativa, 2 com medição legível nos mesmos preços (140 postos contra 140 em ambos), 0 aceso. Um falso corrigido antes: SEI-080002/014389/2026, medição de três unidades
na mesma folha. Os outros 15 mil processos da VM-1 não foram medidos.
LIMITES: cala em quase toda comparativa, porque a medição vem em imagem, sem preço ou com o preço repetido. Não compara com o contrato: a quantidade contratada aparece em prosa, por local ou por m².
INOCENTES NÃO EXCLUÍDAS: quadro da medição tirado no fim do mês, depois de demissões; posto vago descontado depois do total. É indício de posto pago sem medição, não de serviço não prestado.
Norma: Lei 4.320/1964 art. 63, §1º, II, e §2º, III; Lei 14.133/2021 art. 149 (a indenização do serviço sem contrato é pelo que foi executado).
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes._planilha_custos import num as _num

ID = "postos_pagos_acima_da_medicao"
MINIMO, MAXIMO = 1_300.0, 40_000.0      # preço mensal de um posto
IGUAIS, FORTE = 4, 3                    # preços iguais, no centavo, nas duas planilhas; postos a mais
_TIT = re.compile(r"planilha|medi[çc]|comparativ|custo|faturamento|anexo", re.I)
_TIT_MEDICAO = re.compile(r"medi[çc][ãa]o|faturamento", re.I)
_TIT_PROPOSTA = re.compile(r"proposta|forma[çc][ãa]o de pre|cota[çc]|pesquisa", re.I)
_MEDIDO = re.compile(r"total\s+faturado|valor\s+(?:a\s+)?fatura(?:do|r)", re.I)
_QUANT = re.compile(r"quant|qtd", re.I)
_V = r"(\d{1,3}(?:\.\d{3})+,\d{2}|\d{3,6},\d{2}|\d{1,3}(?:,\d{3})+\.\d{2}|\d{3,7}\.\d+|\d{4,6})(?![\d%])"
_S = r" ?(?:R\$)? ?(?:R\$)? ?"
_Q = r"(\d{1,3})(?:[.,]0+)?"
_QUT = re.compile(r"(?<![\d.,/])" + _Q + _S + _V + _S + _V)
_UQT = re.compile(r"(?<![\d.,/])" + _V + r"(?: ?R\$)? " + _Q + _S + _V)
_SOBRA = re.compile(r"(?:(?<= )R(?=\$)|[ $\d.,])+$")      # números e cifrões entre o nome da função e a quantidade
_OUTRO = re.compile(_S + _V + _S + _V)


def num(s: str) -> float:
    return _num(s) if re.search(r"[.,]", s) else float(s)       # a planilha exportada escreve «45602»


def _linhas(texto: str) -> list[tuple[str, int, float, bool]]:
    """(função, quantidade, preço, tem outro preço para a mesma quantidade) das linhas em que quantidade × preço = total, nas duas ordens de coluna."""
    if not _QUANT.search(texto):
        return []
    t, out = re.sub(r"[\s|]+", " ", texto), []
    for rx, q_, u_ in ((_QUT, 1, 2), (_UQT, 2, 1)):
        pos = 0
        while m := rx.search(t, pos):
            pos = m.start() + 1
            q, u, total = int(m[q_]), num(m[u_]), num(m[3])
            if not q or not MINIMO <= u <= MAXIMO or abs(q * u - total) > 0.011 * q:
                continue
            o = _OUTRO.match(t, m.end())
            f = re.findall(r"[A-ZÀ-Úa-zà-ú][^$]*", _SOBRA.sub("", t[max(0, m.start() - 70):m.start()]))
            out.append((f[-1].strip()[-50:] if f else "", q, round(u, 2), bool(o) and abs(q * num(o[1]) - num(o[2])) <= 0.011 * q))
            pos = m.end()
    return out


def quadro(texto: str) -> dict[float, tuple[int, str]]:
    """{preço: (quantidade, função)}. Preço em mais de uma linha da folha (duas funções, ou a mesma em duas unidades) sai: não se sabe se soma ou se repete. Função pura."""
    linhas = _linhas(texto)
    vezes = Counter(u for _, _, u, _ in linhas)
    return {u: (q, f) for f, q, u, _ in linhas if vezes[u] == 1}


def comparativa(texto: str) -> bool:
    """A planilha da Administração põe ao lado do preço da empresa o de outras: a mesma quantidade volta com outro preço, em três linhas ou mais."""
    return sum(x[3] for x in _linhas(texto)) >= 3


def confrontar(docs: list[dict]) -> dict | None:
    """docs: [{numero, titulo, texto}]. Última comparativa contra a soma das medições diferentes (medição por unidade não vira falta de posto), nos preços iguais; None se não há o que comparar."""
    comp, med = None, []
    for d in sorted(docs, key=lambda d: d["numero"]):
        if not (q := quadro(d["texto"])):
            continue
        if comparativa(d["texto"]):
            comp = (d, q)
        elif not _TIT_PROPOSTA.search(d["titulo"]) and (_TIT_MEDICAO.search(d["titulo"]) or _MEDIDO.search(d["texto"])) and all(q != x[1] for x in med):
            med.append((d, q))
    if not comp:
        return None
    iguais = {u: (f, q, sum(x[1][u][0] for x in med if u in x[1])) for u, (q, f) in comp[1].items() if any(u in x[1] for x in med)}
    return {"iguais": iguais, "comparativa": comp[0]["numero"], "medicoes": [x[0]["numero"] for x in med]} if len(iguais) >= IGUAIS else None


def julgar(docs: list[dict]) -> dict | None:
    if not (c := confrontar(docs)):
        return None
    pagos, medidos = sum(q for _, q, _ in c["iguais"].values()), sum(m for _, _, m in c["iguais"].values())
    valor = round(sum(u * (q - m) for u, (_, q, m) in c["iguais"].items()), 2)
    if pagos <= medidos or valor <= 0:
        return None
    return {"grau": "forte" if pagos - medidos >= FORTE else "medio", "postos_pagos": pagos, "postos_medidos": medidos, "diferenca": pagos - medidos, "valor": valor,
            "funcoes": [(f, q, m, u) for u, (f, q, m) in c["iguais"].items() if q != m], "comparativa": c["comparativa"], "medicoes": c["medicoes"]}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    lidos = []
    for d in sel:
        if quadro(t := C.ler(pasta, man, d, teto=300_000) or ""):
            numero = re.search(r"(\d{6,})\)?\s*$", str(d.get("titulo") or ""))
            lidos.append({"numero": int(numero[1]) if numero else 0, "titulo": str(d.get("titulo") or ""), "texto": t, "doc": C.numero_doc(d)})
    cob = {"processos_com_tabela_de_postos": int(bool(lidos)), "processos_com_comparativa": int(any(comparativa(d["texto"]) for d in lidos)),
           "processos_com_comparativa_e_medicao": int(bool(confrontar(lidos)))}
    if not (r := julgar(lidos)):
        return [], cob
    doc = {d["numero"]: d["doc"] for d in lidos}
    return [{"processo": C.processo(pasta.name), **r, "comparativa": doc[r["comparativa"]], "medicoes": [doc[n] for n in r["medicoes"]]}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = []
    for b in brutos:
        fs = "; ".join(f"{f}: {q} contra {m}, a R$ {C.fmt(u)}" for f, q, m, u in b["funcoes"][:6])
        achados.append({"processo": b["processo"], "grau": b["grau"], "postos_a_mais": b["diferenca"], "valor_a_mais": b["valor"],
                        "prova": (f"{b['comparativa']}: a planilha da Administração conta {b['postos_pagos']} postos onde a medição da empresa ({', '.join(b['medicoes'])}) soma {b['postos_medidos']}, "
                                  f"nos mesmos preços unitários; {fs}; diferença de R$ {C.fmt(b['valor'])} no mês, antes dos descontos"),
                        "porque": ("o valor a pagar saiu de mais postos do que a própria empresa mediu. Pedir a folha de ponto das funções que divergem. Inocentes não excluídas: quadro da medição tirado no fim do mês, "
                                   "depois de demissões; posto vago descontado depois do total. Indício de posto pago sem medição, não de serviço não prestado"),
                        "fonte": "planilha comparativa da Administração e planilha de medição da empresa, nos autos (SEI)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_comparativa_e_medicao", 0), cob, achados, "data/sei_arquivo × SIAFE")
