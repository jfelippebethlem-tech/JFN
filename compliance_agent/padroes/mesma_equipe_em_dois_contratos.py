# -*- coding: utf-8 -*-
"""A mesma equipe declarada, no mesmo mês, em dois contratos do mesmo órgão pagos por posto.

ORIGEM (caso do vault): DEGASE × K8.COM. O demonstrativo de força de trabalho de janeiro de 2025 do contrato 001/2024 (SEI-030002/000310/2025, 92474244) e o do
004/2024 (SEI-030002/000316/2025, 92476739) trazem 26 trabalhadores com o mesmo CPF; em fevereiro (94483502 × 94498839), 28. Os dois foram pagos por posto, sem desconto.

SINAL: duas listas nominais, em processos diferentes do mesmo órgão, cada uma com UM contrato e UM mês de referência escritos no cabeçalho; contratos diferentes,
mês igual, e 5 CPFs ou mais em comum (e ao menos 20% da lista menor). O grau é sempre `medio`: a repetição é fato da peça; o posto vazio é hipótese.
FORA (por código): lista que cobre a empresa toda (sem contrato no cabeçalho, ou com vários), SEFIP e FGTS, o mesmo contrato pago em vários processos (também quando um
dos cabeçalhos traz o número errado) e listas de meses diferentes.
PRIVACIDADE: o CPF só serve para comparar, em memória. O achado traz contagens; nome e CPF nunca saem daqui.
INOCENTES NÃO EXCLUÍDAS: trabalhador dividido entre os dois contratos por escala ou meia jornada; transferência no meio do mês; lista copiada por engano, com outra equipe
em campo. Pedir folha de ponto por unidade, FGTS por tomador e a memória dos postos cobrados. Indício, não acusação.
Norma: Lei 4.320/1964 arts. 62 e 63; Lei 14.133/2021 arts. 117 e 121; Lei 8.666/1993 arts. 67 e 71.
"""
from __future__ import annotations

import re
from collections import defaultdict

from compliance_agent.padroes import _pagamento_comum as C

ID = "mesma_equipe_em_dois_contratos"
MIN_IGUAIS, MIN_FRACAO = 5, 0.20
_TIT = re.compile(r"for[çc]a de trabalho|rela[çc][ãa]o (?:nominal|de (?:funcion|empregad|colabor|prestador|profission))|lista(?:gem)? de (?:funcion|colabor|empregad|profission)"
                  r"|quadro de (?:funcion|profission)", re.I)
_CONTRATO = re.compile(r"\bcontrato\b\s*(?:seiop|secid|degase|ni)?\s*(?:n\s?[.ºo°]*)?\s*:?\s*(\d{1,4})\s?/\s?(20\d{2})(?!\d)")
_CPF = re.compile(r"(?<![\d.])(\d{3})\.?(\d{3})\.?(\d{3})\s?-?\s?(\d{2})(?![\d])")
_MES_NUM = re.compile(r"(?:periodo|competencia|referencia|mes)\s*(?:de referencia)?\s*:?\s*(\d{2})\s?/\s?(20\d{2})(?!\d)")
_MES_DATAS = re.compile(r"(\d{2})/(\d{2})/(20\d{2})\s*(?:a|ate|-|–)\s*(\d{2})/(\d{2})/(20\d{2})")
_MES_NOME = re.compile(r"\b(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)\s*(?:de|/)?\s*(20\d{2})\b")


def cpf_valido(d: str) -> bool:
    if len(set(d)) == 1:
        return False
    for n in (9, 10):
        r = sum(int(d[i]) * (n + 1 - i) for i in range(n)) * 10 % 11 % 10
        if r != int(d[n]):
            return False
    return True


