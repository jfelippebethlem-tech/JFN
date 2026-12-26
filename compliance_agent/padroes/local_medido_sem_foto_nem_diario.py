# -*- coding: utf-8 -*-
"""Lugar com parcela grande da medição que não aparece em nenhuma foto legendada nem no diário da mesma medição.

ORIGEM (26/12/2026): SEHIS × Augusto Velloso, contrato 024/2026, SEI-490001/000393/2026 — a memória da 1ª medição (doc
131080655) paga 15.000,00 m² em «MONSUABA»; o relatório fotográfico do mês (doc 131080955) legenda as fotos rua a rua, em
cinco municípios, e não cita Monsuaba.

SINAL: na memória de cálculo, um lugar (logradouro, município, ou título de localidade que um logradouro da própria memória
confirma) com ≥ 20% da quantidade lida na mesma unidade, ausente das legendas e do diário do pacote da medição.
Só compara relatório que identifica lugar: 3 ou mais logradouros nas legendas, pelo menos um deles medido, e nenhuma página muda.
  · medio = o lugar não aparece em relatório nem diário de NENHUMA medição do processo; · fraco = aparece em outra.
Não há grau forte: falta de foto é falta de prova do serviço, não prova de que ele não foi feito.
EXPLICAÇÕES INOCENTES: foto do lugar juntada em outro processo; relatório por amostra; lugar citado com outro nome.
"""
from __future__ import annotations

import re
from functools import lru_cache

from compliance_agent import foto_quantitativo as F
from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.territorio.geo import municipios

ID = "local_medido_sem_foto_nem_diario"
MIN_PARCELA, MIN_LUGARES_FOTO, MIN_DIARIO = 0.20, 3, 1500
_RE_LOGR = re.compile(r"^\W*(?:\d+[.)]?\s+)?((?:rua|r\.|av\.?|avenida|pra[cç]a|rodovia|estrada|travessa|alameda|servid[aã]o|largo|beco)"
                      r"\s+[A-Za-zÀ-ú0-9ºª.'’ \-–/()]{3,70})", re.I)
_RE_TITULO = re.compile(r"^[A-ZÀ-Ü][A-ZÀ-Ü' ]{3,40}$")
_NUM = r"\d{1,3}(?:\.\d{3})*,\d{1,4}"
_RE_QTD = re.compile(rf"^({_NUM})\s*(m[23²³]?|un[d.]*)?$", re.I)
_RE_UNID = re.compile(r"^(m[23²³]?|und?\.?|unid\.?)$", re.I)
_RE_CORTADO = re.compile(r"(?:\b(?:d[aeo]s?|e)|[-–/(])\s*$", re.I)          # «Rua Capitão João Manoel de»: a célula acabou no meio do nome
_GENERICO = frozenset(
    "avenida praca rodovia estrada travessa alameda servidao largo beco bairro centro lote norte ruas pracas trecho entre "
    "esquina lado direito esquerdo doutor professor senador coronel tenente capitao general padre santo santa dona governador "
    "presidente prefeito vereador deputado jose joao maria antonio total medido saldo quant unid parque jardim vila conjunto".split())


def nomes_proprios(texto: str) -> frozenset[str]:
    return frozenset(t for t in re.findall(r"[a-z0-9]+", F._sa(texto or "")) if len(t) >= 4 and t not in _GENERICO and not t.isdigit())


@lru_cache(maxsize=1)
def _municipios() -> frozenset:
    return frozenset(nomes_proprios(m["nome"]) for m in municipios())


def _logradouros(texto: str) -> set[frozenset]:
    return {t for ln in (texto or "").splitlines() if (m := _RE_LOGR.match(ln.strip())) and (t := nomes_proprios(m.group(1)))}


def lugares_medidos(memoria: str) -> dict[frozenset, dict]:
    """{nomes próprios: {nome, qtd, unidade}} — a maior quantidade escrita logo depois do lugar."""
    linhas = [ln.strip() for ln in (memoria or "").splitlines() if ln.strip()]
    confirmados = frozenset().union(*_logradouros(memoria))
    out: dict[frozenset, dict] = {}
    for k, ln in enumerate(linhas):
        m = _RE_LOGR.match(ln)
        nome = m.group(1).strip() if m else ln if _RE_TITULO.match(ln) else ""
        chave = nomes_proprios(nome)
        # título em caixa alta também é pedaço de descrição de serviço («OU REMOÇÃO»): só vale lugar conhecido
        if not chave or (not m and chave not in _municipios() and not chave <= confirmados):
            continue
        qtds, unidade = re.findall(_NUM, ln[m.end():]) if m else [], ""
        for x in linhas[k + 1:k + 9]:
            if q := _RE_QTD.match(x):
                qtds.append(q.group(1))
                unidade = unidade or (q.group(2) or "")
            elif _RE_UNID.match(x):
                unidade = unidade or x
            else:
                break
        qtd = max((F._num(q) or 0 for q in qtds), default=0)
        if qtd > out.get(chave, {"qtd": 0})["qtd"]:
            out[chave] = {"nome": nome, "qtd": qtd, "unidade": unidade.lower().replace("²", "2").replace("³", "3")}
    return out


