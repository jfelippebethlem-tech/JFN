# -*- coding: utf-8 -*-
"""Duas cotações do mesmo mapa que diferem pelo MESMO valor em reais, ou pela mesma proporção, item após item.

ORIGEM (leitura de 27/12/2026, vault casos/fserj-manutencao-tres-cotacoes-espelhadas.md): manutenção predial da Fundação Saúde.
VJV, Cayres e DS Rio, pedidas por e-mail em 05/11/2026, estão em 25 termos sem contrato. A DS Rio repete a Cayres com −7,29 nos
engenheiros, +3,27 em oito cargos, −5,27 em quatro, −8,67 em três, +2,02 e −3,24 no plantão. A varredura de 25/12 procurava UM
valor para a planilha inteira e não viu: a diferença muda por bloco.

SINAL, por par de colunas de preço unitário do mesmo mapa (coluna = unitário seguido do total, com a mesma quantidade):
item «repetido» = diferença em reais igual, no centavo, à de outro item de preço diferente.
  · forte = 8 ou mais itens distintos e ao menos 80% repetidos;
  · medio = 6 ou mais itens distintos e ao menos 60% repetidos.
Fica fora: diferença zero (mesma cotação duas vezes é outro padrão), diferença abaixo de 10 centavos, preço em reais redondos em
qualquer dos lados (080002/016107/2026: valor-hora único contra propostas de R$ 120,00 e R$ 160,00; 4ID, 080002/018626/2026) e
planilha de medição de obra (070002/006565/2024: quantidade × preço único parecia diferença fixa).

PROPORÇÃO (27/12/2026, vault casos/fserj-hospitais-2023-quatro-lotes-mais-clean-avelar-espelhadas.md): em 080007/021971/2023 a
proposta da Bravo é a do Instituto Avelar × 1,08 nos oito cargos; em 080007/011116/2023 as três propostas são proporcionais nos 59.
Mesmos graus, contando o item cujo preço bate com o fator, no centavo, e fator afastado de 1. Fica fora o mapa que declara
correção por índice («ATUALIZADO IPCA»), BDI ou desconto: ali o próprio órgão multiplica a coluna. Preço em reais redondos também
(080002/007164/2026: hora médica de valor único × quantidade de horas).

LEITURA (27/12/2026, vault casos/aedha-residencia-inclusiva-cotacao-de-2023-como-nova.md): 25 de 25 itens a +0,10 e −0,83 passaram sem
aviso porque o título era «Material de Limpeza» e o mapa errava os totais de uma coluna. Título ampliado e `unitarios_do_trio`: no
acervo (42.459 documentos), 3 mapas novos, todos dessa entidade.

RETA (31/12/2026, vault casos/fserj-tac-uma-pesquisa-para-16-pagamentos.md): em 080002/022451/2026 (140112172) a Mais Clean é a Tuise
× 0,99964 + R$ 40,33 nos 49 cargos, com erro de 1 centavo. Nem soma fixa (a diferença vai de 34,22 a 38,34) nem proporção veem isso: é a
mesma planilha com uma parcela em reais e um percentual trocados. Mesmos graus, com preços que variem ao menos 1,5 vez entre si.

SÉRIE (31/12/2026): os 219 achados eram 107 mapas; um deles está em 29 processos. O achado diz em quantos processos o mapa está, e
`fato` conta cada mapa uma vez.

FALSOS CORTADOS (31/12/2026, com os textos das três máquinas: 270 achados, 117 fortes): 17 fortes eram
falsos. 16 vinham da mesma pesquisa (080002/001526/2024, ex.: 90066212), que é a composição de custo de um proponente: as três colunas eram
parcela, parcela e total (423,64 + 282,43 = 706,07). O outro é planilha de medição com a palavra só no título (490001/001056/2025, 105927976).
O corte tirou esses 17 e não mudou nenhum dos outros 253.

INOCENTES NÃO EXCLUÍDAS: planilha-modelo comum ou preço unitário já preenchido pelo órgão no anexo (080007/001203/2023), em que só
uma parcela fixa muda por grupo; desconto linear sobre a tabela do termo de referência (laboratórios, 080002/010092/2024); a mesma
empresa em duas datas. Mostra origem comum das planilhas, não quem copiou nem que a contratada soubesse.
Norma: Lei 14.133/2021 arts. 23 e 155, X e XI; Lei 12.529/2011 art. 36, § 3º, I.
"""
from __future__ import annotations

import re
from collections import Counter
from statistics import median

from compliance_agent.padroes import _pagamento_comum as C

ID = "cotacoes_diferenca_fixa"
MIN_COLUNAS = 3
MIN_ITENS = 6
MIN_DIF = 0.10
MAX_RAZAO = 4.0      # cotações do mesmo item não se afastam mais que isso; em planilha de medição a «coluna» é quantidade

