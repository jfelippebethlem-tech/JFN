# -*- coding: utf-8 -*-
"""Consórcio cuja fatura reparte o dinheiro em percentual diferente do que foi contratado, ou com sócio simbólico.

ORIGEM (26/12/2026): Consórcio Bairro Malvinas × CEHAB, SEI-490002/004280/2025 e 490002/001373/2026. Contrato, ART e
checklist: Cofranza 34%, Construsan 33%, M Paes Videira 33%. Carta que acompanha a nota fiscal: 66,90%, 0,10% e 33%.
SINAL: dois quadros completos (≥ 2 empresas, soma 100%) das MESMAS empresas, no mesmo processo ou em processos irmãos.
ESPELHO: no Parque Novo Mundo (SEI-330001/000391/2026) a mesma Construsan fica com 66,57% e a Cofranza com 0,10%.
  · forte = alguma empresa muda 10 pontos percentuais ou mais entre os quadros;
  · medio = sem mudança, mas há consorciada com 2% ou menos (HFB, 98/1/1): conferir se ela só emprestou atestado.
O percentual de INSS, ISS ou BDI não entra: só conta percentual colado no nome da empresa, em quadro que soma 100%.
Norma: Lei 14.133/2021, art. 15 (compromisso de constituição, solidariedade, §5º substituição autorizada), art. 67 e
art. 122 (subcontratação); contratos antigos, Lei 8.666/1993, art. 33; estatais, Lei 13.303/2016.
Indício a apurar, não acusação.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from compliance_agent.padroes import _pagamento_comum as C

ID = "consorcio_reparte_diferente"
PONTOS_FORTE = 10.0
PCT_SIMBOLICO = 2.0
GREP = r"cons.{1,2}rci"
NOMES = ["carta", "contrat", "art_", "nota_fiscal", "lice", "checklist", "rcio", "garantia", "consorci", "fiscais"]

_TIPO = r"(?:LTDA|EIRELL?I|S[./]?A)\b\.?"
_PCT = r"(\d{1,2}(?:[.,]\d{1,2})?)\s?%"
_CNPJ = r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}"
# «EMPRESA X LTDA - CNPJ … - (66,90%)»: entre o nome e o percentual não pode haver outra empresa nem valor em reais.
_RE_NOME_PCT = re.compile(
    r"([A-ZÀ-Ú][A-ZÀ-Ú&.\- ]{2,90}?)\s" + _TIPO + r"((?:(?!LTDA|EIREL|R\$|BASE |%).){0,90}?)[\s(:–—-]" + _PCT, re.I)
# «95% - EMPRESA X S/A - 07.917.303/0001-12»
_RE_PCT_NOME = re.compile(_PCT + r"\s*[-–—]\s*([A-ZÀ-Ú][A-ZÀ-Ú&./\- ]{3,90}?)\s*[-–—]\s*" + _CNPJ, re.I)
_RE_LIXO = re.compile(r"^.*\b(?:EMPRESAS?|CONS[ÓO]RCIO|PARTICIPA[ÇC][ÃA]O)\b|\b(?:LTDA|EIRELL?I|S/?A)\b", re.I)


def _nome(s: str) -> str:
    s = _RE_LIXO.sub(" ", s)
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^\s*(?:e|os?|as?)\s+", "", C.norm(s).strip()))[-40:]


def quadro(texto: str) -> list[tuple[str, float]]:
    """Primeiro quadro completo do texto: [(empresa, percentual)] com ≥ 2 empresas distintas e soma 100%; senão []."""
    t = re.sub(r"\s+", " ", texto)
    for rx, i_nome, i_pct in ((_RE_NOME_PCT, 1, 3), (_RE_PCT_NOME, 2, 1)):
        ms = [(m.start(), m.end(), _nome(m[i_nome]), float(m[i_pct].replace(",", "."))) for m in rx.finditer(t)]
        for i in range(len(ms)):
            q: list[tuple[str, float]] = []
            fim = ms[i][0]
            for ini, f, nome, pct in ms[i:i + 8]:
                if ini - fim > 250 or not nome or any(nome == n for n, _ in q):
                    break
                q.append((nome, pct))
                fim = f
                if len(q) > 1 and abs(sum(p for _, p in q) - 100) <= 0.05:
                    return q
    return []


def _parear(a: list[tuple[str, float]], b: list[tuple[str, float]]) -> list[tuple[str, float, float]] | None:
    """Mesmas empresas nos dois quadros (nome aproximado: o OCR parte palavras) → [(nome, pct a, pct b)]; senão None."""
    if len(a) != len(b):
        return None
    resta, pares = list(b), []
    for nome, pct in a:
        sim, alvo = max((SequenceMatcher(None, nome, n).ratio(), (n, p)) for n, p in resta)
        if sim < 0.75:
            return None
        resta.remove(alvo)
        pares.append((nome, pct, alvo[1]))
    return pares


def classificar(quadros: list[tuple[str, list[tuple[str, float]]]]) -> tuple[str | None, dict]:
    """(grau, detalhe) a partir de [(documento, quadro)]."""
    qs = [(d, q) for d, q in quadros if q]
    pior: dict = {}
    for i, (da, a) in enumerate(qs):
        for db, b in qs[i + 1:]:
            for nome, pa, pb in _parear(a, b) or []:
                if abs(pa - pb) > pior.get("pontos", 0):
                    pior = {"pontos": abs(pa - pb), "docs": (da, db), "empresa": nome, "pct": (pa, pb),
                            "quadros": (a, b)}
    if pior.get("pontos", 0) >= PONTOS_FORTE:
        return "forte", pior
    for d, q in qs:
        nome, pct = min(q, key=lambda x: x[1])
        if pct <= PCT_SIMBOLICO:
            return "medio", {"docs": (d,), "empresa": nome, "pct": (pct,), "quadros": (q,)}
    return None, {}


def _fmt(q: list[tuple[str, float]]) -> str:
    return ", ".join(f"{n} {p:.2f}%".replace(".", ",") for n, p in q)


def quadros_do_processo(tag: str, arqs: list[str]) -> list[tuple[str, list[tuple[str, float]]]]:
    pasta = C.ACERVO / tag
    man = C.manifesto(pasta)
    if not man:
        return []
    por_arq = C.docs_por_arquivo(man)
    lidos = ((C.numero_doc(por_arq[a]), quadro(C.ler(pasta, man, por_arq[a]))) for a in sorted(arqs) if a in por_arq)
    return [(f"{C.processo(tag)} {doc}", q) for doc, q in lidos if q]


def julgar(por_tag: dict[str, list]) -> list[dict]:
    """O contrato e a nota costumam estar em processos diferentes: sem divergência no próprio processo, compara com os
    demais. `_parear` só casa quadros das mesmas empresas."""
    achados = []
    for tag, quadros in sorted(por_tag.items()):
        grau, det = classificar(quadros)
        if quadros and grau != "forte":
            for outro, qs in sorted(por_tag.items()):
                if outro == tag or classificar(qs)[0] == "forte":
                    continue
                g, d = classificar(quadros + qs)
                if g == "forte":
                    grau, det = g, d
                    break
        if not grau:
            continue
        prova = " × ".join(f"{doc}: {_fmt(q)}" for doc, q in zip(det["docs"], det["quadros"]))
        achados.append({
            "processo": C.processo(tag), "grau": grau, "prova": prova, "fonte": "; ".join(det["docs"]),
            "porque": ("a repartição do pagamento não é a do contrato: diferença de "
                       f"{det['pontos']:.2f} pontos percentuais".replace(".", ",") if grau == "forte" else
                       "consorciada com participação simbólica; conferir se ela só trouxe atestado ou outra condição "
                       "de habilitação")})
    return achados


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    cands = C.grep_candidatos(GREP, so, limite, nomes=NOMES)
    por_tag = {tag: quadros_do_processo(tag, arqs) for tag, arqs in cands.items()}
    com_quadro = sum(bool(q) for q in por_tag.values())
    achados = julgar(por_tag)
    C.completar_com_ob(achados)
    return C.resultado(ID, len(cands), {"processos_com_consorcio": len(cands), "com_quadro_lido": com_quadro}, achados,
                       "texto dos autos (sei_arquivo) + OB pagas do SIAFE")
