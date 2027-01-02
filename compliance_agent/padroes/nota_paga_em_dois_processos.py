# -*- coding: utf-8 -*-
"""A mesma nota fiscal aparece paga, pelo mesmo valor e em datas diferentes, na prestação de contas de dois processos.

ORIGEM (leitura de 27/12/2026, vault casos/ecos-jerj-2026-nota-402-paga-duas-vezes.md): a parceria dos Jogos Escolares presta contas em
um processo por parcela. A NF-e 402, de R$ 139.600,00, está paga em 21/08/2026 no SEI-300001/003616/2026 (dividida por item) e de novo
em 02/10/2026 no SEI-300001/003854/2026 (de uma vez). Cada comissão viu só a sua parcela.

SINAL: na relação de pagamentos, linha com CNPJ, data, número da nota e valor. Soma-se por processo e data; acende quando a soma se
repete, no centavo, em outro processo com outra data.
  · forte = em um dos lados a soma vem de dois ou mais itens de valores diferentes (a nota foi discriminada: é ela inteira);
  · medio = uma linha só dos dois lados: pode ser parcela.
Fica fora: a repetição dentro do mesmo processo (parcelas: CBG, SEI-300001/001837/2025, NF 6966, 2 × R$ 44.000,00 de um plano de
R$ 88.000,00), a mesma data (a mesma relação juntada nos dois autos) e valor abaixo de R$ 1.000,00.

SEGUNDO SINAL (02/01/2027; SEEDUC × Brasil Comércio, contrato 20/2025): a mesma nota, do mesmo credor e valor, entre os «Documentos
Comprobatórios» de duas Notas de Liquidação de processos diferentes, cada uma com a sua OB paga (a nota 1391 na 2025NL13182, SEI-030001/069189/2025,
e na 2025NL13648, SEI-030001/069278/2025). NL anulada, sem OB ou cuja soma de notas não fecha com o total fica fora.

INOCENTES NÃO EXCLUÍDAS: parcelas iguais em prestações diferentes; pagamento devolvido ou estornado e refeito; erro de digitação do
número da nota ou da data. Conferir no extrato da conta específica se houve duas saídas.
Norma: Lei 13.019/2014 arts. 64 e 72, III; Lei 4.320/1964 art. 63.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.ir_da_nota_nao_retido import _ANULADA, _NOTAS

ID = "nota_paga_em_dois_processos"
MIN_VALOR = 1000.0

_TIT = re.compile(r"liquida|\bNL\b|presta[çc]|rela[çc]|pagamento|despesa|execu[çc]|planilha|anexo", re.I)
_CONTEXTO = re.compile(r"rela[çc][ãa]o (?:de|dos) pagamentos|presta[çc][ãa]o de contas", re.I)
_CNPJ = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}/\d{4}-?\d{2}(?!\d)")
_NF = re.compile(r"\b(?:NFS?-?e?|Nota Fiscal|DANFE)[ :nNº°.]*0*(\d{1,9})\b", re.I)
_DATA = re.compile(r"\b\d{2}/\d{2}/20\d{2}\b")
_NL = re.compile(r"\b20\d{2}NL\d{5}\b")
# o SIAFE escreve «9.884» e parte o número longo em «2025000000 00963»
_NOTA = re.compile(r"Nota Fiscal(?: de Servi[cç]os?)?(?: Eletr[oô]nica)? ?(\d{10} \d{1,9}|\d[\d.]*)(?!\d).{0,60}?\d{2}/\d{2}/\d{4} ?(" + C.MOEDA + ")", re.I)
_CREDOR = re.compile(r"\bCredor (\d{14})\b")
_VALOR = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})*,\d{2}(?!\d)")


def linhas(texto: str) -> set[tuple[str, str, str, float]]:
    """(cnpj, nota, data, valor) de cada linha da relação de pagamentos; a linha acaba no CNPJ seguinte."""
    t = re.sub(r"(?:\\n|\s)+", " ", texto or "")
    if not _CONTEXTO.search(t):
        return set()
    marcas, out = list(_CNPJ.finditer(t)), set()
    for i, m in enumerate(marcas):
        fim = min(m.end() + 130, marcas[i + 1].start() if i + 1 < len(marcas) else len(t))
        s = t[m.end():fim]
        nf, data, valor = _NF.search(s), _DATA.search(s), _VALOR.search(s)
        if nf and data and valor:
            out.add((re.sub(r"\D", "", m[0]), nf[1], data[0], C.num(valor[0])))
    return out


def repetidas(por_processo: dict[str, dict[tuple, str]]) -> list[dict]:
    """Notas cuja soma se repete em processos e datas diferentes. `por_processo` = {processo: {linha: documento}}."""
    notas: dict[tuple, dict[tuple, dict]] = {}
    for proc, ls in por_processo.items():
        for (cnpj, nf, data, valor), doc in ls.items():
            g = notas.setdefault((cnpj, nf), {}).setdefault((proc, data), {"itens": [], "doc": doc})
            g["itens"].append(valor)
    out = []
    for (cnpj, nf), grupos in sorted(notas.items()):
        por_soma: dict[float, list] = {}
        for (proc, data), g in grupos.items():
            por_soma.setdefault(round(sum(g["itens"]), 2), []).append((C.data_br(data), data, proc, g))
        for soma, gs in por_soma.items():
            gs = sorted((g for g in gs if g[0]), key=lambda g: (g[0], g[2]))
            if soma < MIN_VALOR or not gs:
                continue
            a = gs[0]
            b = next((g for g in gs if g[1] != a[1] and g[2] != a[2]), None)
            if b:
                out.append({"cnpj": cnpj, "nota": nf, "valor": soma, "pagamentos": [
                    {"processo": g[2], "data": g[1], "doc": g[3]["doc"], "itens": len(g[3]["itens"])} for g in (a, b)],
                    "grau": "forte" if max(len(g[3]["itens"]) for g in (a, b)) >= 2 else "medio"})
    return out


def da_liquidacao(texto: str) -> dict | None:
    """{nl, credor, notas: [(número, valor)], datas} da Nota de Liquidação impressa; None se anulada ou se as notas não somam o total dela."""
    t = re.sub(r"\s+", " ", texto or "")
    nl, credor, d = _NL.search(t), _CREDOR.search(t), _NOTAS.search(t)
    if not (nl and credor and d) or not re.search(r"Nota de Liquida[cç][aã]o", t, re.I) or _ANULADA.search(t):
        return None
    notas = [(str(int(re.sub(r"\D", "", n))), C.num(v)) for n, v in _NOTA.findall(d[1])]
    if not notas or abs(sum(v for _, v in notas) - C.num(d[2])) > 0.02:
        return None
    return {"nl": nl[0], "credor": credor[1], "notas": notas}


def liquidadas_duas_vezes(por_processo: dict[str, list[dict]], obs: dict[str, list[dict]]) -> list[dict]:
    """Notas do mesmo credor, número e valor em duas NL de processos diferentes, cada NL com a sua OB paga. Um item por par de NL."""
    vistas: dict[tuple, dict[str, dict]] = {}
    for proc, nls in por_processo.items():
        pagas = {o["nl"]: o for o in obs.get(proc, []) if o.get("nl")}
        for n in nls:
            if o := pagas.get(n["nl"]):
                for nota, valor in n["notas"]:
                    if valor >= MIN_VALOR:
                        vistas.setdefault((n["credor"], nota, valor), {}).setdefault(
                            n["nl"], {"processo": proc, "nl": n["nl"], "doc": n["doc"], "ob": o["numero_ob"], "data": o["data_emissao"]})
    pares: dict[tuple, dict] = {}
    for (credor, nota, valor), nls in sorted(vistas.items()):
        a, *resto = sorted(nls.values(), key=lambda x: (C.data_br(x["data"]) or "", x["nl"]))
        if b := next((x for x in resto if x["processo"] != a["processo"]), None):
            r = pares.setdefault((credor, a["nl"], b["nl"]), {"cnpj": credor, "notas": [], "valor": 0.0, "pagamentos": [a, b], "grau": "forte"})
            r["notas"].append((nota, valor))
            r["valor"] = round(r["valor"] + valor, 2)
    return list(pares.values())


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ls: dict[tuple, str] = {}
    nls: dict[str, dict] = {}
    for d in sel:
        t = C.ler(pasta, man, d)
        for linha in linhas(t):
            ls.setdefault(linha, C.numero_doc(d))
        if n := da_liquidacao(t):
            nls.setdefault(n["nl"], {**n, "doc": C.numero_doc(d)})
    return ([{"processo": C.processo(pasta.name), "linhas": ls, "nls": list(nls.values())}] if ls or nls else []), {
        "com_relacao_legivel": int(bool(ls)), "com_liquidacao_legivel": int(bool(nls))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    reps = repetidas({b["processo"]: b["linhas"] for b in brutos})
    achados = []
    for r in reps:
        a, b = r["pagamentos"]
        achados.append({
            "processo": b["processo"], "grau": r["grau"], "cnpj_fornecedor": r["cnpj"], "nota": r["nota"],
            "valor_repetido": r["valor"], "outro_processo": a["processo"],
            "prova": (f"nota {r['nota']} do CNPJ {r['cnpj']}, R$ {C.fmt(r['valor'])}: paga em {a['data']} ({a['processo']}, {a['doc']}) "
                      f"e em {b['data']} ({b['processo']}, {b['doc']})"),
            "porque": ("a mesma nota só pode ser paga uma vez; prestações de contas em processos separados escondem a repetição. "
                       "Inocentes não excluídas: parcelas iguais; estorno e novo pagamento; erro de digitação do número ou da data. "
                       "Conferir as duas saídas no extrato da conta e pedir a nota original"),
            "fonte": "relação de pagamentos nos autos (SEI) × OB do SIAFE"})
    con = C.con_ro()
    try:
        com_nl = {b["processo"]: b["nls"] for b in brutos if b["nls"]}
        obs = C.obs_pagas(con, list(com_nl)) if com_nl else {}
    finally:
        con.close()
    for r in liquidadas_duas_vezes(com_nl, obs):
        a, b = r["pagamentos"]
        achados.append({
            "processo": b["processo"], "grau": r["grau"], "cnpj_fornecedor": r["cnpj"], "nota": ", ".join(n for n, _ in r["notas"]),
            "valor_repetido": r["valor"], "outro_processo": a["processo"],
            "prova": (f"{len(r['notas'])} nota(s) do CNPJ {r['cnpj']}, R$ {C.fmt(r['valor'])} no total, liquidadas duas vezes: {a['nl']} ({a['processo']}, {a['doc']}), OB "
                      f"{a['ob']} de {a['data']}, e {b['nl']} ({b['processo']}, {b['doc']}), OB {b['ob']} de {b['data']}: "
                      + ", ".join(f"nota {n}, R$ {C.fmt(v)}" for n, v in r["notas"][:6])),
            "porque": ("a mesma nota está entre os documentos comprobatórios de duas liquidações, e as duas foram pagas. Inocentes não excluídas: nota "
                       "dividida em partes iguais; número digitado errado numa das liquidações; devolução ou glosa posterior. Conferir a soma das notas "
                       "fiscais originais contra a soma das duas liquidações"),
            "fonte": "Nota de Liquidação nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, len(brutos), cob, achados, "data/sei_arquivo × SIAFE")