_TIT = re.compile(r"planilha|mapa|custo|pesquisa|cota[çc]|or[çc]amentos?\b|material (?:de|m[ée]dico)|medicament|higiene|g[êe]neros", re.I)
_TRIO = re.compile(r"(?<![\d.,/])(\d{1,5}) R[S$] ?(\d[\d.]*,\d{2}) R[S$] ?(\d[\d.]*,\d{2})(?![\d,])")
_CORTE = re.compile(r"(?:(?!R\$)[A-Za-zÀ-ú(]){3,}[^\d]*")
_NUM = re.compile(r"(?<![\d.,/-])(?:\d{1,3}(?:\.\d{3})+,\d{2}|\d{1,3}(?:,\d{3})+\.\d{2}|\d+[.,]\d+)(?![\d.,/-]|\s?%)")
_MEDICAO = re.compile(r"medi[çc][ãa]o|per[ií]odo ?:|acumulad", re.I)
_INDICE = re.compile(r"\bIPCA\b|\bINPC\b|\bIGP-?M\b|\breajust|\bcorrigid|\batualizad[oa]s? (?:pel|monet)|\bBDI\b|\bEMOP\b|\bSINAPI\b"
                     r"|ap[óo]s\s+(?:o\s+)?desconto|diferen[çc]a\s+unit[áa]ria", re.I)
_LABORATORIO = re.compile(r"\blaborat[óo]rio", re.I)
_CNPJ = re.compile(r"(\d{2}\.?\d{3}\.?\d{3})/?(\d{4})-?(\d{2})(?!\d)")


def _num(s: str) -> float:
    """«7.392,60», «7,392.60», «141,20» e «141.2»."""
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rindex(",") > s.rindex(".") else s.replace(",", "")
    return float(s.replace(",", "."))


def unitarios(numeros: list[float]) -> list[float]:
    """Unitários da linha: pares (unitário, total) ligados pela mesma quantidade."""
    melhor: list[float] = []
    for i in range(min(4, len(numeros) - 1)):
        if numeros[i] <= 0 or not 1.5 < (q := numeros[i + 1] / numeros[i]) < 5000:
            continue
        achados, j = [], i
        while j + 1 < len(numeros):
            if numeros[j] > 0 and abs(numeros[j] * q - numeros[j + 1]) <= 0.006 * q + 0.011:
                achados.append(numeros[j])
                j += 2
            else:
                j += 1
        if len(achados) > len(melhor) and max(achados) <= MAX_RAZAO * min(achados):
            melhor = achados
    return melhor


def unitarios_do_trio(parte: str) -> list[float]:
    """Linha «quantidade R$ unitário R$ total» repetida por fornecedor. Aceita um total errado, desde que dois confiram: em
    310001/002250/2025 (124072985) o mapa traz 80 × 16,83 = «183,20» e a linha inteira sumia por causa da coluna errada."""
    trios = [(int(q), _num(u), _num(t)) for q, u, t in _TRIO.findall(parte)]
    if len(trios) < MIN_COLUNAS or len({q for q, _u, _t in trios}) != 1:
        return []
    certos = sum(u > 0 and abs(q * u - t) <= 0.011 for q, u, t in trios)
    us = [u for _q, u, _t in trios]
    return us if certos >= 2 and min(us) > 0 and max(us) <= MAX_RAZAO * min(us) else []


def matriz(texto: str) -> list[list[float]]:
    """Linhas de item com o mesmo número de colunas (o mais frequente): linha com coluna vazia desalinha e sai."""
    linhas = [u for parte in _CORTE.split(re.sub(r"\s+", " ", texto or ""))
              if len(u := max(unitarios([_num(x) for x in _NUM.findall(parte)]), unitarios_do_trio(parte), key=len)) >= MIN_COLUNAS
              and abs(sum(u) - 2 * max(u)) > 0.02]                       # parcela + parcela = total é composição de custo, não três cotações
    if not linhas:
        return []
    n = Counter(map(len, linhas)).most_common(1)[0][0]
    return [u for u in linhas if len(u) == n]


def comparar(linhas: list[list[float]]) -> dict | None:
    """O par de colunas com mais itens de diferença repetida."""
    melhor = None
    for a in range(len(linhas[0]) if linhas else 0):
        for b in range(a + 1, len(linhas[0])):
            pares = {(round(x[a], 2), round(x[b], 2)) for x in linhas}
            pares = {p for p in pares if not (p[0].is_integer() or p[1].is_integer())}
            if len(pares) < MIN_ITENS:
                continue
            difs = Counter(round(y - x, 2) for x, y in pares)
            rep = {d: n for d, n in difs.items() if n >= 2 and abs(d) >= MIN_DIF}
            if melhor is None or sum(rep.values()) > melhor["repetidos"]:
                melhor = {"colunas": (a + 1, b + 1), "itens": len(pares), "repetidos": sum(rep.values()),
                          "diferencas": sorted(rep.items(), key=lambda t: (-t[1], t[0]))}
    return melhor


