# -*- coding: utf-8 -*-
"""Município pago na medição que não aparece em NENHUM diário de obra juntado ao processo.

ORIGEM (perícia 26/12/2026): SEHIS × Fab Mix, SEI-490001/001738/2025 — a memória da medição (doc 121250223) paga ruas de
Belford Roxo e Nova Iguaçu; o diário (doc 121250224) só cita ruas de Queimados e do bairro de Benfica.

SINAL: na memória, planilha ou boletim da medição, 3 logradouros DIFERENTES ou mais, cada um com a quantidade medida
(«Rua Luciano Vaena, Vale do Ipê - Belford Roxo 225,00 x 7,00»), num município ausente do texto de todos os diários do
processo — desde que os diários nomeiem algum município. Só o nome da cidade não basta: na 1ª rodada (26/12/2026) ele era
o endereço da empresa ou o aterro do manifesto de resíduos. Diário que não identifica lugar
nenhum não prova ausência: vai para o funil, não para os achados.
Quando medição e diário trazem o mesmo número no título, a comparação é também par a par: na 4ª medição do contrato 024/2025
(SEI-330001/000341/2026) São Gonçalo só aparece no diário do mês seguinte.
  · medio = o diário nomeia outros municípios; · fraco = o único que o diário nomeia é a capital (endereço do órgão ou da empresa).
Não há grau forte: o diário do lugar que falta pode existir e não ter sido juntado.
EXPLICAÇÕES INOCENTES: diário por lote em outro processo; planilha em que a captura só leu a primeira aba.
"""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.padroes.diario_de_obra_copiado import _RE_TIT as _RE_TIT_DIARIO
from compliance_agent.territorio.geo import municipios

ID = "municipio_medido_fora_do_diario"
MIN_RUAS, MIN_DIARIO = 3, 1500
_RE_TIT_MED = re.compile(r"mem[óo]ria|planilha|boletim|c[áa]lculo", re.I)
_RE_TIT_FORA = re.compile(r"nota\s+fiscal|\bNF|certid|contrato|cronograma|guia|folha|atest|publica|nomea|empenho|carta|capa|manifesto|parecer|proposta|or[çc]ament|fotogr", re.I)
_RE_NUMERO = re.compile(r"(\d{1,3})\s*[ªº°a]?\s*med(?:i[çc][ãa]o|\b)|medi[çc][ãa]o\s*(?:n[ºo°]?\.?\s*)?(\d{1,3})\b(?!\s*/)", re.I)
_RE_VARIAS = re.compile(r"\d\s*[ªº°]?\s*(?:e|a|à|,)\s*\d{1,3}\s*[ªº°]?\s*med", re.I)
CAPITAL = "RIO DE JANEIRO"


def _norma(t: str) -> str:
    return re.sub(r"\s+", " ", C.sem_acento(t or "").upper())


@lru_cache(maxsize=1)
def _regex() -> tuple[re.Pattern, re.Pattern]:
    nomes = "|".join(sorted((re.escape(_norma(m["nome"])) for m in municipios()), key=len, reverse=True))
    return (re.compile(rf"\b((?:RUA|R\.|AV\.|AVENIDA|ESTRADA|TRAVESSA|PRACA|RODOVIA|ALAMEDA)\s[^:;]{{3,110}}?)[-–,/(]\s*({nomes})\b"
                       r"(?:\s*-?\s*RJ)?(?:,?\s*(?:CEP:?\s*)?\d{5}-?\d{3})?\)?\s*\d{1,3}(?:\.\d{3})*,\d{2}"),
            re.compile(rf"\b({nomes})\b"))


def lugares_medidos(texto: str) -> Counter:
    """Município → nº de logradouros diferentes com quantidade medida ao lado."""
    return Counter(m for _, m in {(rua.strip(), m) for rua, m in _regex()[0].findall(_norma(texto))})


def lugares_citados(texto: str) -> set[str]:
    return set(_regex()[1].findall(_norma(texto)))


