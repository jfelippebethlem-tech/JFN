# -*- coding: utf-8 -*-
"""Número de OCR que o E6 não confirmou («a_conferir») vai COBERTO ao modelo (dono, 26/12/2026: «o processo anda e o número
sai marcado "a conferir", nunca como certo»). Puro: recebe as páginas do E5 e as linhas de `ocr_numero`.

Cobre-se tudo que a extração do E6 acha nas páginas de OCR e que NÃO está confirmado, mais o que ela não confere: CNPJ de dígito
verificador errado e CPF. Falha FECHADA: duvidoso que não se localiza, ou que ainda se lê depois de coberto, devolve None e o
documento continua preso. Página nativa (texto do próprio PDF) não é OCR: fica inteira."""
from __future__ import annotations

import re

from compliance_agent.sei import ocr_ia_prova as P

MARCA = "[número ilegível, a conferir]"
CONFIRMADO = "confirmado"
_RX_CPF = re.compile(r"(?<!\d)\d{3}[.,\s]?\d{3}[.,\s]?\d{3}\s?-\s?\d{2}(?!\d)")
# O que a extração do E6 não vê (nem confirma, nem marca): valor seguido de vírgula («R$ 99,10, emitida»), data com ponto, de ano
# curto ou impossível. Aqui é rede de segurança: sem confirmação, vai coberto.
_RX_VALOR = re.compile(r"(?<![\d.,])\d[\d.]*,\d{2}(?!\d)")
_RX_DATA = re.compile(r"(?<![\d./-])(\d{1,2})\s?([./-])\s?(\d{1,2})\s?\2\s?(\d{4}|\d{2})(?![\d/-]|[.]\d)")
_RX_INTEIRO = re.compile(r"\d(?:[\d.,/-]*\d)?")          # o número como está escrito: nunca se cobre só um pedaço dele
VOLTAS = 5                      # cobrir um número pode deixar o vizinho legível para a extração
MIN_DIGITOS_SOLTOS = 5          # CNPJ e nº de NF escritos sem o rótulo: abaixo disto o número é comum demais


def _duvidosos(linhas) -> dict[tuple[str, str], str]:
    return {(t, n): str(lit or "") for t, n, lit, estado in linhas if estado != CONFIRMADO}


def _trechos(texto: str, duvidosos: dict, confirmados: set) -> tuple[list[tuple[int, int]], set]:
    """(posições a cobrir, duvidosos localizados)."""
    sp, vistos, certos = [], set(), []
    for x in P.extrair(texto):
        k = (x["tipo"], x["norma"])
        if k in confirmados:
            certos.append((x["ini"], x["fim"]))
        else:
            sp.append((x["ini"], x["fim"]))
            vistos.add(k)
    for x in P.extrair(texto, tolerante=True):       # o mesmo valor em outra grafia («1.234.56»)
        k = (x["tipo"], x["norma"])
        if k in duvidosos:
            sp.append((x["ini"], x["fim"]))
            vistos.add(k)
    avulsos = [(m.span(), "valor", P._valor_norma(m.group(0))) for m in _RX_VALOR.finditer(texto)
               if m.group(0).strip("0.,") and not P._RX_MINUTO.match(texto, m.end())]
    avulsos += [(m.span(), "data", P._data_norma(m[1], m[3], P._ano(m[4]))) for m in _RX_DATA.finditer(texto)]
    for span, tipo, norma in avulsos:
        if (tipo, norma) not in confirmados:
            sp.append(span)
            vistos.add((tipo, norma))
    sp += [m.span() for m in P._RX_CNPJ.finditer(texto) if P.normalizar("cnpj", m.group(0)) is None]
    sp += [m.span() for m in _RX_CPF.finditer(texto)]
    for (tipo, norma), literal in duvidosos.items():
        soltos = norma if tipo in ("cnpj", "nf") and len(norma) >= MIN_DIGITOS_SOLTOS else None
        for alvo in filter(None, (literal if (tipo, norma) not in vistos else None, soltos)):
            for m in re.finditer(r"(?<!\d)" + ("0*" if alvo == soltos else "") + re.escape(alvo) + r"(?!\d)", texto):
                sp.append(m.span())
                vistos.add((tipo, norma))
    inteiros = [m.span() for m in _RX_INTEIRO.finditer(texto)]
    out = []
    for a, b in sp:
        if any(i <= a and b <= f and (i, f) != (a, b) for i, f in certos):      # pedaço de um número maior confirmado: o maior vale
            continue
        tocados = [(i, f) for i, f in inteiros if i < b and a < f]
        out.append((min([a, *(i for i, _ in tocados)]), max([b, *(f for _, f in tocados)])))
    return out, vistos


def _cobrir(texto: str, trechos: list[tuple[int, int]]) -> str:
    out, fim = [], 0
    for a, b in sorted(trechos):
        if a >= fim:
            out += [texto[fim:a], MARCA]
        fim = max(fim, b)
    return "".join(out) + texto[fim:]


def cobrir(e5: dict, linhas) -> list[str] | None:
    """As páginas compostas com o não confirmado coberto; None = não dá para garantir. `linhas`: [(tipo, norma, literal, estado)]."""
    duv = _duvidosos(linhas)
    compostas = list(e5.get("compostas") or [])
    if not duv or not compostas:
        return None
    conf = {(t, n) for t, n, _l, estado in linhas if estado == CONFIRMADO}
    do_ocr = {int(n): str(v.get("texto") or "") for n, v in (e5.get("paginas") or {}).items() if v.get("texto")}
    if not do_ocr or max(do_ocr) > len(compostas):       # sem saber quais páginas são de OCR, todas são tratadas como se fossem
        do_ocr = {i: t for i, t in enumerate(compostas, 1)}
    achados: set = set()
    for n, ocr in do_ocr.items():
        pg = compostas[n - 1]
        nativo, parte = (pg[:-len(ocr)], ocr) if pg.endswith(ocr) else ("", pg)
        coberta = parte
        for _ in range(VOLTAS):
            trechos, vistos = _trechos(coberta, duv, conf)
            achados |= vistos
            if not trechos:
                break
            coberta = _cobrir(coberta, trechos)
        else:
            return None
        compostas[n - 1] = nativo + coberta
    return compostas if set(duv) <= achados else None


def usa_duvidoso(fato: dict, linhas, texto: str) -> bool:
    """Fato gravado antes da cobertura: a citação não existe mais no texto coberto, ou o valor/descrição traz o número duvidoso."""
    duv = _duvidosos(linhas)
    dito = f"{fato.get('valor') or ''}\n{fato.get('descricao') or ''}"
    return (str(fato.get("citacao") or "") not in texto or MARCA in str(fato.get("valor") or "")
            or any((x["tipo"], x["norma"]) in duv for x in P.extrair(dito, tolerante=True)))


def lacuna(linhas) -> str:
    """O motivo que vai a «peças não lidas» do laudo."""
    n = len(_duvidosos(linhas))
    return (f"{n} número(s) desta peça escaneada não puderam ser confirmados e foram cobertos na leitura («{MARCA}»): o resto da "
            "peça foi lido; valor, data, CNPJ ou nº coberto está INDISPONÍVEL, a conferir no original")
