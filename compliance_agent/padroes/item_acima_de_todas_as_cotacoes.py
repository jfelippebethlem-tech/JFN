# -*- coding: utf-8 -*-
"""Item cobrado acima de TODAS as cotações da planilha do próprio órgão, encoberto pelo total global «vantajoso».

ORIGEM (leitura de 26/12/2026, vault casos/nutrivita-zilda-arns-formula-infantil-preco.md): alimentação hospitalar da Fundação
Saúde. A fórmula infantil é cobrada a R$ 405,00 o litro contra cotações de R$ 29,04 a R$ 150,00. O total da nota fica 47% abaixo
do estimado, e o setor conclui que «nenhum item é indenizado por valor acima do preço de referência».

SINAL, na planilha comparativa (tem coeficiente de variação e total da nota, do faturado ou do contratado; 1ª coluna = cobrado, demais =
cotações e média; cada coluna = unitário seguido do total, ligados pela mesma quantidade): unitário cobrado > maior das outras.
  · forte = excesso somado de R$ 10.000,00 ou mais na planilha e algum item a 1,5× ou mais da maior cotação;
  · medio = excesso somado de R$ 1.000,00 ou mais.
Linha com menos colunas que as demais sai (sem o cobrado, a 1ª cotação passaria por ele).
Fica fora a tabela só de cotações, sem nota nem contrato (080007/001362/2024: tabela do SUS corrigida pelo IPCA contra duas propostas).

INOCENTES NÃO EXCLUÍDAS: item de especificação superior à cotada; preço global negociado, com compensação em outros itens; coluna
trocada na digitação. Compara com as cotações dos autos, não com o preço de mercado: não prova sobrepreço.
Norma: Lei 14.133/2021 arts. 23 e 149; Decreto estadual 48.816/2023.
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.reporting.intel_base import moeda
from compliance_agent.padroes.cotacoes_diferenca_fixa import _CORTE, _NUM, _num

ID = "item_acima_de_todas_as_cotacoes"
MIN_COLUNAS = 3
FORTE, MEDIO, RAZAO_FORTE = 10_000.0, 1_000.0, 1.5
SOLTO_MAX = 3.0        # acima disso o número solto é total de tabela, não cotação

_TIT = re.compile(r"planilha|mapa|custo|pesquisa|cota[çc]", re.I)
_COMPARA = re.compile(r"coeficiente de varia", re.I)
_QTD = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)\s*(?:R\$)?\s*$")
_COBRADO = re.compile(r"total das? notas?|total faturado|total nf\b|\bNFS?(?:\.:?|:)? ?(?:N[.º°]* ?)?\d|total contratado", re.I)
_PRECO_ANTES = re.compile(r"\d,\d{2}\s*(?:R\$)?\s*$")
MAX_CHARS = 60_000      # acima disso é pacote de propostas e e-mails, não a planilha


def colunas(parte: str) -> tuple[float, list[float]]:
    """(quantidade, unitários) da linha. A quantidade tem de estar escrita logo antes do 1º unitário: na limpeza (080002/024594/2026)
    o órgão multiplicou a cotação pelo TOTAL, e sem essa trava a 1ª cotação passava pelo preço cobrado. Preço logo antes da
    quantidade é o cobrado, e o que vem depois é só cotação (080002/016399/2024): a linha sai. Cotação sem total maior que o cobrado (080002/015639/2024) conta como cotação."""
    achados = list(_NUM.finditer(parte))
    numeros = [_num(m.group()) for m in achados]
    for i in range(min(3, len(numeros) - 1)):
        antes = _QTD.search(parte[max(0, achados[i].start() - 40):achados[i].start()])
        if not antes or numeros[i] <= 0 or (q := _num(antes.group(1))) <= 0:
            continue
        if abs(numeros[i] * q - numeros[i + 1]) > 0.006 * q + 0.011:
            continue
        if _PRECO_ANTES.search(parte[:max(0, achados[i].start() - 40) + antes.start()]):
            return 0.0, []
        us, soltos, meio, j = [], [], [], i
        while j + 1 < len(numeros):
            if numeros[j] > 0 and abs(numeros[j] * q - numeros[j + 1]) <= 0.006 * q + 0.011:
                us.append(numeros[j])
                meio += soltos      # só vale o número solto ENTRE dois pares; depois do último é soma da tabela
                soltos = []
                j += 2
            else:
                soltos.append(numeros[j])
                j += 1
        return q, us + [v for v in meio if us[0] < v <= SOLTO_MAX * us[0]]
    return 0.0, []


def itens_acima(texto: str) -> dict | None:
    """None = não é planilha comparativa legível."""
    texto = re.sub(r"\s+", " ", texto or "")      # o teto é de texto, não de espaço: a planilha de julho (141743587) tem 71 mil caracteres e 28 mil úteis
    if len(texto) > MAX_CHARS or not (_COMPARA.search(texto) and _COBRADO.search(texto)):
        return None
    linhas = [r for parte in _CORTE.split(texto)
              if len((r := colunas(parte))[1]) >= MIN_COLUNAS]
    if not linhas:
        return None
    n = Counter(len(u) for _, u in linhas).most_common(1)[0][0]
    linhas = [r for r in linhas if len(r[1]) == n]
    acima = sorted(((q, u[0], max(u[1:])) for q, u in linhas if u[0] > max(u[1:]) + 0.01), key=lambda r: r[0] * (r[2] - r[1]))
    return {"itens": len(linhas), "acima": acima, "excesso": round(sum(q * (c - m) for q, c, m in acima), 2)}


def graduar(r: dict) -> str | None:
    if r["excesso"] >= FORTE and any(c >= RAZAO_FORTE * m for _, c, m in r["acima"]):
        return "forte"
    return "medio" if r["excesso"] >= MEDIO else None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    melhor, mapas = None, 0
    for d in sel:
        if (r := itens_acima(C.ler(pasta, man, d))) is None:
            continue
        mapas += 1
        if graduar(r) and (melhor is None or r["excesso"] > melhor["excesso"]):
            melhor = {**r, "doc": C.numero_doc(d)}
    return ([{"processo": C.processo(pasta.name), **melhor}] if melhor else []), {"planilhas_comparaveis": mapas}


def _rs(v: float) -> str:
    return f"R$ {moeda(v)}"


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos])
    finally:
        con.close()
    achados, cob["sem_ob"] = [], 0
    for b in brutos:
        ob = obs.get(b["processo"], [])
        cob["sem_ob"] += not ob
        maiores = "; ".join(f"{_rs(c)} contra {_rs(m)}" for _, c, m in b["acima"][:4])
        achados.append({
            "processo": b["processo"], "grau": graduar(b), "valor_pago_ob": C.pago(ob), "credor": C.credores(ob),
            "itens": b["itens"], "itens_acima": len(b["acima"]), "excesso_sobre_maior_cotacao": b["excesso"],
            "prova": (f"planilha comparativa {b['doc']}: {len(b['acima'])} de {b['itens']} itens com unitário cobrado acima de todas as "
                      f"cotações do órgão ({maiores}); excesso somado de {_rs(b['excesso'])}"),
            "porque": ("total global abaixo do estimado não mostra vantagem quando itens isolados passam de todas as cotações. Compara com "
                       "as cotações dos autos, não com o mercado: não prova sobrepreço. Inocentes não excluídas: especificação superior "
                       "à cotada; compensação em outros itens; coluna trocada. Requerer a origem do preço unitário, a especificação "
                       "fornecida e a justificativa item a item"),
            "fonte": "planilha comparativa do setor de preços (SEI) × OB do SIAFE"})
    return C.resultado(ID, len(brutos), cob, achados, "data/sei_arquivo × SIAFE")