def proporcional(linhas: list[list[float]]) -> dict | None:
    """O par de colunas com mais itens ligados por um único fator. Preço abaixo de R$ 20,00 não distingue o fator do arredondamento."""
    melhor = None
    for a in range(len(linhas[0]) if linhas else 0):
        for b in range(a + 1, len(linhas[0])):
            pares = sorted({(round(x[a], 2), round(x[b], 2)) for x in linhas
                            if min(x[a], x[b]) >= 20 and not (x[a].is_integer() or x[b].is_integer())}, reverse=True)
            if len(pares) < MIN_ITENS:
                continue
            fator = median(y / x for x, y in pares[:5])
            n = sum(abs(x * fator - y) <= 0.0151 for x, y in pares)
            if abs(fator - 1) >= 0.002 and (melhor is None or n > melhor["repetidos"]):
                melhor = {"colunas": (a + 1, b + 1), "itens": len(pares), "repetidos": n, "fator": fator}
    return melhor


def reta(linhas: list[list[float]]) -> dict | None:
    """O par de colunas em que um preço é o outro × fator + valor em reais, no centavo. Os extremos dão a reta; os demais a conferem."""
    melhor = None
    for a in range(len(linhas[0]) if linhas else 0):
        for b in range(a + 1, len(linhas[0])):
            pares = sorted({(round(x[a], 2), round(x[b], 2)) for x in linhas
                            if min(x[a], x[b]) >= 20 and not (x[a].is_integer() or x[b].is_integer())})
            if len(pares) < 8 or pares[-1][0] < 1.5 * pares[0][0]:
                continue
            for x0, y0 in pares[:3]:
                for x1, y1 in pares[-3:]:
                    if x1 < 1.5 * x0:
                        continue
                    f = (y1 - y0) / (x1 - x0)
                    k = y0 - f * x0
                    n = sum(abs(x * f + k - y) <= 0.0201 for x, y in pares)
                    if f > 0 and abs(k) >= MIN_DIF and (melhor is None or n > melhor["repetidos"]):
                        melhor = {"colunas": (a + 1, b + 1), "itens": len(pares), "repetidos": n, "fator": f, "parcela": k}
    return melhor


def escada(linhas: list[list[float]]) -> dict | None:
    """Menor, meio e maior preço da linha sempre nos mesmos degraus (menor, +5%, +8%), mesmo com a ordem das empresas trocada
    de uma meta para outra (SEI-300002/000486/2025). Só mapa de três propostas: a coluna «menor preço» repete uma delas."""
    trios = sorted({t for x in linhas if len(t := tuple(sorted({round(v, 2) for v in x}))) == 3
                    and t[0] >= 20 and not all(v.is_integer() for v in t)})
    if len(trios) < MIN_ITENS:
        return None
    (a, b), _n = Counter((round(m / x, 3), round(y / x, 3)) for x, m, y in trios).most_common(1)[0]
    if a < 1.01 or b - a < 0.01:
        return None
    n = sum(abs(m / x - a) <= 0.0006 + 0.01 / x and abs(y / x - b) <= 0.0006 + 0.01 / x for x, m, y in trios)
    return {"itens": len(trios), "repetidos": n, "escada": (a, b)}


def tabela_comum(linhas: list[list[float]], coluna: int) -> bool:
    """Outras 3 colunas ou mais também são múltiplos da `coluna`: laboratório cota tabela SUS × multiplicador (080002/026574/2026:
    glicose 1,85 e hemograma 4,11 × 2,683), e a proporção entre as propostas vem da tabela, não de cópia."""
    n = 0
    for c in range(len(linhas[0])):
        pares = [(x[coluna], x[c]) for x in linhas if min(x[coluna], x[c]) >= 5]
        if c == coluna or len(pares) < MIN_ITENS:
            continue
        k = median(y / x for x, y in pares)
        n += sum(abs(x * k - y) <= 0.03 + 0.002 * y for x, y in pares) >= 0.8 * len(pares)
    return n >= 3