def ler(texto: str) -> dict | None:
    """{contrato, mes, pessoas} da lista; None quando o cabeçalho não diz um contrato só e um mês só."""
    t = C.norm(texto)
    contratos = {f"{int(n):03d}/{a}" for n, a in _CONTRATO.findall(t)}
    if len(contratos) != 1:
        return None
    pessoas = {d for p in _CPF.findall(t) if cpf_valido(d := "".join(p))}
    if len(pessoas) < MIN_IGUAIS:
        return None
    topo = t[:3000]
    meses = {(int(a), int(m)) for m, a in _MES_NUM.findall(topo)}
    meses |= {(int(a1), int(m1)) for _, m1, a1, _, m2, a2 in _MES_DATAS.findall(topo) if (m1, a1) == (m2, a2)}
    if not meses:
        meses = {(int(a), C.mes_num(m)) for m, a in _MES_NOME.findall(topo)}
        seguidos = sorted(a * 12 + m for a, m in meses)
        if len(seguidos) == 2 and seguidos[1] - seguidos[0] == 1:
            meses = {min(meses)}          # «relação do mês de junho …, 5 de julho»: a referência é o primeiro
    if len(meses) != 1:
        return None
    return {"contrato": contratos.pop(), "mes": meses.pop(), "pessoas": pessoas}


def cruzar(listas: list[dict]) -> list[dict]:
    """[{a, b, iguais}] por par de contratos e mês, com a maior repetição. `listas`: ler() + tag, doc."""
    do_processo, por_mes, melhor = defaultdict(set), defaultdict(list), {}
    for x in listas:
        do_processo[x["tag"]].add(x["contrato"])
        por_mes[x["tag"][:6], x["mes"]].append(x)
    for chave, ls in por_mes.items():
        for i, a in enumerate(ls):
            for b in ls[:i]:
                if a["tag"] == b["tag"] or do_processo[a["tag"]] & do_processo[b["tag"]]:
                    continue
                n = len(a["pessoas"] & b["pessoas"])
                if n < MIN_IGUAIS or n < MIN_FRACAO * min(len(a["pessoas"]), len(b["pessoas"])):
                    continue
                x, y = sorted((a, b), key=lambda z: (-len(z["pessoas"]), z["contrato"]))
                k = (chave, x["contrato"], y["contrato"])
                if k not in melhor or n > melhor[k]["iguais"]:
                    melhor[k] = {"a": x, "b": y, "iguais": n}
    return [melhor[k] for k in sorted(melhor)]


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    listas = [{**r, "tag": pasta.name, "doc": C.numero_doc(d)} for d in sel if (r := ler(C.ler(pasta, man, d, teto=400000)))]
    return listas, {"listas_no_titulo": len(sel), "listas_com_contrato_e_mes": len(listas)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    listas, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = []
    for g in cruzar(listas):
        a, b, (ano, mes) = g["a"], g["b"], g["a"]["mes"]
        achados.append({
            "processo": C.processo(b["tag"]), "outro_processo": C.processo(a["tag"]), "grau": "medio", "pessoas_repetidas": g["iguais"],
            "contratos": [a["contrato"], b["contrato"]], "fato": f"{b['tag'][:6]}|{a['contrato']}|{b['contrato']}|{ano}-{mes:02d}",
            "prova": (f"{mes:02d}/{ano}: a lista do contrato {a['contrato']} ({C.processo(a['tag'])}, {a['doc']}) tem {len(a['pessoas'])} CPFs e a do contrato {b['contrato']} "
                      f"({C.processo(b['tag'])}, {b['doc']}) tem {len(b['pessoas'])}; {g['iguais']} são os mesmos"),
            "porque": ("a mesma pessoa conta como posto em dois contratos no mesmo mês. Inocentes não excluídas: jornada dividida, transferência no meio do mês, lista copiada "
                       "por engano. Pedir folha de ponto por unidade, FGTS por tomador e a memória dos postos cobrados"),
            "fonte": "listas nominais de trabalhadores nos autos (SEI) × OB do SIAFE (piso)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, len({x["tag"] for x in listas}), cob, achados, "data/sei_arquivo × SIAFE")
