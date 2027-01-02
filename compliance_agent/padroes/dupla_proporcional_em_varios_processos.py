# -*- coding: utf-8 -*-
"""A mesma dupla de empresas cota com diferença percentual fixa em vários processos ao longo do tempo.

ORIGEM (dono, 31/12/2026, item B2: «percentual que se repete no tempo»). `cotacoes_diferenca_fixa` olha um mapa por vez e não diz de quem é cada coluna.
Em 2023, na Fundação Saúde, o preço do Instituto Avelar é o do IDESI × 1,19128 nos postos de SEI-080007/015787/2023 (60155505) e de
SEI-080007/015879/2023 (60500988), e × 1,083 em SEI-080007/022707/2023 (66076216): empresas independentes não erram pelo mesmo tanto três vezes.

PROVA 1, planilha de custos × mapa do SIGA. A planilha não diz de quem é a coluna; o mapa diz o total de cada fornecedor. A dupla é a que tem, no SIGA, a
mesma razão que as colunas da planilha (diferença de até 3 em 100 mil) e aparece nomeada na planilha. Dois documentos, a mesma conta.
  · certame provado = planilha com 3 ou mais preços unitários distintos, ao menos metade deles pelo mesmo fator, e o total do SIGA da dupla com esse fator;
    ou só o total do SIGA, quando repete o fator já provado da mesma dupla em outro certame;
  · forte = 3 ou mais certames, ou o mesmo fator em 2; medio = 2 certames com fatores diferentes.
  Planilha que repete os preços de outro processo é o mesmo certame (SEI-080002/009949/2025 usa as cotações de SEI-080007/015879/2023): conta um, e o
  processo que a usa também recebe o aviso.
PROVA 2, só o mapa do SIGA (02/01/2027). A mesma razão entre os totais da dupla, no centavo, com preços diferentes e em 2 processos ou mais. Só a partir de cerca
de R$ 46 mil o centavo distingue. forte = 3 ou mais totais e percentual redondo (× 1,07, × 1,25); medio = 3 ou mais com outro fator, ou 2 com percentual redondo. Processos do mesmo órgão com a pesquisa aberta em até 45 dias são lotes de uma pesquisa só, e o
achado diz isso e em quantos dos totais da dupla a razão aparece.
FORA: preço único × quantidade (plantões, horas), que dá razão fixa entre quaisquer duas; preço de contrato, ordem de compra, estimativa ou ata usado como
referência; planilha ou mapa com correção por índice, BDI ou desconto; remédio (CMED) e exame (SUS), de preço regulado; planilha de medição.
INOCENTES NÃO EXCLUÍDAS: planilha-modelo comum em que só muda uma taxa; grupo econômico declarado; cotação pedida só para compor o mapa; as mesmas duas cotações
corrigidas pelo mesmo câmbio, que são um fato só (SEI-270006/001060/2024 repete em reais os euros de SEI-270042/001941/2022); revenda de um mesmo fabricante com margem fixa. Não prova quem copiou nem que o órgão ou a contratada soubessem.
MEDIÇÃO: 02/01/2027, 16.594 pastas da VM-1, 265 processos com mapa ou planilha. Só com a prova 1: 0 achados. Com a prova 2: 11 (9 fortes, 2 médios), de 2 duplas,
ambas conferidas no original: SEI-270042/000192/2021 e mais 8 lotes (× 1,25, preços que o órgão desconsiderou) e SEI-270006/001060/2024 com SEI-270042/001941/2022
(× 1,07). Duas duplas não dão taxa de acerto. O caso de origem não está em sei_arquivo da VM-1: a prova 1 só foi conferida em teste.
IRMÃS: `cotacoes_diferenca_fixa` (um mapa), `propostas_gemeas` (as propostas), `concorrentes_mesma_autoria`.
Norma: Lei 14.133/2021 arts. 23 e 155, X e XI; Lei 12.529/2011 art. 36, §3º, I, d; Código Penal art. 337-F.
"""
from __future__ import annotations

import collections
import itertools
import math
import re
from datetime import date

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import cotacoes_diferenca_fixa as D

