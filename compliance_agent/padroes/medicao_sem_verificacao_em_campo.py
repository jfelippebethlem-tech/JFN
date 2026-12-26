# -*- coding: utf-8 -*-
"""A própria fiscalização escreve que NÃO verificou em campo a medição que atesta.

ORIGEM (perícia 26/12/2026): SEIOP × Construtora Axial, SEI-330001/002077/2025, nota técnica SEI 121765167 — «não houve
tempo hábil para verificação integral em campo de todos os serviços declarados nesta etapa, razão pela qual a análise
realizada se apoia, de forma preponderante, nos documentos, registros e relatórios fotográficos apresentados pela contratada».

SINAL: a frase, no atestado, na nota técnica ou no relatório da medição. Negação ligada à verificação em campo; a frase
que afirma a vistoria («verificados em campo») não casa. Grau forte: é declaração do próprio fiscal, não inferência.
A liquidação exige verificar o direito do credor (Lei 4.320/1964, art. 63); o recebimento cabe ao fiscal (Lei 14.133/2021, art. 140).
EXPLICAÇÕES INOCENTES: vistoria feita depois e juntada (procurar relatório de visita posterior); glosa na medição seguinte.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _aditivos_comum as C

ID = "medicao_sem_verificacao_em_campo"
_RE_TIT = re.compile(r"atest|nota\s+t[ée]cnica|medi[çc][ãa]o|relat[óo]rio", re.I)
_ALVO = r"(?:verifica|confer|vistori|inspe[çc]|fiscaliza)\w*\b"
_CAMPO = r"(?:em\s+campo|in\s+loco|no\s+local|presencia\w*)"
_RE_CONFISSAO = re.compile(
    r"n[ãa]o\s+(?:houve|se\s+disp[ôo]s\s+de|dispusemos\s+de|teve)\s+(?:tempo|prazo)\s+(?:h[áa]bil|suficiente)\s+para\s+"
    r"(?:a\s+|realizar\s+(?:a\s+)?)?" + _ALVO + r"[^.;]{0,60}?" + _CAMPO + r"|"
    r"n[ãa]o\s+(?:foi|foram)\s+(?:poss[íi]vel\s+)?(?:realizad[oa]s?\s+|efetuad[oa]s?\s+)?(?:a\s+)?" + _ALVO + r"(?!\s+(?:diverg|irregular|pend[êe]nc|desconform|falha|n[ãa]o))[^.;]{0,40}?" + _CAMPO, re.I)
_RE_MEDICAO = re.compile(r"medi[çc][ãa]o|medi[çc][õo]es", re.I)
_RE_PERIODO = re.compile(r"(\d{2}/\d{2}/\d{4})\s*(?:a|à|at[ée])\s*(\d{2}/\d{2}/\d{4})")


def confissao(texto: str) -> re.Match | None:
    """Só vale no documento que trata de medição."""
    t = re.sub(r"\s+", " ", texto or "")
    m = _RE_CONFISSAO.search(t)
    return m if m and _RE_MEDICAO.search(t) else None


def _docs(tag: str, p: dict) -> list[dict]:
    """O índice da família não guarda título «Nota Técnica»: a peça vem do manifesto do processo que já tem medição."""
    return C.documentos(tag)[0] if any(_RE_MEDICAO.search(d["titulo"] or "") for d in p["docs"]) else []


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_medicao": 0, "documentos_lidos": 0, "sem_texto": 0, "documentos_com_a_frase": 0}
    achados = []
    for tag, p in idx.items():
        docs = _docs(tag, p)
        if not docs:
            continue
        funil["com_medicao"] += 1
        provas, periodos = [], set()
        for d in docs:
            if d.get("alheio") or not _RE_TIT.search(d["titulo"] or ""):
                continue
            t = C.ler(d)
            if not t.strip():
                funil["sem_texto"] += 1
                continue
            funil["documentos_lidos"] += 1
            m = confissao(t)
            if not m:
                continue
            funil["documentos_com_a_frase"] += 1
            t = re.sub(r"\s+", " ", t)
            periodos |= {" a ".join(x) for x in _RE_PERIODO.findall(t)}
            provas.append(f"doc {d['i']} ({d['titulo'][:60]}) — \"{C.trecho(t, m.start(), m.end(), 60)}\"")
        if provas:
            achados.append(C.achado(
                C.chave_de_tag(tag), "forte", prova="; ".join(provas[:4]), n_docs=len(provas), periodos=sorted(periodos)[:12],
                porque=("A fiscalização declara por escrito que atestou a medição sem conferir em campo. Pede a vistoria posterior, "
                        "a memória de cálculo conferida e a glosa, se houver; não prova sozinho serviço não executado."),
                fonte=f"autos ({p['fonte']})"))
    return C.resultado(ID, funil["com_medicao"], {"sem_texto": funil["sem_texto"]}, achados, funil)
