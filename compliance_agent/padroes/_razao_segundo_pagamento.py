# -*- coding: utf-8 -*-
"""Por que o processo teve dois pagamentos no mesmo mês? Lê nos autos a razão que precede cada nota de liquidação.

ORDEM DO DONO (02/01/2027): «Dois pagamentos no mesmo mês tem que saber no processo as razões disso». Caso que ensinou: Manutec,
SEI-030002/011202/2024: as duas liquidações citam a nota 25 e a competência 09/2024, mas o despacho que autoriza a segunda diz «período de
Outubro 2024» e a nota juntada é a 28. O SIAFE repetiu o registro anterior; o pagamento não foi em dobro.

Cada liquidação fecha um trecho do processo (pela numeração do SEI, que é cronológica; a posição na árvore não é): o que fica entre a
liquidação anterior e ela é o que a instruiu. A própria NL, a PD e a OB não contam: são elas que podem ter sido copiadas.
"""
from __future__ import annotations

import json
import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.sei.ocr_ia_prova import eh_ocr_ia

TEXTO = C.RAIZ / "data" / "sei_texto"          # o que a esteira leu; numa VM só está parte
_REGISTRO = re.compile(r"liquida[çc][ãa]o\s*-\s*NL|\b20\d\d(?:NL|PD|OB|NP|NE)\d+|programa[çc][ãa]o de desembolso|ordem banc|nota de empenho|nota patrimonial", re.I)
# tela do SIAFE juntada com outro título («Anexo», «Documento»): repete o registro, não o explica
_TELA = re.compile(r"emitido\s*/\s*contabilizado|E m i t i d o|opera[çc][ãa]o patrimonial|encerrado at[ée]|domic[íi]lio banc[áa]rio\s+destino|[íi]ndice? de reajuste|reajuste indexador", re.I)
_ALHEIO = re.compile(r"certid|cadin|fgts|inss|darf|trabalhista|folha|contrato|aditivo|edital|proposta|publica", re.I)
_MES_ANO = C.MES + r"\s*(?:/|-|de|\.)?\s*(?:de\s*)?(20\d\d)"
_MES = re.compile(r"(?:per[ií]odo(?:\s+(?:de|da presta[çc][ãa]o|do servi[çc]o))?|compet[êe]ncia|m[êe]s/ano da avalia[çc][ãa]o|servi[çc]os? prestados? (?:em|no m[êe]s de)|"
                  r"(?:fatura|nota fiscal)[^.;]{0,40}?m[êe]s de)\s*:?\s*[\"“«]?\s*" + _MES_ANO, re.I)
_GUIA = re.compile(r"\bguias?\b|\bGPS\b|\bDARF?\b|tipo gui|c[óo]digo de (?:pagamento|receita)", re.I)
_MES_DIG = re.compile(r"(?:per[ií]odo(?: de)?|compet[êe]ncia|ref(?:er[êe]ncia|erente)?\.?(?: a)?)\s*:?\s*(0?[1-9]|1[0-2])\s*/\s*(20\d\d)(?!\d)", re.I)
_NOTA = (re.compile(r"n[úu]mero da nota.{0,110}?(?<![\d/])(0{2,}\d{1,7})(?![\d/])", re.I | re.S),
         re.compile(r"(?:nota fiscal|nfs-?e|\bnf\b)(?:\s*-?\s*(?:e|eletr[ôo]nica|de servi[çc]os?))?\s*(?:n[º°o.]*|:)\s*:?\s*(\d{1,7})(?![\d./])", re.I))
_PARCELA = re.compile(r"(\d{1,3})\s?[ªaº]\s*parcela", re.I)
_MOTIVO = (("pagamento devolvido ou cancelado e refeito", re.compile(
                r"(?:OB|ordem banc[áa]ria|pagamento|PD)[^.;]{0,80}(?:devolvid[ao]|cancelad[ao]|estornad[ao]|rejeitad[ao])|guia de devolu[çc][ãa]o|domic[íi]lio banc[áa]rio (?:inv[áa]lido|incorreto)", re.I)),
           ("complemento de pagamento", re.compile(r"(?:pagamento|liquida[çc][ãa]o|nota) complementar|complementa[çc][ãa]o (?:do|de) pagamento|saldo remanescente da (?:nota|fatura)", re.I)),
           ("glosa paga depois", re.compile(r"(?:devolu[çc][ãa]o|restitui[çc][ãa]o|revers[ãa]o|libera[çc][ãa]o) d[ae]s? (?:valor(?:es)? )?glosa|valor(?:es)? glosado[s]? (?:anterior|a restituir)", re.I)),
           ("reajuste ou retroativo (conferir se cobre o valor)", re.compile(r"(?:pagamento|valor(?:es)?|diferen[çc]a)[^.;]{0,50}(?:retroativ|repactua[çc]|reajust)", re.I)))
