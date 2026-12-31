# -*- coding: utf-8 -*-
"""O contrato manda descontar da fatura quando a empresa cobre menos horas que o contratado (IMR), e o desconto não foi aplicado ou nem foi aferido.

ORIGEM (31/12/2026): SEI-080002/033274/2026 (SAMU, doc 145975149): 20.646,17 horas de 21.982,00, 93,92%. A tabela do próprio relatório manda descontar
4% da fatura de 92 a 93,9%; a coluna «% aplicado» traz 0% e o checklist diz que não houve glosa. Nenhuma regra acendia.

SINAIS
  · `desconto_nao_aplicado` (forte): o percentual executado está impresso, confere com duas quantidades de horas do mesmo documento, cai em faixa com
    desconto, e o documento marca 0% aplicado. Sem a marca de 0%, medio. `valor` = desconto da faixa × valor total faturado que o relatório declara (0 se não lido).
  · `abaixo_do_piso` (medio): o percentual ficou abaixo da última faixa, em que a ficha manda aplicar sanção.
  · `imr_sem_percentual` (fraco): a ficha do IMR traz a tabela de faixas por horas e nenhum documento de medição do processo diz o percentual executado:
    o fiscal assinou «ótimo» sem o número de que o desconto depende.
INOCENTES NÃO EXCLUÍDAS: as horas não cobertas já saíram da fatura (o IMR é desconto a mais, e o termo de ajuste pode não prever); a medição está em
peça não lida, como a folha de ponto; percentual acima da meta depois de compensação.
IRMÃS: `medicao_sem_verificacao_em_campo`, `conta_glosada_sem_devolucao`. Norma: Lei 14.133/2021 arts. 117, 140 e 144; IN SEGES 5/2017, anexo VIII-A.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "desconto_do_imr_nao_aplicado"
MAX_CHARS = 60_000                       # planilha de ponto e prontuário não trazem a ficha
_TIT = re.compile(r"medi[cç]|relat|anexo|avalia|\bimr\b|\bans\b|instrumento|n[ií]ve(?:l|is) de servi|documento|formul[aá]rio", re.I)
_TIT_FORA = re.compile(r"termo de refer|edital|contrato|minuta|parecer|estudo t[eé]cnico|\betp\b|proposta", re.I)
_FAIXA = re.compile(r"\bDE\s+(\d{2,3}(?:,\d)?)\s*(?:%\s*)?[AÀ]\s+(\d{2,3}(?:\s?,\d)?)\s*%\s+D[AE]S?\s+(?:HORAS|META)", re.I)
_DESCONTO = re.compile(r"(?<![\d,.])(\d{1,2})\s*%\s*DA\s+(?:FATURA|NOTA)", re.I)
_PCT = re.compile(r"(?<![\d,.])(\d{2},\d{1,2})\s*%(?!\s*D[AE]S?\s+(?:HORAS|META)\s+(?:MENSA|CONTRAT))", re.I)      # o limite da faixa não é medição
_HORAS = re.compile(r"(?<![\d,.:])(?<!R\$)(?<!R\$ )(?<!R\$\n)(\d{1,3}(?:\.\d{3})+,\d{2}|\d{3,6},\d{2})(?![\d%])")
_ZERO = re.compile(r"%\s*APLICADO.{0,400}?(?<![\d,.])0\s*%(?!\s*DA\s+(?:FATURA|NOTA))", re.I | re.S)
_META = re.compile(r"(?:atingimento|cobertura|execu[cç][aã]o)\s+de\s+(\d{2,3},\d{1,2})\s*%", re.I)

_FATURADO = re.compile(r"valor\s+total\s+faturado.{0,80}?R\$\s*([\d.]+,\d{2})", re.I | re.S)


def faixas(texto: str) -> list[tuple[float, float, float]]:
    """[(de, até, desconto %)] da tabela do IMR por horas; vazio se as duas colunas não têm o mesmo tamanho. Função pura."""
    fx = list(dict.fromkeys((C.num(a), C.num(b.replace(" ", ""))) for a, b in _FAIXA.findall(texto)))
    ds = list(dict.fromkeys(float(d) for d in _DESCONTO.findall(texto)))
    if len(fx) < 3 or len(fx) != len(ds):
        return []
    return [(a, b, d) for (a, b), d in zip(sorted(fx, reverse=True), sorted(ds))]


def executado(texto: str) -> tuple[float, float, float] | None:
    """(percentual, horas executadas, horas previstas) impressos e que conferem entre si. Só totais (repetidos no documento): com a página cheia
    de números, dois quaisquer dão o percentual por acaso."""
    hs = sorted((h for h, n in collections.Counter(C.num(h) for h in _HORAS.findall(texto)).items() if n > 1 and h < 200_000), reverse=True)[:12]
    for p in dict.fromkeys(C.num(x) for x in _PCT.findall(texto)):
        if 50 <= p < 100:
            for prev in hs:
                for ex in hs:
                    if 100 <= ex < prev and abs(round(100 * ex / prev, 2) - p) <= 0.01:
                        return p, ex, prev
    return None


def desconto(fx: list[tuple[float, float, float]], p: float) -> float:
    """A faixa vai até o começo da seguinte: 93,92% está em «92 a 93,9%», não em «94 a 95,9%». 0 = sem desconto ou fora da tabela."""
    return next((d for de, _, d in fx if p >= de), 0.0)


def _do_processo(pasta, man, sel):
    cob, fichas, medidos, metas, faturado = collections.Counter(), [], [], [], []
    for d in sel:
        titulo = str(d.get("titulo") or "")
        if _TIT_FORA.search(titulo):
            continue
        t = C.ler(pasta, man, d) or ""
        if not t or len(t) > MAX_CHARS:
            continue
        fx = faixas(t)
        ex = executado(t) if fx or re.search(r"horas", t, re.I) and _PCT.search(t) else None
        if fx:
            fichas.append((d, t, fx))
        if ex:
            medidos.append((d, t, ex))
        metas += [C.num(x) for x in _META.findall(t)]
        faturado += [C.num(x) for x in _FATURADO.findall(t)]
    if not fichas:
        return [], cob
    cob["fichas_com_tabela"] += len(fichas)
    base = {"processo": C.processo(pasta.name), "fonte": "ficha do IMR e medição nos autos (data/sei_arquivo)"}
    for d, t, (p, ex, prev) in medidos:
        fx = next((f for dd, _, f in fichas if dd is d), fichas[0][2])
        pct = desconto(fx, p)
        if p < fx[-1][0]:
            return [{**base, "sinal": "abaixo_do_piso", "grau": "medio", "percentual": p, "desconto_pct": None, "valor": 0.0, "docs": [C.numero_doc(d)],
                     "prova": f"{C.numero_doc(d)}: {C.fmt(ex)} de {C.fmt(prev)} horas, {C.fmt(p)}%, abaixo da última faixa do IMR ({C.fmt(fx[-1][0])}%): a ficha manda "
                              "aplicar sanção (Lei 14.133/2021, art. 155)",
                     "porque": "procurar nos autos o processo de penalidade. Inocentes não excluídas: compensação de horas; previsto de outra unidade"}], cob
        if not pct:
            cob["medido_sem_desconto_devido"] += 1
            continue
        zero = bool(_ZERO.search(t))
        fat = faturado[0] if len(set(faturado)) == 1 else 0.0
        return [{**base, "sinal": "desconto_nao_aplicado", "grau": "forte" if zero else "medio", "percentual": p, "desconto_pct": pct,
                 "valor": round(fat * pct / 100, 2), "docs": [C.numero_doc(d)],
                 "prova": f"{C.numero_doc(d)}: {C.fmt(ex)} de {C.fmt(prev)} horas, {C.fmt(p)}%; a tabela do IMR manda descontar {pct:.0f}% da fatura"
                          + (" e o documento marca 0% aplicado" if zero else "; não se achou o desconto") + (f". Sobre R$ {C.fmt(fat)}: R$ {C.fmt(fat * pct / 100)}" if fat else ""),
                 "porque": "desconto previsto que o fiscal deixou de aplicar é pagamento a maior. Inocentes não excluídas: as horas não cobertas já saíram da fatura "
                           "e o termo de ajuste não prevê o desconto a mais; compensação de horas"}], cob
    if medidos or metas:
        cob["medido_dentro_da_meta"] += 1
        return [], cob
    d = fichas[0][0]
    return [{**base, "sinal": "imr_sem_percentual", "grau": "fraco", "valor": 0.0, "docs": [C.numero_doc(x[0]) for x in fichas][:10],
             "prova": f"{C.numero_doc(d)}: a ficha do IMR traz a tabela de desconto por horas cobertas, sem dizer o percentual executado nem a faixa aplicada",
             "porque": "sem o percentual não se sabe se cabia desconto: pedir a apuração das horas do mês. Inocente não excluída: a medição está em peça não lida "
                       "(folha de ponto, planilha)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
