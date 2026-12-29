# -*- coding: utf-8 -*-
"""Quantos alunos e quanto a UERJ paga de cada bolsa ou auxílio de permanência, mês a mês (dono, 29/12/2026).

O SIAFE paga tudo a «credor genérico». O número de alunos está no ofício que abre cada processo: «Encaminhamos as Folhas de Pagamento
referente ao mês de…», peça aberta no SEI, só com totais. Este módulo lê SÓ esse ofício; lista com nome de aluno não é lida nem guardada.
A soma das linhas é conferida com o total escrito no próprio documento; o que não fecha sai marcado, não corrigido."""
from __future__ import annotations

import re

from compliance_agent.bolsas_universidades import _numero

_MESES = {m: i for i, m in enumerate(("JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO",
                                     "NOVEMBRO", "DEZEMBRO"), 1)}
_OFICIO = re.compile(r"Encaminhamos\s+as?\s+Folhas?\s+de\s+Pagamento", re.I)
_MES = re.compile(rf"\b({'|'.join(_MESES)})\s+(?:DE\s+)?(20\d\d)\b", re.I)
_LINHA = re.compile(r"^[ \t]*(?P<rotulo>[^\n]*?\S)\s+(?P<n>\d[\d.]*)\s+alunos?\b\s*(?P<v>R\$\s*[\d.]+,\d{2})", re.I | re.M)
_TOTAL = re.compile(r"Total\s+do\s+Proc\b.*?R\$\s*([\d.]+,\d{2})", re.I | re.S)
_PROGRAMAS = ((r"TRANSPORTE|^AT\b", "Auxílio Transporte"), (r"INF[ÂA]NCIA|CRECHE", "Auxílio Primeira Infância"), (r"ALIMENTA", "Auxílio Alimentação"),
              (r"MATERIAL", "Auxílio Material Didático"), (r"UNIFORME", "Auxílio Uniforme"), (r"PERMAN[ÊE]NCIA", "Bolsa Permanência"))
_SQL = """SELECT DISTINCT ON (d.processo, d.doc_id) d.processo, d.doc_id, t.parametros->>'lateral' FROM public.documentos d
  JOIN public.transformacao t USING (processo, doc_id) WHERE d.processo LIKE '260006/%%' AND NOT d.restrito AND d.titulo ~* '^folha *\\('
   AND t.tipo IN ('ocr', 'texto_nativo') AND t.parametros->>'lateral' IS NOT NULL ORDER BY d.processo, d.doc_id, t.id DESC"""


def _reais(s: str) -> float:
    return float(re.sub(r"[^\d,]", "", s).replace(",", "."))


def _primeiro(regras, texto: str) -> str | None:
    return next((nome for r, nome in regras if re.search(r, texto, re.I)), None)


def ler_oficio(texto: str) -> dict | None:
    """{mes, itens: [{programa, categoria, alunos, valor}], total, confere}; None se a peça não é o ofício dos totais."""
    if not (ini := _OFICIO.search(texto or "")):
        return None
    corpo = texto[ini.start():]
    if not (m := _MES.search(corpo)):
        return None
    geral, itens = _primeiro(_PROGRAMAS, corpo[:corpo.find("seguinte forma")]), []
    for x in _LINHA.finditer(corpo):
        rotulo = re.sub(r"\s+", " ", x["rotulo"]).strip(" –-:")
        if re.match(r"(sub)?total", rotulo, re.I):
            continue
        itens.append({"programa": _primeiro(_PROGRAMAS, rotulo) or geral or "Outros auxílios", "categoria": rotulo,
                      "alunos": int(x["n"].replace(".", "")), "valor": _reais(x["v"])})
    if not itens:
        return None
    total = _reais(t[1]) if (t := _TOTAL.search(corpo)) else None
    soma = round(sum(i["valor"] for i in itens), 2)
    return {"mes": f"{m[2]}-{_MESES[m[1].upper()]:02d}", "itens": itens, "total": total, "soma": soma,
            "confere": None if total is None else abs(soma - total) < 0.01}


def juntar(oficios: list[dict]) -> list[dict]:
    """Uma linha por mês e programa. O mesmo mês em dois processos soma; o mesmo ofício repetido no processo conta uma vez."""
    vistos, out = set(), {}
    for o in oficios:
        chave = (o["processo"], o["mes"], tuple((i["categoria"], i["alunos"], i["valor"]) for i in o["itens"]))
        if chave in vistos:
            continue
        vistos.add(chave)
        for i in o["itens"]:
            r = out.setdefault((o["mes"], i["programa"]), {"mes": o["mes"], "programa": i["programa"], "alunos": 0, "valor": 0.0, "processos": [], "confere": True})
            r["alunos"] += i["alunos"]
            r["valor"] = round(r["valor"] + i["valor"], 2)
            r["confere"] &= o["confere"] is True
            if o["processo"] not in r["processos"]:
                r["processos"].append(o["processo"])
    return [out[k] for k in sorted(out)]


def montar() -> dict:
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.aplicacao.estagios import texto as T
    con = A.conectar()
    try:
        pecas = con.execute(_SQL).fetchall()
    finally:
        con.close()
    oficios, sem_texto = [], 0
    for processo, _doc, lateral in pecas:
        caminho = T.lateral_local(lateral)
        lido = T.ler_lateral(caminho) if caminho else None
        if lido is None:
            sem_texto += 1
        elif o := ler_oficio(T.texto_composto(lido[0])):
            oficios.append({"processo": _numero(processo) or processo, **o})
    return {"linhas": juntar(oficios), "pecas": len(pecas), "oficios": len(oficios), "sem_texto": sem_texto,
            "nao_confere": sorted({o["processo"] for o in oficios if o["confere"] is False}),
            "fonte": "Ofícios da UERJ que encaminham as folhas de pagamento dos auxílios (SEI-RJ, peças abertas)"}