def espelhadas(texto: str) -> dict | None:
    """A melhor prova do mapa: diferença fixa em reais ou, se ela não gradua, proporção fixa ou escada. None = nada comparável."""
    if _MEDICAO.search(texto[:1500]):
        return None
    m = matriz(texto)
    r = comparar(m)
    if r and graduar(r["itens"], r["repetidos"]):
        return r
    if _INDICE.search(texto):
        return r
    f = next((f for f in (proporcional(m), escada(m), reta(m)) if f and graduar(f["itens"], f["repetidos"])), r)
    if f and "fator" in f and _LABORATORIO.search(texto) and tabela_comum(m, f["colunas"][0] - 1):
        f["tabela_comum"] = True
    return f


def graduar(itens: int, repetidos: int) -> str | None:
    if itens >= 8 and repetidos >= 0.8 * itens:
        return "forte"
    return "medio" if itens >= MIN_ITENS and repetidos >= 0.6 * itens else None


def grau(r: dict) -> str | None:
    return "fraco" if r.get("tabela_comum") else graduar(r["itens"], r["repetidos"])


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    melhor, mapas = None, 0
    for d in sel:
        t = "" if _MEDICAO.search(str(d.get("titulo") or "")) else C.ler(pasta, man, d)
        if (r := espelhadas(t)) is None:
            continue
        mapas += 1
        if graduar(r["itens"], r["repetidos"]) and (melhor is None or r["repetidos"] > melhor["repetidos"]):
            melhor = {**r, "doc": C.numero_doc(d), "cnpjs": sorted({"".join(m).replace(".", "") for m in _CNPJ.findall(t)})}
    return ([{"processo": C.processo(pasta.name), **melhor}] if melhor else []), {"mapas_comparaveis": mapas}


def marcar_series(achados: list[dict]) -> None:
    """O mesmo mapa (mesma conta entre as colunas e mesmos CNPJ) em vários processos é um indício só: diz onde está e quanto pagou."""
    series: dict[str, list[dict]] = {}
    for a in achados:
        conta = a["prova"].split(": ", 1)[1]
        a["fato"] = conta + "|" + ",".join(sorted({c[:8] for c in a["cnpjs_no_mapa"]}))
        series.setdefault(a["fato"], []).append(a)
    for v in series.values():
        procs = sorted({a["processo"] for a in v})
        if len(procs) < 2:
            continue
        soma = f"{sum(a['valor_pago_ob'] or 0 for a in v):,.2f}".translate(str.maketrans(",.", ".,"))
        for a in v:
            a["mapa_em_processos"] = len(procs)
            a["prova"] += (f"; o mesmo mapa está em {len(procs)} processos, com R$ {soma} em OBs localizadas (o primeiro é {procs[0]}): "
                           "uma só pesquisa usada em vários pagamentos, a analisar uma vez")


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
        if "escada" in b:
            como = ("as três propostas guardam sempre os mesmos degraus sobre a menor (" + " e ".join(
                f"+{100 * (d - 1):.1f}%".replace(".", ",") for d in b["escada"]) + f") em {b['repetidos']} de {b['itens']} itens")
        elif "parcela" in b:
            como = (f"pela mesma conta (× {b['fator']:.5f} e R$ {b['parcela']:+.2f})".replace(".", ",")
                    + f", no centavo, em {b['repetidos']} de {b['itens']} itens")
        elif "fator" in b:
            como = f"pela mesma proporção (× {b['fator']:.4f})".replace(".", ",") + f" em {b['repetidos']} de {b['itens']} itens"
            if b.get("tabela_comum"):
                como += "; as demais cotações também são múltiplos fixos entre si, o que se explica por desconto sobre a tabela SUS"
        else:
            difs = "; ".join(f"R$ {d:+.2f} em {n}".replace(".", ",") for d, n in b["diferencas"][:6])
            como = f"por valor fixo em reais em {b['repetidos']} de {b['itens']} itens ({difs})"
        achados.append({
            "processo": b["processo"], "grau": grau(b), "valor_pago_ob": C.pago(ob),
            "credor": C.credores(ob), "itens": b["itens"], "itens_repetidos": b["repetidos"], "cnpjs_no_mapa": b["cnpjs"],
            "prova": f"mapa de preços {b['doc']}: " + (
                como if "escada" in b else f"as colunas de preço {b['colunas'][0]} e {b['colunas'][1]} diferem {como}"),
            "porque": ("preços formados por empresas independentes não variam pelo mesmo valor nem pela mesma proporção em itens diversos: "
                       "indica planilha de origem comum. Não prova quem copiou. Inocentes não excluídas: planilha-modelo do edital com "
                       "uma parcela fixa por grupo; a mesma empresa em duas datas. Requerer as propostas originais com memória de "
                       "cálculo, o arquivo eletrônico e a comparação sem essas colunas"),
            "fonte": "mapa de preços nos autos (SEI) × OB do SIAFE"})
    marcar_series(achados)
    return C.resultado(ID, len(brutos), cob, achados, "data/sei_arquivo × SIAFE")