ID = "dupla_proporcional_em_varios_processos"
MIN_ITENS, MIN_PARTE = 3, .5
TOLERANCIA = 3e-5
_TIT = re.compile(r"mapa|planilha|pesquisa|comparativ|quadro|siga", re.I)
_CABECA = re.compile(r"PRE[ÇC]O UNIT[ÁA]RIO ?\n ?MARCA")
_FIM = re.compile(r"\n ?(?:MINIMO|MEDIA|MEDIANA|MAXIMO)\b")
_REGISTRO = re.compile(r"\n((?:[^\n]*\n){1,4}?) ?(?:[A-Z]{2}|---) ?\n ?(\d[\d.]*,\d{4})\b")
_NAO_NOME = re.compile(r"\d,\d{4}|n[ãa]o se aplica", re.I)
_REFERENCIA = re.compile(r"\b(?:ORDEM DE COMPRA|ESTIMAD[OA]|EMPENHO|PROCESSO|CONTRATO|PREGAO|ATA|PNCP|UASG|PAINEL|BANCO DE PRECO|TERMO|APOSTILAMENTO|PLANILHA|CUSTO|PE|SINAPI|EMOP|TABELA|COTACAO|SITE)\b")
_TIPO = re.compile(r"\b(?:LTDA|ME|EPP|EIRELI|S A|SA)\b")
_COMUM = {"INSTITUTO", "INSTITUTO DE", "INSTITUTO DO", "ASSOCIACAO", "ASSOCIACAO DE", "CENTRO", "CENTRO DE", "GRUPO", "EMPRESA", "SERVICOS", "COMERCIAL", "FUNDACAO",
          "LABORATORIO", "LABORATORIO DE", "CLINICA", "CLINICA DE", "HOSPITAL", "CONSORCIO", "SOCIEDADE", "COOPERATIVA", "COOPERATIVA DE", "TECNOLOGIA", "SAUDE"}
_CNPJ_JUNTO = re.compile(r"CNPJ (\d{2}) (\d{3}) (\d{3}) \d{4}")


_DESCONSIDERADO = re.compile(r" DESCONSIDERADO$")
_FAMILIA = re.compile(r"FAM[ÍI]LIA ?:\s*([^\n]+)")
_REGULADO = re.compile(r"MEDICAMENT|LABORAT|EXAME", re.I)                                # preço de tabela pública (CMED, SUS): a razão vem da tabela
_PERIODO = re.compile(r"PER[ÍI]ODO DE:\s*(\d{2}/\d{2}/\d{4})")
MESMA_PESQUISA_DIAS = 45
RELATIVA_MAX, MIN_QUANTIDADE = 3e-6, 5000