def comparar(medidos: Counter, no_diario: set[str]) -> tuple[list[str], str] | None:
    """(municípios ausentes, grau) ou None. Função pura."""
    if not no_diario:
        return None
    ausentes = sorted(m for m, n in medidos.items() if n >= MIN_RUAS and m not in no_diario and m != CAPITAL)
    return (ausentes, "medio" if no_diario - {CAPITAL} else "fraco") if ausentes else None


def numero(titulo: str) -> str | None:
    """Número da medição no título; dois números diferentes = não se sabe qual."""
    if _RE_VARIAS.search(titulo or ""):
        return None
    n = {str(int(a or b)) for a, b in _RE_NUMERO.findall(titulo or "")}
    return n.pop() if len(n) == 1 else None


def por_numero(medicoes: list[tuple[str, Counter]], diarios: list[tuple[str, set[str]]]) -> list[tuple[str, list[str], str]]:
    """[(nº da medição, municípios ausentes do diário de mesmo número, grau)]. Função pura."""
    med, dia = {}, {}
    for t, c in medicoes:
        if n := numero(t):
            med.setdefault(n, Counter()).update(c)
    for t, c in diarios:
        if n := numero(t):
            dia.setdefault(n, set()).update(c)
    return [(n, *r) for n in sorted(med, key=int) if n in dia and (r := comparar(med[n], dia[n]))]


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_diario_e_medicao": 0, "diario_ilegivel": 0, "diario_sem_lugar": 0, "comparados": 0, "achados": 0}
    achados = []
    for tag, p in idx.items():
        docs = [d for d in p["docs"] if not d.get("alheio")]
        diarios = [d for d in docs if _RE_TIT_DIARIO.search(d["titulo"] or "")]
        medicoes = [d for d in docs if _RE_TIT_MED.search(d["titulo"] or "") and not _RE_TIT_FORA.search(d["titulo"] or "")
                    and d not in diarios]
        if not diarios or not medicoes:
            continue
        funil["com_diario_e_medicao"] += 1
        textos = [C.ler(d) for d in diarios]
        # um diário ilegível basta: o município que falta pode estar nele
        if any(len(t.strip()) < MIN_DIARIO for t in textos):
            funil["diario_ilegivel"] += 1
            continue
        por_diario = [(d["titulo"] or "", lugares_citados(t)) for d, t in zip(diarios, textos)]
        citados = set().union(*(c for _, c in por_diario))
        if not citados:
            funil["diario_sem_lugar"] += 1
            continue
        funil["comparados"] += 1
        medidos, onde, por_medicao = Counter(), {}, []
        for d in medicoes:
            lugares = lugares_medidos(C.ler(d))
            por_medicao.append((d["titulo"] or "", lugares))
            for m, n in lugares.items():
                medidos[m] += n
                onde.setdefault(m, d)
        r = comparar(medidos, citados)
        pares = por_numero(por_medicao, por_diario)
        if not r and not pares:
            continue
        ausentes, grau = r or ([], pares[0][2])
        funil["achados"] += 1
        provas = "; ".join(f"{m.title()}: {medidos[m]} logradouros medidos, doc {onde[m]['i']} ({onde[m]['titulo'][:50]})" for m in ausentes[:6])
        prova = [f"medido e ausente dos {len(diarios)} diário(s) — {provas}"] if ausentes else []
        prova += [f"{n}ª medição paga {', '.join(a).title()} e o diário da {n}ª medição não cita" for n, a, _ in pares]
        achados.append(C.achado(
            C.chave_de_tag(tag), grau,
            prova=f"{'; '.join(prova)}; os diários citam: {', '.join(sorted(citados))[:200].title()}",
            porque=("A medição paga serviço em município que nenhum diário juntado menciona. Pede o diário daquele lugar e a "
                    "vistoria; o documento pode existir e não ter sido juntado."),
            fonte=f"medição × diários de obra ({p['fonte']})", municipios=sorted({*ausentes, *(m for _, a, _ in pares for m in a)})))
    return C.resultado(ID, funil["com_diario_e_medicao"], {"comparados": funil["comparados"]}, achados, funil)
