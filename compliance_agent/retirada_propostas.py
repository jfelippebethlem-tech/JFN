# -*- coding: utf-8 -*-
"""Melhores propostas retiradas em sequência, lidas no «Histórico do Chat» do SIGA (exportado para os autos do pregão).

O sistema escreve cada saída em uma linha: «Proponente X Inabilitado para o(s) Lote(s) N . Justificativa: …». O motivo está na justificativa ou
na fala da empresa e do pregoeiro logo antes. Três motivos contam: `pediu` (a empresa pediu para sair), `calou` (não respondeu, não mandou
documento) e `outro` (reprovada). «Proponente 14», sem nome, é corte antes dos lances e não conta.

Sinal: no mesmo lote, duas empresas pediram para sair, ou uma pediu e outras duas calaram. É FILA DE LEITURA, não indício: em 26/12/2026 disparou em
8 processos, todos lidos; a sequência existia nos 8, e em 4 os autos traziam explicação (dólar, antidumping, produto errado, amostra não enviada).
Não vê desistência mandada por e-mail fora do chat: o PE 002/2024 do IRM, que deu origem à regra, não aparece aqui.
"""
from __future__ import annotations

import re

_EVENTO = re.compile(r"(\d\d/\d\d/\d{4} \d\d:\d\d:\d\d) - (.{3,120}?) ?: (.*?)(?=\d\d/\d\d/\d{4} \d\d:\d\d:\d\d - |$)")
_SAIDA = re.compile(r"Proponente (.{3,130}?)(?: \((\d\d\.\d{3}\.\d{3}/\d{4}- ?\d\d)\))? (?:Desclassificad|Inabilitad)[oa] para o(?:\(s\))? "
                    r"(?:Lote|Item)(?:\(s\)|\(ns\))? ([\d, ]+)(?:\. Justificativa: (.*))?", re.I)
_VENCEDOR = re.compile(r"Declarado Vencedor para o (?:Lote|Item) (\d+): Proponente (.{3,110}?)\.* *$", re.I)
_PEDIU = re.compile(r"\b[aà] pedido\b|conforme pedido|desist[eêi]|decl[ií]n[aoií]|solicitad[oa] via (?:chat|e-?mail)|abr(?:ir|imos|o) m[ãa]o|vamos nos retirar|n[ãa]o temos (?:mais )?interesse|"
                    r"(?:solicit(?:o|a|amos|ou|ar|ando)|pe[çd]\w*|requer(?:o|emos|eu))\b.{0,60}(?:retirad|desclassifica|inabilita|exclus)|"
                    r"n[ãa]o (?:conseguir|conseguimos|poder)\w* (?:mais )?(?:manter|honrar)", re.I)
_CALOU = re.compile(r"inert|n[ãa]o se manifest|n[ãa]o (?:enviou|apresentou|encaminhou|entregou)|aus[êe]ncia (?:de )?(?:manifest|elementos|document|envio)|"
                    r"n[ãa]o envio|n[ãa]o acompanhar|n[ãa]o se encontra online|decurso", re.I)
JANELA = 40                       # falas anteriores à saída em que se procura o motivo


def _nome(n: str) -> str:
    return re.sub(r"\W+", " ", n.upper()).strip()


def _motivo(ev: list[tuple[str, str, str]], i: int, nome: str, justificativa: str) -> str:
    if _PEDIU.search(justificativa):
        return "pediu"
    motivo, k = "calou" if _CALOU.search(justificativa) else "outro", _nome(nome)[:16]
    if justificativa:
        return motivo
    for _, quem, fala in ev[max(0, i - JANELA):i + 4]:
        propria = _nome(quem)[:16] == k
        if quem == "Sistema" or not (propria or k in _nome(fala)):
            continue
        if _PEDIU.search(fala) and not re.search(r"sob pena|caso ", fala, re.I):
            return "pediu"
        if _CALOU.search(fala) and not propria:
            motivo = "calou"
    return motivo


def ler(texto: str) -> dict[int, dict]:
    """{lote: {"saidas": [(quando, empresa, motivo)], "vencedor": nome ou None}} de um histórico de chat."""
    ev = [(m[1], m[2].strip(), m[3].strip()) for m in _EVENTO.finditer(re.sub(r"\s+", " ", texto or ""))]
    lotes: dict[int, dict] = {}
    for i, (quando, quem, fala) in enumerate(ev):
        if quem != "Sistema":
            continue
        if v := _VENCEDOR.search(fala):
            lotes.setdefault(int(v[1]), {"saidas": [], "vencedor": None})["vencedor"] = v[2].strip()
        s = _SAIDA.search(fala)
        if not s or s[1].strip().isdigit():
            continue
        motivo = _motivo(ev, i, s[1], s[4] or "")
        for n in re.findall(r"\d+", s[3]):
            saidas = lotes.setdefault(int(n), {"saidas": [], "vencedor": None})["saidas"]
            if _nome(s[1]) not in {_nome(e) for _, e, _ in saidas}:
                saidas.append((quando, s[1].strip(), motivo))
    return lotes


def em_sequencia(texto: str) -> list[dict]:
    """Os lotes em que as propostas saíram em sequência por vontade ou silêncio de quem as fez."""
    out = []
    for lote, d in sorted(ler(texto).items()):
        por = {m: [e for _, e, x in d["saidas"] if x == m] for m in ("pediu", "calou")}
        if len(por["pediu"]) >= 2 or (por["pediu"] and len(por["pediu"]) + len(por["calou"]) >= 3):
            out.append({"lote": lote, **por, "vencedor": d["vencedor"], "de": d["saidas"][0][0], "ate": d["saidas"][-1][0]})
    return out