def _nz(s: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", C.norm(s).upper()).split())


def _br(v: float) -> str:
    return f"{v:,.2f}".translate(str.maketrans(",.", ".,"))


def totais_siga(texto: str) -> list[dict[str, float]]:
    """[{fornecedor: preço}] de cada item do mapa do SIGA. Só empresa: contrato, pregão e tabela usados como referência saem, e remédio e exame também."""
    t = re.sub(r" +", " ", re.sub(r"[\xa0\t\uf000-\uf8ff]", " ", texto or ""))
    out = []
    blocos = _CABECA.split(t)
    for antes, bloco in zip(blocos, blocos[1:]):
        if (familia := _FAMILIA.findall(antes)) and _REGULADO.search(familia[-1]):
            continue
        it = {}
        for m in _REGISTRO.finditer("\n" + re.sub(r"\n(?: ?\n)+", "\n", _FIM.split(bloco)[0])):
            nome = _nz(" ".join(x for x in m[1].split("\n") if not _NAO_NOME.search(x)))
            if nome and not _REFERENCIA.search(nome) and (v := C.num(m[2])) >= 100:
                it[nome] = v
        if len(it) > 1:
            out.append(it)
    return out


def fator(pares: set[tuple[float, float]]) -> tuple[float, int] | None:
    """(fator, nº de preços que ele explica): o que liga mais preços, no centavo."""
    s, melhor = sorted(pares, reverse=True), None
    for x, y in s[:12]:
        certos = [p for p in s if abs(p[0] * y / x - p[1]) <= .0151 + .0101 * p[0] / x]
        if melhor is None or len(certos) > len(melhor):
            melhor = certos
    if not melhor:
        return None
    f = sum(y for _, y in melhor) / sum(x for x, _ in melhor)
    return (f, len(melhor)) if abs(f - 1) > .002 else None


def proporcoes(texto: str) -> list[dict]:
    """[{fator ≥ 1, n, itens, precos}] de cada par de colunas da planilha com proporção fixa."""
    if D._MEDICAO.search(texto[:1500]) or D._INDICE.search(texto):
        return []
    linhas, out = D.matriz(texto), []
    for a, b in itertools.combinations(range(len(linhas[0]) if linhas else 0), 2):
        pares = {(round(x[a], 2), round(x[b], 2)) for x in linhas if min(x[a], x[b]) >= 20 and not (x[a].is_integer() or x[b].is_integer())}
        if len(pares) < MIN_ITENS or not (r := fator(pares)) or r[1] < max(MIN_ITENS, MIN_PARTE * len(pares)):
            continue
        if D._LABORATORIO.search(texto) and D.tabela_comum(linhas, a):
            continue
        out.append({"fator": max(r[0], 1 / r[0]), "n": r[1], "itens": len(pares), "precos": sorted({min(p) for p in pares})})
    return out


def _raiz(nome: str, texto: str) -> str:
    """Raiz do CNPJ escrito logo depois do nome na planilha (ou no próprio nome, no SIGA)."""
    if m := _CNPJ_JUNTO.search(nome):
        return "".join(m.groups())
    palavras = _TIPO.split(nome)[0].split()
    for n, folga in ((4, 110), (2, 60), (1, 60)):                                       # do nome inteiro à marca: a razão social muda, a marca fica
        inicio = " ".join(palavras[:n])
        if len(inicio) < 5 or inicio in _COMUM:
            continue
        achadas = {"".join(m.groups()) for m in re.finditer(rf"\b{re.escape(inicio)}\b(?:(?!CNPJ)[A-Z ]){{0,{folga}}}?" + _CNPJ_JUNTO.pattern, texto)}
        if achadas:
            return achadas.pop() if len(achadas) == 1 else ""
    return ""


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    unit, siga, textos, corrigido = [], [], [], False
    for d in sel:
        t = C.ler(pasta, man, d) or ""
        if not re.search(r"\d,\d{2}", t):
            continue
        num = C.numero_doc(d)
        mapas = totais_siga(t)
        corrigido = corrigido or bool(D._INDICE.search(t) and (mapas or D.matriz(t)))
        inicio = C.data_br(m[1]) if mapas and (m := _PERIODO.search(t)) else None
        siga += [{"doc": num, "inicio": inicio, "fora": sorted(_DESCONSIDERADO.sub("", n) for n in it if _DESCONSIDERADO.search(n)),
                  "precos": {_DESCONSIDERADO.sub("", n): v for n, v in it.items()}} for it in mapas]
        ps = proporcoes(t)
        if ps or mapas:
            textos.append(_nz(t))
        cnpjs = sorted({"".join(m.groups()) for m in _CNPJ_JUNTO.finditer(textos[-1])}) if ps else []
        unit += [{"doc": num, "cnpjs": cnpjs, **p} for p in ps]
    if not (unit or siga):
        return [], {}
    nomes = {n: _raiz(n, " ".join(textos)) for it in siga for n in it["precos"]}
    return [{"processo": C.processo(pasta.name), "unit": unit, "siga": siga, "nomes": nomes, "corrigido": corrigido}], {"processos_com_mapa": 1, "planilhas_com_proporcao": len({u["doc"] for u in unit})}


def _perto(f: float, g: float) -> bool:
    return abs(f / g - 1) <= TOLERANCIA


def _no_centavo(t: dict, u: dict) -> bool:
    """A mesma razão entre os dois totais, com folga só do arredondamento (meio centavo por mês, doze meses)."""
    folga = .07 * (1 / t["valores"][0] + 1 / u["valores"][0])
    return folga <= RELATIVA_MAX and abs(t["fator"] / u["fator"] - 1) <= folga and t["alto"] == u["alto"]


def _redondo(f: float) -> bool:
    """Percentual inteiro ou meio: × 1,07, × 1,25, × 1,025."""
    return abs(f * 200 - round(f * 200)) <= 200 * f * RELATIVA_MAX


def _preco_unico(ts: list[dict]) -> bool:
    """Os totais são um preço só × quantidades pequenas (plantões, horas): a razão entre as empresas é fixa por aritmética."""
    baixos = [round(t["valores"][0] * 100) for t in ts]
    return min(baixos) / math.gcd(*baixos) <= MIN_QUANTIDADE


def so_totais(ts: list[dict]) -> list[dict]:
    """O maior grupo de totais do SIGA, de preços diferentes e em 2 processos ou mais, com a mesma razão no centavo."""
    melhor: list[dict] = []
    ts = [t for t in ts if not t["corrigido"]]                  # o próprio órgão multiplicou a coluna por um índice
    for t in ts:
        g = [u for u in ts if _no_centavo(t, u)]
        if len({u["valores"] for u in g}) > len({u["valores"] for u in melhor}):
            melhor = g
    unicos = {t["valores"]: t for t in reversed(melhor)}
    if len(unicos) == 2 and not _redondo(melhor[0]["fator"]):    # duas cotações corrigidas pelo mesmo câmbio guardam a razão sem que uma saia da outra
        return []
    return melhor if len(unicos) > 1 and len({t["processo"] for t in unicos.values()}) > 1 and not _preco_unico(list(unicos.values())) else []


def _pesquisas(ts: list[dict]) -> int:
    """Quantas pesquisas: processos do mesmo órgão abertos com até 45 dias de diferença são lotes de uma só."""
    n, ult = 0, {}
    for t in sorted(ts, key=lambda t: (t["processo"][:10], t["inicio"] or date.min)):
        orgao, dia = t["processo"][:10], t["inicio"]
        n += not (orgao in ult and dia and ult[orgao] and (dia - ult[orgao]).days <= MESMA_PESQUISA_DIAS)
        ult[orgao] = dia
    return n


def _certames(eventos: list[dict]) -> list[list[dict]]:
    """Junta o que é a mesma pesquisa: o mesmo processo, os mesmos preços unitários ou os mesmos totais."""
    grupos: list[list[dict]] = []
    for e in eventos:
        iguais = [g for g in grupos if any(x["processo"] == e["processo"] or len(x["precos"] & e["precos"]) >= 2 or x["totais"] & e["totais"] for x in g)]
        grupos = [g for g in grupos if g not in iguais] + [[e, *(x for g in iguais for x in g)]]
    return grupos


def consolidar(brutos: list[dict]) -> list[dict]:
    votos: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for b in brutos:
        for n, r in b["nomes"].items():
            votos[n][r] += bool(r)
    raiz = {n: (v.most_common(1)[0][0] or n) if v else n for n, v in votos.items()}
    dito = {raiz[n]: re.sub(r" CNPJ .*", "", n) for n in sorted(raiz, key=len)}
    totais: dict[tuple, list[dict]] = collections.defaultdict(list)
    for b in brutos:
        for s in b["siga"]:
            for x, y in itertools.combinations(sorted(s["precos"]), 2):
                k = tuple(sorted((raiz[x], raiz[y])))
                f = s["precos"][x] / s["precos"][y]
                if k[0] != k[1] and abs(f - 1) > .002:
                    alto, baixo = (x, y) if f > 1 else (y, x)
                    totais[k].append({"processo": b["processo"], "doc": s["doc"], "fator": max(f, 1 / f), "alto": raiz[alto], "baixo": raiz[baixo],
                                      "valores": (s["precos"][baixo], s["precos"][alto]), "inicio": s["inicio"], "corrigido": b["corrigido"], "fora": {x, y} & set(s["fora"])})
    achados: dict[str, dict] = {}
    unit = [(b["processo"], u) for b in brutos for u in b["unit"]]
    # o mapa do próprio processo diz de quem são as colunas; só na falta dele vale o de outro processo com os dois CNPJ na planilha
    do_mapa = {(p, u["doc"], u["fator"]) for p, u in unit if any(t["processo"] == p and _perto(t["fator"], u["fator"]) for ts in totais.values() for t in ts)}
    for dupla, ts in totais.items():
        eventos = []
        for p, u in unit:
            iguais = [t for t in ts if _perto(t["fator"], u["fator"])]
            if iguais and (any(t["processo"] == p for t in iguais) or (
                    (p, u["doc"], u["fator"]) not in do_mapa and set(dupla) <= set(u["cnpjs"]))):
                t = next((t for t in iguais if t["processo"] == p), iguais[0])
                eventos.append({"processo": p, "doc": u["doc"], "fator": u["fator"], "n": u["n"], "itens": u["itens"], "alto": t["alto"], "baixo": t["baixo"],
                                "precos": set(u["precos"]), "totais": {t["valores"]} if t["processo"] == p else set()})
        provados = {e["processo"] for e in eventos}
        fatores = [e["fator"] for e in eventos]
        eventos += [{"processo": t["processo"], "doc": t["doc"], "fator": t["fator"], "n": 0, "itens": 0, "alto": t["alto"], "baixo": t["baixo"], "precos": set(),
                     "totais": {t["valores"]}} for t in ts if t["processo"] not in provados and any(_perto(t["fator"], f) for f in fatores)]
        certames = _certames(eventos)
        if len(certames) >= 2:
            n = len(certames)
            mesmo = any(_perto(x["fator"], y["fator"]) for g, h in itertools.combinations(certames, 2) for x in g for y in h)
            grau, onde = "forte" if mesmo or n >= 3 else "medio", f"em {n} pesquisas de preços"
        elif so := so_totais(ts):
            eventos = [{**t, "n": 0, "itens": 0, "totais": {t["valores"]}} for t in so]
            n, procs = _pesquisas(so), len({t["processo"] for t in so})
            grau = "forte" if len({t["valores"] for t in so}) >= 3 and _redondo(so[0]["fator"]) else "medio"
            onde = (f"em uma pesquisa dividida em {procs} processos" if n == 1 else f"em {n} pesquisas de preços") + (
                f", nos {len({t['valores'] for t in so})} de {len({t['valores'] for t in ts})} totais em que as duas aparecem")
        else:
            continue
        fora = any(t["fora"] for t in ts if t["processo"] in {e["processo"] for e in eventos})
        # uma linha por processo, a de mais preços; primeiro os que têm a planilha
        melhor = {}
        for e in sorted(eventos, key=lambda e: e["n"]):
            melhor[e["processo"]] = e
        ordem = sorted(melhor.values(), key=lambda e: (e["processo"][-4:], e["processo"]))
        for e in ordem:
            p = e["processo"]
            linhas = [e, *(x for x in ordem if x is not e)]
            a = {"processo": p, "grau": grau, "certames": n, "dupla": [dito[x] for x in dupla], "fato": "|".join(dupla), "fator": round(e["fator"], 5),
                 "processos_da_dupla": [x["processo"] for x in ordem], "docs": [x["doc"] for x in linhas][:12],
                 "prova": f"{dito[dupla[0]]} e {dito[dupla[1]]} cotam com diferença percentual fixa {onde}: " + "; ".join(
                     f"{x['processo']}, {x['doc']}: a proposta de {dito[x['alto']]} é a de {dito[x['baixo']]} × " + f"{x['fator']:.5f}".replace(".", ",")
                     + (f" em {x['n']} de {x['itens']} preços unitários" if x["n"] else " no total do mapa do SIGA (R$ " + " e R$ ".join(_br(v) for v in sorted(*x["totais"])) + ")")
                     for x in linhas[:5]) + (f"; e mais {len(linhas) - 5} processo(s)" if len(linhas) > 5 else "") + ("; o órgão desconsiderou o preço de ao menos uma delas" if fora else ""),
                 "porque": ("preços formados em separado variam de item para item; a mesma dupla com percentual fixo em pesquisas diferentes indica que uma planilha sai da outra, "
                            "e a cotação deixa de provar o preço de mercado. Não prova quem copiou nem que o órgão ou a contratada soubessem. Inocentes não excluídas: planilha-modelo "
                            "comum em que só muda uma taxa; grupo econômico declarado; as duas cotações corrigidas depois pelo mesmo câmbio ou índice. Requerer as planilhas eletrônicas originais, os e-mails de envio e a memória de cálculo"),
                 "fonte": "mapa do SIGA × planilha de custos nos autos (data/sei_arquivo)"}
            velho = achados.get(p)
            if velho is None or (a["grau"] == "forte", a["certames"]) > (velho["grau"] == "forte", velho["certames"]):
                achados[p], outro = a, velho
            else:
                outro = a
            if outro:
                achados[p]["outras_duplas"] = sorted({*achados[p].get("outras_duplas", ()), *outro.get("outras_duplas", ()), " × ".join(outro["dupla"])})
    return sorted(achados.values(), key=lambda a: a["processo"])


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = consolidar(brutos)
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_mapa", 0), cob, achados, "data/sei_arquivo × SIAFE")