_DOBRO = re.compile(r"(?:pag(?:o|a|amento)|liquidad[ao]|liquida[çc][ãa]o|cobran[çc]a|nota fiscal)[^.;]{0,50}(?:em duplicidade|em dobro|duas vezes)|duplicidade d[eo] pagamento", re.I)
_ABATE = re.compile(r"compensa[çc][ãa]o|abatimento|abatid|descont(?:o|ad|ar)|glosa|devolu[çc][ãa]o|restitui[çc][ãa]o|ressarcimento", re.I)
_NOTA_DA_NL = re.compile(r"Nota Fiscal\s+(\d{1,9})\s+SEI-", re.I)


def _num(titulo: str, doc_id: str = "") -> int:
    return int((re.findall(r"\d{7,}", f"{doc_id} {titulo}") or ["0"])[-1])


def papeis(proc: str) -> list[tuple[int, str, str]]:
    """[(nº SEI, título, texto)] em ordem cronológica: acervo e, para o que só a esteira leu, `data/sei_texto`."""
    if not re.fullmatch(r"(?:SEI-)?\d{6}/\d{6}/\d{4}", proc or ""):      # o SIAFE traz «..» e número antigo: «..» abriria a pasta de cima
        return []
    out = {}
    for p in C.pastas([proc]):
        if man := C.manifesto(p):
            for d in C.docs(man):
                if eh_ocr_ia(d):                    # número lido por IA e não confirmado não pode tirar um achado (50511 × 50515)
                    continue
                if n := _num(tit := str(d.get("titulo") or "")):
                    out[n] = (n, tit, C.ler(p, man, d, teto=15000))
    tag = C.tag_de(proc)
    titulos = {}
    try:
        m = json.loads((C.CACHE / f"integra_{tag}" / "manifest.json").read_text(encoding="utf-8"))
        titulos = {_num(str(d.get("titulo") or "")): str(d.get("titulo") or "") for d in (m.get("docs") or [] if isinstance(m, dict) else m)}
    except (OSError, ValueError):
        pass
    for f in (TEXTO / tag).glob("*.e4.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        n = _num(str(d.get("doc_id") or ""))
        if n and n not in out:
            out[n] = (n, titulos.get(n, f"doc {n}"), " ".join(str(x.get("texto") or "") for x in d.get("paginas") or [])[:15000])
    return sorted(out.values())


def trecho_da_liquidacao(docs: list[tuple[int, str, str]], nl: str) -> list[tuple[int, str, str]] | None:
    """Os papéis que instruíram a liquidação: do fim da liquidação anterior até ela. None se a NL não está nos autos lidos."""
    nls = [(n, m[0]) for n, tit, tx in docs if re.search(r"liquida[çc][ãa]o\s*-\s*NL|20\d\dNL\d+|nota de liquida", tit, re.I)
           and (m := re.search(r"20\d\dNL\d{5}", tit + " " + tx[:1500]))]
    meu = next((n for n, x in nls if x == nl), None) or next((n for n, tit, tx in docs if nl in tit or nl in tx), None)     # só a PD ou a OB que a cita
    if meu is None:
        return None
    antes = [n for n, x in nls if n < meu and x != nl]
    return [d for d in docs if (antes[-1] if antes else 0) < d[0] < meu]


def _explica_se(docs: list[tuple[int, str, str]]) -> list[tuple[int, str]]:
    """Os papéis que falam do pagamento, sem registro do SIAFE nem certidão, com espaço único."""
    return [(n, t) for n, tit, tx in docs if not _REGISTRO.search(tit) and not _ALHEIO.search(tit)
            and not _TELA.search(t := re.sub(r"\s+", " ", tx))]


def _ditos(docs: list[tuple[int, str, str]]) -> dict[str, dict]:
    """{campo: {valor: prova}} do que os papéis dizem do pagamento."""
    out: dict[str, dict] = {"mês": {}, "nota fiscal": {}, "parcela": {}}
    for n, t in _explica_se(docs):
        achou = [("mês", f"{C.mes_num(m[1]):02d}/{m[2]}", m) for m in _MES.finditer(t) if C.mes_num(m[1])]
        achou += [("mês", f"{int(m[1]):02d}/{m[2]}", m) for m in _MES_DIG.finditer(t)]
        # o mês da guia de INSS, ISS ou DARF é o do tributo, e não o do serviço pago (SEI-150016/059503/2024: guia 10/2024 no aluguel de 12/2024)
        achou = [x for x in achou if not _GUIA.search(t[max(0, x[2].start() - 120):x[2].end() + 120])]
        achou += [("nota fiscal", str(int(m[1])), m) for r in _NOTA for m in r.finditer(t) if int(m[1])]
        achou += [("parcela", str(int(m[1])), m) for m in _PARCELA.finditer(t)]
        for campo, v, m in achou:
            out[campo].setdefault(v, f"doc SEI {n}: «{C.trecho(t, m.start(), m.end(), 40)}»")
    return out


def razao(docs_a: list | None, docs_b: list | None, nl_a: str, nl_b: str, ob_a: str = "", ob_b: str = "") -> dict:
    """{'razao', 'explica', 'prova'}. explica: True = os autos distinguem; False = mostram a mesma conta nas duas; None = não dá para saber."""
    def nada(falta):
        return {"razao": f"INDISPONÍVEL: {falta}", "explica": None, "prova": ""}
    if not docs_a or not docs_b:
        return nada("o processo ainda não foi capturado")
    ta, tb = trecho_da_liquidacao(docs_a, nl_a), trecho_da_liquidacao(docs_b, nl_b)
    if tb is None:
        return nada(f"falta nos autos lidos a liquidação {nl_b}")
    # a duplicidade tem de ser desta conta, não de um empregado na folha: o papel cita a OB, a liquidação ou a nota que as duas registram
    notas = [{m[1] for _, tit, tx in d if nl in tit + tx[:1500] and (m := _NOTA_DA_NL.search(re.sub(r"\s+", " ", tx)))} for d, nl in ((docs_a, nl_a), (docs_b, nl_b))]
    conta = [re.escape(x) for x in (nl_a, nl_b, ob_a, ob_b) if x] + [rf"nota fiscal[^.;]{{0,12}}?(?<!\d){x}(?!\d)" for x in notas[0] & notas[1]]
    for n, t in _explica_se([d for d in docs_b if d[0] >= (tb[0][0] if tb else 0)]):
        for m in _DOBRO.finditer(t):
            perto = t[max(0, m.start() - 250):m.end() + 250]
            if conta and re.search("|".join(conta), perto, re.I):
                return {"razao": "o órgão reconhece nos autos o pagamento em duplicidade" + (" e manda descontar ou devolver: conferir se foi feito" if _ABATE.search(perto) else ""),
                        "explica": False, "prova": f"doc SEI {n}: «{C.trecho(t, m.start(), m.end(), 170)}»"}
    if ta is None:
        return nada(f"falta nos autos lidos a liquidação {nl_a}")
    a, b = _ditos(ta), _ditos(tb)
    for campo in ("mês", "nota fiscal", "parcela"):
        if a[campo] and b[campo] and not set(a[campo]) & set(b[campo]):
            x, y = next(iter(a[campo])), next(iter(b[campo]))
            return {"razao": f"{campo} diferente ({x} e {y})", "explica": True, "prova": f"{a[campo][x]} | {b[campo][y]}"}
    if mesma := set(a["nota fiscal"]) & set(b["nota fiscal"]):
        if len(a["nota fiscal"]) == len(b["nota fiscal"]) == 1:
            x = next(iter(mesma))
            return {"razao": f"a mesma nota fiscal {x} instrui as duas liquidações", "explica": False, "prova": f"{a['nota fiscal'][x]} | {b['nota fiscal'][x]}"}
    for nome, r in _MOTIVO:
        for n, t in _explica_se(tb):
            if m := r.search(t):
                return {"razao": nome, "explica": None if "conferir" in nome else True, "prova": f"doc SEI {n}: «{C.trecho(t, m.start(), m.end(), 90)}»"}
    return nada("os papéis lidos antes de cada liquidação não dizem mês, nota ou parcela que as distinga")
