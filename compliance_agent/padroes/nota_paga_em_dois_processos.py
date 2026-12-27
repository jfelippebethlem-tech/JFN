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

INOCENTES NÃO EXCLUÍDAS: parcelas iguais em prestações diferentes; pagamento devolvido ou estornado e refeito; erro de digitação do
número da nota ou da data. Conferir no extrato da conta específica se houve duas saídas.
Norma: Lei 13.019/2014 arts. 64 e 72, III; Lei 4.320/1964 art. 63.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "nota_paga_em_dois_processos"
MIN_VALOR = 1000.0

_TIT = re.compile(r"presta[çc]|rela[çc]|pagamento|despesa|execu[çc]|planilha|anexo", re.I)
_CONTEXTO = re.compile(r"rela[çc][ãa]o (?:de|dos) pagamentos|presta[çc][ãa]o de contas", re.I)
_CNPJ = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}/\d{4}-?\d{2}(?!\d)")
_NF = re.compile(r"\b(?:NFS?-?e?|Nota Fiscal|DANFE)[ :nNº°.]*0*(\d{1,9})\b", re.I)
_DATA = re.compile(r"\b\d{2}/\d{2}/20\d{2}\b")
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


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ls: dict[tuple, str] = {}
    for d in sel:
        for linha in linhas(C.ler(pasta, man, d)):
            ls.setdefault(linha, C.numero_doc(d))
    return ([{"processo": C.processo(pasta.name), "linhas": ls}] if ls else []), {"com_relacao_legivel": int(bool(ls))}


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
    C.completar_com_ob(achados)
    return C.resultado(ID, len(brutos), cob, achados, "data/sei_arquivo × SIAFE")