def _qtd(v: float) -> str:
    return f"{v:,.2f}".translate(str.maketrans(",.", ".,"))


def citado(lugar: frozenset, nomes: frozenset) -> bool:
    """Um nome próprio do lugar, com até um erro de digitação, basta para não acusar."""
    return bool(lugar & nomes) or any(F._parecido(a, b) for a in lugar for b in nomes)


def comparar(memoria: str, fotos: str, diario: str) -> list[dict] | None:
    """Lugares ausentes com parcela relevante; None = o relatório não permite comparar. Função pura."""
    pag = F.paginas_sem_legenda(fotos)
    if len(_logradouros(fotos)) < MIN_LUGARES_FOTO or (pag and pag[1]) or (diario.strip() and len(diario) < MIN_DIARIO):
        return None
    medidos, nas_fotos, no_diario = lugares_medidos(memoria), nomes_proprios(fotos), nomes_proprios(diario)
    if not any(citado(k, nas_fotos) for k in medidos):
        return None
    total: dict[str, float] = {}
    for v in medidos.values():
        total[v["unidade"]] = total.get(v["unidade"], 0) + v["qtd"]
    return [{**v, "parcela": round(v["qtd"] / total[v["unidade"]], 4), "chave": k} for k, v in medidos.items()
            if v["unidade"] and not _RE_CORTADO.search(v["nome"]) and v["qtd"] / total[v["unidade"]] >= MIN_PARCELA and not citado(k, nas_fotos) and not citado(k, no_diario)]


def varrer(limite: int | None = None) -> dict:
    funil = {"processos": 0, "medicoes_com_memoria_e_foto": 0, "nao_comparavel": 0, "comparadas": 0, "achados": 0}
    achados = []
    for pasta in F._pastas_alvo(C.ARQUIVO)[:limite]:
        funil["processos"] += 1
        pacotes = F.medicoes(pasta)
        for pk in pacotes:
            if not pk["relatorio"] or not pk["memoria"]:
                continue
            funil["medicoes_com_memoria_e_foto"] += 1
            r = comparar(*(F._texto_pacote(pasta, pk[k]) for k in ("memoria", "relatorio", "diario")))
            if r is None:
                funil["nao_comparavel"] += 1
                continue
            funil["comparadas"] += 1
            if not r:
                continue
            outras = nomes_proprios("\n".join(F._texto_pacote(pasta, p[k]) for p in pacotes if p is not pk for k in ("relatorio", "diario")))
            grau = "fraco" if all(citado(x["chave"], outras) for x in r) else "medio"
            funil["achados"] += 1
            lugares = "; ".join(f"{x['nome']}: {_qtd(x['qtd'])} {x['unidade']} ({x['parcela']:.0%} do que se leu nessa unidade)".replace("  ", " ") for x in r[:5])
            sem_diario = "" if pk["diario"] else "; não há diário junto desta medição"
            achados.append(C.achado(
                C.chave_de_tag(pasta.name), grau,
                prova=(f"medido em {pk['memoria'][0]['titulo'][:70]} — {lugares}; ausente das legendas de "
                       f"{pk['relatorio'][0]['titulo'][:70]}{sem_diario}"),
                porque=("O relatório legenda as fotos por lugar e não traz o lugar com parcela relevante da quantidade medida. "
                        "Pede a foto datada e a vistoria; ela pode existir e não ter sido juntada."),
                fonte="memória de cálculo × relatório fotográfico × diário da mesma medição", medicao=pk["n"],
                lugares=[{k: x[k] for k in ("nome", "qtd", "unidade", "parcela")} for x in r]))
    return C.resultado(ID, funil["medicoes_com_memoria_e_foto"], {"comparadas": funil["comparadas"]}, achados, funil)
