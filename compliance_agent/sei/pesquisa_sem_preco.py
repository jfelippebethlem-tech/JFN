# -*- coding: utf-8 -*-
"""Peça de pesquisa de preços que é o print de uma página de ERRO (23/12/2026, dono: «deixar cota pros subjetivismos»).

Caso real: sete processos de saúde de 2023–2024 trazem, como «Pesquisa — Banco de Preços em Saúde», só a tela «:( Ops! Página
não encontrada … 404». A peça não prova preço nenhum. Pode ser zelo (o servidor documentou que o sistema estava fora do ar):
por isso é LACUNA a conferir — se o mapa de preços contou essa fonte —, nunca irregularidade.

Só vale o documento que é INTEIRO a tela de erro (texto curto): pesquisa de 30 páginas com um print de 404 no meio é pesquisa."""
from __future__ import annotations

import re
import unicodedata

REGRA = "R_PESQUISA_SEM_PRECO"
MAX_TELA = 600
_ERRO = re.compile(r"PAGINA NAO ENCONTRADA|PAGE NOT FOUND|HTTP (?:STATUS|ERROR|ERRO) ?-? ?[45]\d\d|ERRO (?:INTERNO DO SERVIDOR|[45]\d\d)\b|"
                   r"INTERNAL SERVER ERROR|ESTA PAGINA NAO ESTA (?:A FUNCIONAR|FUNCIONANDO)|SERVICE UNAVAILABLE|NAO E POSSIVEL ACESSAR ESSE SITE|NAO FOI POSSIVEL ENCONTRAR O ENDERECO")
_PRECO = re.compile(r"R\$ ?\d|\d{1,3}(?:\.\d{3})*,\d{2}\b")
_PESQUISA = re.compile(r"PESQUISA|COTACAO|BANCO DE PRECO|PAINEL DE PRECO|PRECOS? PUBLIC|COMPRASNET|\bBPS\b|\bSIGA\b")
_OUTRO_OBJETO = re.compile(r"SATISFACAO|CADIN|SANC|CEIS|CNEP|IMPEDID|PENALID|PROCESSUAL|CLIMA|OPINIAO")
_FONTE = "Lei 14.133/2021, art. 23, § 1º, e art. 18, § 1º, VI — a estimativa precisa do documento que lhe dá suporte; peça lida por código nos autos"


def _n(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper().split())


def tela_de_erro(texto: str) -> bool:
    t = _n(texto)
    return 0 < len(t) <= MAX_TELA and bool(_ERRO.search(t)) and not _PRECO.search(t)


def sem_preco(documentos: list[tuple[str, str, str]]) -> tuple[list[tuple[str, str]], int]:
    """([(doc_id, título)] das pesquisas que são só a tela de erro, quantas OUTRAS peças de pesquisa trazem preço)."""
    vazias, com = [], 0
    for doc, titulo, texto in documentos:
        t = _n(titulo)
        if not _PESQUISA.search(t) or _OUTRO_OBJETO.search(t):
            continue
        if tela_de_erro(texto):
            vazias.append((doc, " ".join((titulo or "").split())))
        elif _PRECO.search(_n(texto)):
            com += 1
    return vazias, com


def regra(documentos: list[tuple[str, str, str]]) -> list:
    """[ResultadoRegra] para a perícia; vazio quando não há o que apontar."""
    from compliance_agent import pericia_regras as PR
    vazias, com = sem_preco(documentos)
    if not vazias:
        return []
    resto = (f"Há {com} outra(s) peça(s) de pesquisa com preço nos autos: conferir se o mapa contou a fonte sem resultado"
             if com else "Nenhuma outra peça de pesquisa com preço foi lida nos autos: conferir em que se apoia a estimativa")
    return [PR.ResultadoRegra(
        REGRA, ("P1",), PR.PENDENTE, True, False,
        "peça de pesquisa de preços que é só a tela de erro do site — " + " | ".join(f"{t} ({d})" for d, t in vazias[:6])
        + f". {resto}. O print pode apenas documentar que o sistema estava fora do ar: é lacuna, não irregularidade",
        _FONTE, tuple({"doc_id": d, "citacao": ""} for d, _ in vazias))]
