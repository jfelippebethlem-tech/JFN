# -*- coding: utf-8 -*-
"""A vencedora do pregão foi cotante da pesquisa de preços: o lance dela ficou abaixo, igual ou acima da própria cotação?

ORIGEM (31/12/2026): Jucerja, PE 012/24 (SEI-220005/000692/2024). A vencedora cotou R$ 885.336,08, a média das três cotações deu
R$ 943.475,91 e o lance foi R$ 942.500,00. No SAMU (SEI-080007/007341/2020) o lance repetiu a cotação, R$ 4.237.440,00.

FONTE: «Mapa de Preços do Processo», do SIGA (fornecedor, UF e preço unitário por item), e a tela do pregão (`sessao_siga`).
O mapa não diz a que lote o item pertence: só se compara quando o processo tem UM lote com vencedor e a vencedora cotou TODOS
os itens, com quantidade lida. Fora disso devolve None: não é «abaixo da cotação».

INOCENTES NÃO EXCLUÍDAS: cotação vencida entre a pesquisa e a sessão, dólar ou insumo que subiu, exigência acrescentada no edital
depois da cotação. O fato mostra que a disputa não baixou o preço; não prova sobrepreço nem combinação.
Norma: Lei 14.133/2021, arts. 11, II e III, 23 e 24 (orçamento sigiloso é faculdade do órgão)."""
from __future__ import annotations

import re

from compliance_agent.editais import sessao_siga as SS

IGUAL = 0.005        # até 0,5% de diferença = mesma quantia (arredondamento de unitário)
_RX_MAPA = re.compile(r"Mapa de Pre[çc]os do Processo", re.I)
_RX_ITEM = re.compile(r"FORNECEDOR\s+UF\s+PRE[ÇC]O\s+UNIT[ÁA]RIO\s+MARCA(.*?)\b(?:M[ÉE]DIANA|M[ÉE]DIA|MENOR(?: PRE[ÇC]O)?)\s+([\d.]*\d,\d{2,4})", re.S)
_RX_COTANTE = re.compile(r"^[ \t]*([^\n]*[A-ZÀ-Ü]{2}[^\n]*?)\s+[A-Z]{2}\s+([\d.]*\d,\d{4})(?!\d)", re.M)      # sem UF («---») é preço de outro pregão ou contrato, não cotação
_RX_QTD = re.compile(r"QUANTIDADE\s*:\s*([\d.]*\d(?:,\d+)?)(?!\d)")


def _num(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def mapa(texto: str) -> list[dict] | None:
    """Itens do mapa: {qtd, referencia, cotantes: [(nome, unitário)]}. None = não é o mapa do SIGA."""
    if not _RX_MAPA.search(texto or ""):
        return None
    t = SS.limpo(texto)
    itens, fim = [], 0
    for m in _RX_ITEM.finditer(t):
        qtd = _RX_QTD.findall(t[fim:m.start()])
        fim = m.end()
        itens.append({"qtd": _num(qtd[-1]) if qtd else None, "referencia": _num(m[2]),
                      "cotantes": [(" ".join(n.split()), _num(v)) for n, v in _RX_COTANTE.findall(m[1])]})
    return itens or None


def comparar(quadros: dict[tuple, dict], pecas: list[tuple[str, str, str]]) -> dict | None:
    """`quadros` = saída de `sessao_siga.juntar` com o vencedor anotado; `pecas` = [(doc_id, título, texto)] na ordem dos autos."""
    lotes = {lote for _, lote in quadros if lote is not None}
    # a mensagem solta do sistema gera um quadro vazio, sem o número do pregão: não é outro certame
    cheios = [q for (_, lote), q in quadros.items() if lote is not None and (q["placar"] or q.get("vencedor"))]
    mapas = [(d, x) for d, _, t in pecas if (x := mapa(t))]
    if len(lotes) != 1 or len(cheios) != 1 or not (cheios[0].get("vencedor") or {}).get("lance") or not mapas:
        return None
    q, v, (doc, itens) = cheios[0], cheios[0]["vencedor"], mapas[-1]
    dela = [next((p for n, p in i["cotantes"] if SS._mesmo_nome(n, v["nome"])), None) for i in itens]
    if not all(dela) or not all(i["qtd"] for i in itens):
        return None
    cotou = round(sum(i["qtd"] * p for i, p in zip(itens, dela)), 2)
    dif = v["lance"] / cotou - 1
    return {"doc": doc, "nome": v["nome"], "cotou": cotou, "lance": v["lance"], "razao": round(1 + dif, 4),
            "referencia": round(sum(i["qtd"] * i["referencia"] for i in itens), 2),
            "cotantes": len({SS._chave({"cnpj": "", "nome": n}) for i in itens for n, _ in i["cotantes"]}),
            "licitantes_na_tela": len(q["placar"]),
            "situacao": "igual" if abs(dif) <= IGUAL else "acima" if dif > 0 else "abaixo"}
