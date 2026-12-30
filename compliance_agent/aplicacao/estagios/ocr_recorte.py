# -*- coding: utf-8 -*-
"""Conferência por RECORTE do número crítico (plano mestre v2 §7 "conferência por recorte"; item O3.6).

O número que o OCR leu (valor, CNPJ, data, nº de processo) é procurado nas LINHAS do lateral do E5; a bbox da linha
que o contém é recortada da MESMA renderização (`ocr._imagens`, 200 dpi), com margem e ampliação, e relida por um
motor de OUTRA FAMÍLIA que a do motor que leu a página (Surya/GPU ⇒ RapidOCR; RapidOCR ⇒ Tesseract; Tesseract ⇒
RapidOCR). Só confirma se o número normalizado (`ocr_ia_prova.extrair(tolerante=True)`) sair IGUAL do recorte: é uma
leitura independente, focada no ponto onde o número está — fonte `recorte:<motor>` de NÍVEL A no E6.

Fora do recorte (declarado, não "confirmado por omissão"):
  · NF de até 2 algarismos sem a palavra «nota fiscal» na linha: «28» solto não prova nada;
  · QUANTIDADE: o `ocr_ia_prova` não extrai quantidade (é coluna de tabela; extrator por regex fabricaria o sinal);
  · número sem linha que o contenha inteiro (quebrado entre linhas) ou bbox fora da página: `sem_bbox`.

Puro sobre um leitor injetável (`Leitor`): os testes usam um falso; o real é RapidOCR/Tesseract da casa.
"""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Protocol

from compliance_agent import sinal_de_vida
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.sei import ocr_ia_prova as P

logger = logging.getLogger(__name__)

# 24/12/2026: contrato, ata e NF não tinham recorte (a palavra-chave pode estar na linha de cima) e, sem outra fonte, 749
# documentos ficavam presos para sempre. O NOME vem da 1ª leitura; o recorte confere o NÚMERO, inteiro, na linha dele.
TIPOS_ROTULO = ("contrato", "ata", "nf")
TIPOS_RECORTE = ("valor", "cnpj", "data", "processo", *TIPOS_ROTULO)
MARGEM = 12                      # px a 200 dpi (~1,5 mm): não corta o dígito da borda nem pega a linha vizinha
ESCALA = 2                       # ampliação do recorte (linha de 25–35 px vira 50–70: a faixa boa dos dois motores)
# o detector de linha parte "82.526,42" em duas caixas e a montagem junta com espaço ("82.526, 42", "0 , 00"):
# medido em 9 de 146 recortes de NF (23/11). Só o espaço COLADO num separador entre dígitos sai — nunca dígito-espaço-dígito
_RX_ESPACO_SEP = re.compile(r"(?<=\d)\s*([.,/-])\s*(?=\d)")
# 29/11/2026: `ppocrv6` (609 dos 1.048 documentos «a_conferir») não tinha família — todo número ficava `sem_leitor`.
# RapidOCR roda modelos PP-OCR (mesma linhagem do ppocrv6): o recorte dele é o Tesseract.
_FAMILIA_DO_RECORTE = {"gpu": "rapidocr", "surya": "rapidocr", "rapidocr": "tesseract", "reserva": "tesseract",
                       "tesseract": "rapidocr", "ppocrv6": "tesseract"}
# 3ª LEITURA (dono 29/11/2026: «leitura na GPU do it-campo e depois uma IA grátis com visão se necessário»): a família
# que não leu a página nem fez o 1º recorte. Página Surya → Tesseract (roda sem GPU); as outras → GPU (Surya, it-campo).
_TERCEIRA_FAMILIA = {"gpu": "tesseract", "surya": "tesseract", "rapidocr": "gpu", "reserva": "gpu",
                     "tesseract": "gpu", "ppocrv6": "gpu"}


class Leitor(Protocol):
    familia: str

    def motor(self) -> str: ...

    def ler_imagem(self, img) -> str: ...


def familia_do_motor(motor: str) -> str:
    m = (motor or "").lower()
    for f in ("tesseract", "rapidocr", "reserva", "surya", "gpu"):
        if m.startswith(f) or f in m.split("@")[0]:
            return f
    return m.split("@")[0]


def terceira_familia(motor_da_pagina: str) -> str | None:
    """Família da 3ª leitura do recorte: nem a da página, nem a do 1º recorte."""
    return _TERCEIRA_FAMILIA.get(familia_do_motor(motor_da_pagina))


def familia_para(motor_da_pagina: str) -> str | None:
    """Família que relê o recorte de uma página lida por `motor_da_pagina` (nunca a mesma)."""
    return _FAMILIA_DO_RECORTE.get(familia_do_motor(motor_da_pagina))


def compactar(texto: str) -> str:
    return _RX_ESPACO_SEP.sub(r"\1", texto or "")


# 23/12/2026: o leitor escreve «?» no caractere ilegível; «?3/05/2025» saía como 3/05/2025 e «?40,00» como 40,00 — o
# pedaço legível de um número confirmaria outro. Número colado num «?» não é leitura.
_RX_ILEGIVEL = re.compile(r"[\d.,/-]*\?[\d.,/?-]*")


# 24/12/2026: na folha de ponto o OCR troca «14:00» por «14.00», e a hora virava «valor» que leitor nenhum confirmava
# (12.092 dos 110.053 números pendentes). Os MESMOS algarismos lidos como hora confirmam a leitura.
_RX_HORA = re.compile(r"(?<![\d:.,/])([01]?\d|2[0-3]):([0-5]\d)(?![\d/])")


def _horas(texto: str) -> list[dict]:
    return [{"tipo": "valor", "norma": f"{int(m[1])}.{m[2]}", "literal": m[0]} for m in _RX_HORA.finditer(texto)]


def _lidos(texto: str) -> set[tuple[str, str]]:
    t = _RX_ILEGIVEL.sub(" ", compactar(texto))
    return {(y["tipo"], y["norma"]) for y in P.extrair(t, tolerante=True) + _horas(t)}


def _rx_rotulo(tipo: str, norma: str) -> re.Pattern | None:
    """O número de contrato/ata/NF como peça inteira do texto. None = curto demais para valer sem a palavra-chave."""
    if tipo == "nf":
        if len(norma) < 3 or not norma.isdigit():
            return None
        return re.compile(r"(?<![\d.,/-])0*" + r"\.?".join(norma) + r"(?![\d/]|[.,-]\d)")
    n, _, ano = norma.partition("/")
    return re.compile(rf"(?<![\d.,/-])0*{re.escape(n)}\s*/\s*(?:{re.escape(ano)}|{re.escape(ano[-2:])})(?![\d/])")


# Pedaço de data ou de CPF que o OCR pontuou como dinheiro («02,04/26», «111.222,33 3-44»): o «valor» não existe e nenhum
# leitor o confirmava. Como na hora (acima), os MESMOS algarismos no mesmo lugar confirmam a leitura.
_RX_DATA_SOLTA = re.compile(r"(?<![\d.,/])(\d{1,2})\s?/\s?(\d{2})(?:\s?/\s?(\d{2}|\d{4}))?(?![\d/])")
_RX_CPF = re.compile(r"(?<![\d.])\d{3}\.\s?\d{3}\.\s?\d{3}\s?[-.]\s?\d{2}(?!\d)")


def confirma(tipo: str, norma: str, texto: str) -> bool:
    """O texto do recorte traz ESTE número?"""
    if (tipo, norma) in _lidos(texto):
        return True
    t = _RX_ILEGIVEL.sub(" ", compactar(texto))
    if tipo in TIPOS_ROTULO:
        rx = _rx_rotulo(tipo, norma)
        return rx is not None and rx.search(t) is not None
    if tipo == "valor":
        for m in _RX_DATA_SOLTA.finditer(t):
            if norma == f"{int(m[1])}.{m[2]}" or (m[3] and len(m[3]) == 2 and norma == f"{int(m[2])}.{m[3]}"):
                return True
        d = norma.replace(".", "")
        return len(d) >= 7 and any(d in re.sub(r"\D", "", m[0]) for m in _RX_CPF.finditer(t))
    return False


def linhas_com(pagina: dict, tipo: str, norma: str) -> list[list[float]]:
    """bboxes das linhas do E5 cujo texto, sozinho, contém o número (mesma extração do E6)."""
    rx = _rx_rotulo(tipo, norma) if tipo in TIPOS_ROTULO else None
    out = []
    for ln in pagina.get("linhas") or []:
        bb = ln.get("bbox") or []
        if len(bb) != 4:
            continue
        txt = ln.get("texto") or ""
        if (rx is not None and rx.search(txt)) or any((x["tipo"], x["norma"]) == (tipo, norma)
                                                      for x in P.extrair(txt, tolerante=True)):
            out.append([float(v) for v in bb])
    return out


def recortar(img, bbox: list[float]):
    """Recorte da bbox com `MARGEM`, ampliado `ESCALA`× (Lanczos). None se a bbox cai fora da imagem."""
    import cv2
    h, w = img.shape[:2]
    x0, y0, x1, y1 = bbox
    x0, y0 = max(int(x0) - MARGEM, 0), max(int(y0) - MARGEM, 0)
    x1, y1 = min(int(x1 + 0.999) + MARGEM, w), min(int(y1 + 0.999) + MARGEM, h)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    c = img[y0:y1, x0:x1]
    return cv2.resize(c, ((x1 - x0) * ESCALA, (y1 - y0) * ESCALA), interpolation=cv2.INTER_LANCZOS4)


def conferir(pdf: Path, e5: dict, numeros: list[dict], leitores: dict[str, Leitor]) -> list[dict]:
    """Um registro por número de `TIPOS_RECORTE`: {tipo, norma, pagina, estado, motor?, bbox?, texto?, recorte_sha?}.
    estado: `confere` (o número saiu igual do recorte), `nao_confere`, `sem_bbox`, `sem_leitor` (sem motor de outra
    família neste nó). Lê cada página uma vez e relê cada bbox uma vez."""
    pags = e5.get("paginas") or {}
    alvo: dict[int, list[dict]] = {}
    out, folha = [], []                          # folha = [(posição em `out`, base, [(bbox, recorte)])] para o LeitorFolha
    vistos = set()
    for x in numeros:
        k = (x["tipo"], x["norma"], int(x["pagina"]))
        if x["tipo"] not in TIPOS_RECORTE or k in vistos:
            continue
        vistos.add(k)
        alvo.setdefault(k[2], []).append(x)
    for n in sorted(alvo):
        pg = pags.get(str(n)) or {}
        fam, fam3 = familia_para(pg.get("motor") or ""), terceira_familia(pg.get("motor") or "")
        img: list = []
        lidos_bbox: dict[tuple, tuple] = {}          # (família, bbox) → (texto, sha): cada caixa é lida UMA vez por motor

        def _ler(leitor, base: dict, bbs: list) -> dict:
            if not img:
                img.append(next(i for _, i, _, _ in O._imagens(pdf, [n])))
            r = base | {"estado": "nao_confere", "motor": leitor.motor()}
            for bb in bbs:
                k = (leitor.familia, tuple(bb))
                if k not in lidos_bbox:
                    c = recortar(img[0], bb)
                    lidos_bbox[k] = (leitor.ler_imagem(c), hashlib.sha256(c.tobytes()).hexdigest()) \
                        if c is not None else None
                if lidos_bbox[k] is None:
                    continue
                txt, sha_c = lidos_bbox[k]
                r |= {"bbox": bb, "texto": txt, "recorte_sha": sha_c}
                if confirma(base["tipo"], base["norma"], txt):
                    r["estado"] = "confere"
                    break
            return r

        for x in alvo[n]:
            base = {"tipo": x["tipo"], "norma": x["norma"], "pagina": n}
            bbs = linhas_com(pg, x["tipo"], x["norma"])
            if not bbs:
                out.append(base | {"estado": "sem_bbox"})
                continue
            leitor = leitores.get(fam or "")
            r = _ler(leitor, base, bbs) if leitor is not None else base | {"estado": "sem_leitor", "familia_pedida": fam}
            out.append(r)
            if r["estado"] == "confere" or not fam3:
                continue
            leitor3 = leitores.get(fam3)
            r3 = base | {"estado": "sem_leitor", "familia_pedida": fam3, "passo": 3}
            if leitor3 is not None:
                try:
                    r3 = _ler(leitor3, base | {"passo": 3}, bbs)
                except LeitorIndisponivel as e:
                    r3 |= {"motivo": str(e)}
            out.append(r3)
            # 4º passo (só se nenhum OCR confirmou): IA grátis com visão sobre o MESMO recorte (`LeitorVisao`)
            if r3["estado"] != "confere":
                if leitores.get(FAMILIA_VISAO) is None:
                    out.append(base | {"estado": "sem_leitor", "familia_pedida": FAMILIA_VISAO, "passo": 4})
                elif hasattr(leitores[FAMILIA_VISAO], "ler_folha"):
                    if not img:
                        img.append(next(i for _, i, _, _ in O._imagens(pdf, [n])))
                    folha.append((len(out), base, [(bb, c) for bb in bbs if (c := recortar(img[0], bb)) is not None]))
                    out.append(base | {"estado": "sem_leitor", "familia_pedida": FAMILIA_VISAO, "passo": 4})
                else:
                    try:
                        out.append(_ler(leitores[FAMILIA_VISAO], base | {"passo": 4}, bbs))
                    except LeitorIndisponivel as e:
                        out.append(base | {"estado": "sem_leitor", "familia_pedida": FAMILIA_VISAO, "passo": 4,
                                           "motivo": str(e)})
    if folha:
        _ler_em_folha(leitores[FAMILIA_VISAO], folha, out)
    return out


def _ler_em_folha(leitor, folha: list, out: list[dict]) -> None:
    """`_uma_folha` e, se o leitor tem um `segundo`, a leitura dele só do que o primeiro leu e não confirmou."""
    _uma_folha(leitor, folha, out)
    if (segundo := getattr(leitor, "segundo", None)) is None:
        return
    resto = []
    for pos, base, cs in folha:
        if out[pos]["estado"] == "nao_confere":
            resto.append((len(out), base, cs))
            out.append(base | {"estado": "sem_leitor", "familia_pedida": FAMILIA_VISAO, "passo": 4})
    if resto:
        _uma_folha(segundo, resto, out)


def _uma_folha(leitor, folha: list, out: list[dict]) -> None:
    """O 4º passo de todos os números do documento, com cada recorte lido uma vez. Mesma regra do passo a passo: só
    `confere` com o número igual no texto lido. Leitor fora do ar no meio: o que faltou fica `sem_leitor`."""
    unicos = {hashlib.sha256(c.tobytes()).hexdigest(): c for _, _, cs in folha for _, c in cs}
    lidos: dict[str, str] = {}
    motivo = "a folha voltou sem esta faixa"
    O.soltar_paginas()                                # os recortes são cópias: as páginas não são mais necessárias
    try:
        for parte in leitor.ler_folha(unicos):
            lidos.update(parte)
    except LeitorIndisponivel as e:
        motivo = str(e)
    for pos, base, cs in folha:
        r = out[pos] | {"motivo": motivo}
        for bb, c in cs:
            sha = hashlib.sha256(c.tobytes()).hexdigest()
            if sha not in lidos:
                continue
            r = base | {"passo": 4, "motor": leitor.motor(), "bbox": bb, "texto": lidos[sha], "recorte_sha": sha,
                        "estado": "confere" if confirma(base["tipo"], base["norma"], lidos[sha]) else "nao_confere"}
            if r["estado"] == "confere":
                break
        out[pos] = r


def completar_visao(pdf: Path, e5: dict, recortes: list[dict], faltam: set[tuple[str, str]], leitor) -> list[dict]:
    """Os `recortes` já guardados, com a 4ª leitura (folha) só dos números de `faltam` que ficaram sem ela. Nada do que
    já foi lido é relido (23/12/2026: 3 a 20 minutos por documento refazendo Tesseract e código de barras). Número que
    nunca teve o 4º passo (contrato/ata/NF antes de 24/12, página de motor sem 3ª família) ganha o dele aqui."""
    out, folha, aberta = list(recortes), [], (None, None)
    com_4a = {(r["tipo"], r["norma"]) for r in recortes if r.get("passo") == 4}
    for tipo, norma in sorted(faltam - com_4a):
        n = next((int(k) for k, pg in sorted((e5.get("paginas") or {}).items(), key=lambda kv: int(kv[0]))
                  if linhas_com(pg, tipo, norma)), None)
        if n is not None:
            out.append({"tipo": tipo, "norma": norma, "pagina": n, "estado": "sem_leitor",
                        "familia_pedida": FAMILIA_VISAO, "passo": 4})
    if isinstance(leitor, LeitorVLM):            # de graça: lê também o que OUTRO 4º leitor leu e não confirmou
        quartas = [r for r in out if r.get("passo") == 4]
        com_local = {(r["tipo"], r["norma"]) for r in quartas
                     if r["estado"] == "sem_leitor" or str(r.get("motor") or "").startswith(MOTOR_LOCAL)}
        for k, n in sorted({(r["tipo"], r["norma"]): int(r["pagina"]) for r in quartas}.items()):
            if k in faltam and k not in com_local:
                out.append({"tipo": k[0], "norma": k[1], "pagina": n, "estado": "sem_leitor",
                            "familia_pedida": FAMILIA_VISAO, "passo": 4})
    for pos, r in sorted(enumerate(out), key=lambda x: int(x[1].get("pagina") or 0)):   # uma página por vez
        if r.get("passo") != 4 or r.get("estado") != "sem_leitor" or (r["tipo"], r["norma"]) not in faltam:
            continue
        n = int(r["pagina"])
        if aberta[0] != n:
            aberta = (n, next(i for _, i, _, _ in O._imagens(pdf, [n])))
        base = {"tipo": r["tipo"], "norma": r["norma"], "pagina": n}
        bbs = linhas_com((e5.get("paginas") or {}).get(str(n)) or {}, r["tipo"], r["norma"])
        folha.append((pos, base, [(bb, c) for bb in bbs if (c := recortar(aberta[1], bb)) is not None]))
    del aberta
    if folha:
        _ler_em_folha(leitor, folha, out)
    return out


_RX_CORTADO = re.compile(r"(?<![\d.,])0\d+[.,]\d")


def _duvidosa(texto: str, velho: dict, tipo: str) -> bool:
    """A leitura não serve para corrigir (24/12/2026, conferido nas correções do dia): valor que começa em zero é número
    cortado («071.83» virou 71,83); e se o número antigo aparece dentro dela, ele é de outra coisa e não erro de leitura
    (a data tirada do processo E-12/001/11/2015 foi trocada pela data ao lado)."""
    return bool(tipo == "valor" and _RX_CORTADO.search(texto)) or velho["literal"] in texto


def _unico(texto: str, tipo: str) -> dict | None:
    """O número deste tipo no texto, quando é UM só."""
    t = compactar(texto)
    achados = [x for x in P.extrair(t, tolerante=True) + _horas(t) if x["tipo"] == tipo]
    return achados[0] if len(achados) == 1 else None


_RX_CORRIDA = re.compile(r"\d(?:[\d.,/-]*\d)?")


def _trecho(texto: str, literal: str, novo: str, tipo: str) -> str | None:
    """O número INTEIRO impresso que contém `literal` (o que se troca por `novo`), ou None se há dúvida. 23/12/2026: em
    «1.240,441,947,45» o extrator lê só «240,44»; trocar esse pedaço deixava os restos em volta e estragava o texto.
    Valor: tantos dígitos quantos o novo (um a mais ou a menos só se o literal já é o número inteiro) e nenhum algarismo
    encostado, nem depois de espaço ou pontuação («4:393,71»). Data, processo e CNPJ têm formato completo: a hora ou outro
    número separado por espaço não atrapalha."""
    if texto.count(literal) != 1:
        return None
    i = texto.index(literal)
    if tipo in ("data", "processo", "cnpj"):
        antes, depois = texto[:i], texto[i + len(literal):]
        return None if re.search(r"\d[.,/]?$", antes) or re.match(r"[.,/]?\d", depois) else literal
    m = next((m for m in _RX_CORRIDA.finditer(texto) if m.start() <= i and i + len(literal) <= m.end()), None)
    if m is None or texto.count(m.group()) != 1 or re.search(r"\d[^\w\n]{0,2}$", texto[:m.start()]) \
            or re.match(r"[^\w\n]{0,2}\d", texto[m.end():]):
        return None
    inteiro = m.group()
    dif = abs(sum(ch.isdigit() for ch in inteiro) - sum(ch.isdigit() for ch in novo))
    return inteiro if dif <= (inteiro == literal) else None


def correcoes(pdf: Path, e5: dict, recortes: list[dict], faltam: set[tuple[str, str]], segundo) -> list[dict]:
    """Erro PROVADO do OCR: [{tipo, pagina, de, para, norma_de, norma_para, bbox, leituras, recorte_sha}].

    Só entra o número que a 4ª leitura (às cegas) leu diferente e que uma 2ª leitura, de OUTRO modelo e também às cegas,
    leu IGUAL à 4ª. E só onde não há dúvida do que trocar: uma linha, um número deste tipo nela e em cada leitura, e o
    literal uma única vez na página. Qualquer discordância ⇒ fica pendente, como sempre."""
    cand, aberta = [], (None, None)
    for r in recortes:
        if r.get("passo") != 4 or r.get("estado") != "nao_confere" or (r["tipo"], r["norma"]) not in faltam \
                or r.get("motor") == segundo.motor():          # o mesmo modelo não confirma a si próprio
            continue
        pg = (e5.get("paginas") or {}).get(str(r["pagina"])) or {}
        bbs = linhas_com(pg, r["tipo"], r["norma"])
        novo = _unico(r.get("texto") or "", r["tipo"])
        if len(bbs) != 1 or novo is None or "?" in (r.get("texto") or ""):
            continue
        linha = next(ln["texto"] for ln in pg["linhas"] if [float(v) for v in ln.get("bbox") or []] == bbs[0])
        velho = [x for x in P.extrair(linha, tolerante=True) if x["tipo"] == r["tipo"]]
        if len(velho) != 1 or velho[0]["norma"] != r["norma"]:
            continue
        if _duvidosa(r["texto"], velho[0], r["tipo"]):
            continue
        de = _trecho(pg.get("texto") or "", velho[0]["literal"], novo["literal"], r["tipo"])
        if de is None or _trecho(linha, velho[0]["literal"], novo["literal"], r["tipo"]) != de:
            continue
        n = int(r["pagina"])
        if aberta[0] != n:
            aberta = (n, next(i for _, i, _, _ in O._imagens(pdf, [n])))
        c = recortar(aberta[1], bbs[0])
        if c is not None:
            cand.append((r, de, novo, bbs[0], c, velho[0]))
    if not cand:
        return []
    del aberta
    O.soltar_paginas()
    lidos: dict[str, str] = {}
    try:
        for parte in segundo.ler_folha({hashlib.sha256(c.tobytes()).hexdigest(): c for *_, c, _ in cand}):
            lidos.update(parte)
    except LeitorIndisponivel as e:              # sem a 2ª leitura não há correção: o número segue pendente
        logger.warning("2ª leitura (%s) indisponível, %d número(s) seguem pendentes: %s", segundo.motor(), len(cand), e)
    out = []
    for r, de, novo, bb, c, velho in cand:
        sha = hashlib.sha256(c.tobytes()).hexdigest()
        outro = _unico(lidos.get(sha) or "", r["tipo"])
        if any((x["tipo"], x["norma_de"], x["pagina"]) == (r["tipo"], r["norma"], int(r["pagina"])) for x in out):
            continue                                 # já corrigido por outro par de leitores
        if outro is None or outro["norma"] != novo["norma"] or _duvidosa(lidos[sha], velho, r["tipo"]):
            continue
        out.append({"tipo": r["tipo"], "pagina": int(r["pagina"]), "de": de, "para": novo["literal"],
                    "norma_de": r["norma"], "norma_para": novo["norma"], "bbox": bb, "recorte_sha": sha,
                    "leituras": {r["motor"]: r["texto"], segundo.motor(): lidos[sha]}})
    return out


def recortes_das_correcoes(cor: list[dict]) -> list[dict]:
    """As duas leituras de cada correção como recortes que conferem o número NOVO (nível A no E6)."""
    return [{"tipo": x["tipo"], "norma": x["norma_para"], "pagina": x["pagina"], "estado": "confere", "motor": m,
             "bbox": x["bbox"], "texto": t, "recorte_sha": x["recorte_sha"], "correcao_de": x["norma_de"]}
            for x in cor for m, t in x["leituras"].items()]


def chaves_confirmadas(recortes: list[dict]) -> dict[str, set]:
    """{`recorte:<motor>`: {(tipo, norma)}} — conjunto re-derivado do TEXTO guardado do recorte (não do estado)."""
    out: dict[str, set] = {}
    for r in recortes:
        if r.get("motor") and confirma(r["tipo"], r["norma"], r.get("texto") or ""):
            out.setdefault(f"recorte:{r['motor']}", set()).add((r["tipo"], r["norma"]))
    return out


# ── leitores reais ─────────────────────────────────────────────────────────────────────────────────────────────
class LeitorRapidOCR:
    familia = "rapidocr"

    def __init__(self):
        self._ex = O.ExecutorCPU()

    def motor(self) -> str:
        return self._ex.motor().replace("(CPU)", "(CPU, recorte)")

    def ler_imagem(self, img) -> str:
        import numpy as np
        return self._ex.ler_img(np.ascontiguousarray(img)).texto


class LeitorTesseract:
    familia = "tesseract"

    def motor(self) -> str:
        import pytesseract
        return f"tesseract@{pytesseract.get_tesseract_version()} por psm6 (recorte)"

    def ler_imagem(self, img) -> str:
        import pytesseract
        return pytesseract.image_to_string(img, lang="por", config="--psm 6")


_CHAVES_VISAO = ("GEMINI_API_KEYS", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "NVIDIA_API_KEY", "CLOUDFLARE_API_TOKEN")


_RAIZ_PROJETO = Path(__file__).resolve().parents[3]


def trazer_chaves_visao(raiz: Path | None = None) -> list[str]:
    """Traz do `.env` do worker SÓ as chaves da cascata de visão (e a conta da Cloudflare), sem sobrescrever o ambiente.
    30/11/2026: o supervisor da VM-2 (systemd, `producao.env`) não carrega o `.env` — lá `visao_com_chave()` dava falso
    e o 4º passo (decisão do dono de 29/11) não rodava nos jobs do E6 que a VM-2 pegava. O it-campo já tinha a visão
    desde 29/11 19h30 (o boot carrega `~/.config/jfn/visao.env`). Não traz mais nada: o supervisor roda outros estágios
    no mesmo processo, e uma flag do `.env` mudaria o comportamento deles."""
    nomes = {*_CHAVES_VISAO, "CLOUDFLARE_ACCOUNT_ID"}
    try:
        linhas = ((raiz or _RAIZ_PROJETO) / ".env").read_text(encoding="utf-8-sig", errors="ignore").splitlines()
    except OSError:
        return []
    trazidas = []
    for linha in linhas:
        k, sep, v = linha.strip().partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if sep and k in nomes and v and not os.environ.get(k, "").strip():
            os.environ[k] = v
            trazidas.append(k)
    return trazidas


def visao_com_chave() -> bool:
    """Este nó tem chave de algum provedor da cascata de visão? (it-campo: pelo `~/.config/jfn/visao.env` do boot;
    VM-2/VM-1: pelo `.env` do worker, trazido por `trazer_chaves_visao`)"""
    if os.environ.get("JFN_VISAO_OFF", "").strip() == "1":
        return False
    from compliance_agent.llm import visao
    return any(os.environ.get(k, "").strip() for k in _CHAVES_VISAO) or visao.anthropic_autorizado()


def gpu_no_ar(timeout: float = 3.0) -> bool:
    """O servidor do Surya (vLLM) responde neste nó? 29/11/2026: o pacote instalado sem o servidor no ar derrubava o
    job do E6 (`SpawnError … not reachable at /health`). Sem servidor, a 3ª leitura fica `sem_leitor` (vai à visão)."""
    import urllib.request
    url = (os.environ.get("SURYA_INFERENCE_URL") or "").rstrip("/")
    if not url:
        return True                                  # sem servidor declarado: o worker do it-campo sobe o próprio
    base = url[:-3] if url.endswith("/v1") else url
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=timeout) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


class LeitorIndisponivel(RuntimeError):
    """O motor caiu no meio da leitura: o passo vira `sem_leitor` (declarado), nunca derruba o job."""


FAMILIA_VISAO = "visao"
_PROMPT_VISAO = ("Transcreva EXATAMENTE os caracteres desta imagem recortada de um documento (números, pontuação e "
                 "palavras), sem corrigir, completar nem comentar. Se um caractere estiver ilegível, escreva ?. "
                 "Responda só com a transcrição.")


class LeitorGPU:
    """3ª leitura na GPU do it-campo (Surya pelo `ocr.ExecutorGPU`, com a trava da GPU dele)."""
    familia = "gpu"

    def __init__(self):
        self._ex = O.ExecutorGPU()

    def motor(self) -> str:
        return self._ex.motor().replace("dpi", "recorte dpi")

    def ler_imagem(self, img) -> str:
        import numpy as np
        try:
            return self._ex.ler_img(np.ascontiguousarray(img)).texto
        except (OSError, RuntimeError, ImportError) as e:   # SpawnError do surya é RuntimeError
            raise LeitorIndisponivel(f"GPU: {type(e).__name__}: {str(e)[:160]}") from e


class LeitorVisao:
    """4º passo (dono 29/11/2026): IA GRÁTIS com visão (`llm/visao.descrever`: teto por processo, kill-switch
    JFN_VISAO_OFF, só provedor grátis). O prompt não leva o número esperado; quem decide é a igualdade literal."""
    familia = FAMILIA_VISAO

    def motor(self) -> str:
        return "visao-gratis (llm/visao)"

    def ler_imagem(self, img) -> str:
        import io

        from PIL import Image

        from compliance_agent.llm import visao
        buf = io.BytesIO()
        (img if isinstance(img, Image.Image) else Image.fromarray(img)).save(buf, format="PNG")
        r = visao.descrever(buf.getvalue(), _PROMPT_VISAO, max_tokens=120)
        if not r.get("ok"):              # 29/11: «sem provedor com chave» virava texto vazio = «não confere» (853×)
            raise LeitorIndisponivel(f"visão: {str(r.get('motivo') or 'sem resposta')[:160]}")
        return str(r.get("texto") or "")


_PROMPT_FOLHA = ("Cada faixa desta imagem é um recorte de documento, com um rótulo vermelho #n à esquerda. Transcreva "
                 "EXATAMENTE os caracteres de cada faixa (números, pontuação e palavras), sem corrigir, completar nem "
                 "comentar. Caractere ilegível: escreva ?. Responda uma linha por faixa, no formato: #n: transcrição")
MODELO_FOLHA = "claude-sonnet-5-6"
MODELO_CORRECAO = "claude-opus-5-6"   # 2ª leitura às cegas, só para CORRIGIR o OCR (`correcoes`)
FOLHA_PX = 1500                   # lado da folha: acima disto a imagem é reduzida antes de o modelo ver


class LeitorFolha:
    """4º passo pela ASSINATURA, vários recortes por chamada (22/12/2026: 72% dos números pendentes nunca tiveram a 4ª
    leitura — cota grátis esgotada — e seguravam 2.605 processos). Piloto às cegas, 163 recortes: Sonnet 5.6 leu igual
    100 de 100 já confirmados e 55 de 63 pendentes, e recusou erro real do OCR; o Haiku 5.5 errou 4 e trocou faixas."""
    familia = FAMILIA_VISAO

    def __init__(self, modelo: str = MODELO_FOLHA):
        self.modelo = modelo

    def motor(self) -> str:
        return f"visao-folha {self.modelo} (assinatura)"

    def ler_folha(self, recortes: dict):
        """{sha: imagem} → um {sha: texto} por folha lida."""
        from compliance_agent.llm import claude_motor as M
        for png, shas in _folhas(recortes):
            r = M.pensar("ocr_visao", _PROMPT_FOLHA, modelo=self.modelo, imagens=(png,), backend="cli",
                         sistema="Você transcreve imagens de documentos.", timeout=300, espera=600)
            if r is None:
                raise LeitorIndisponivel(f"visão (assinatura): {M.ultimo_motivo[:160]}")
            lido = {int(m[1]): m[2].strip() for m in re.finditer(r"^#(\d+):(.*)$", r.texto, re.M)}
            yield {s: lido[n] for n, s in enumerate(shas, 1) if n in lido}


ENV_VLM_URL = "JFN_OCR_VLM_URL"
MOTOR_LOCAL = "visao-local"
VLM_LOTE = 16               # o mesmo teto do servidor
VLM_NA_ORDEM = ("paddleocr-vl", "glm-ocr")


def _vlm_url() -> str:
    return (os.environ.get(ENV_VLM_URL) or "http://127.0.0.1:8793").rstrip("/")


def vlm_no_ar(timeout: float = 3.0) -> dict[str, str]:
    """{motor: versão} do leitor de recortes local (`deploy/itcampo/ocr_gpu/vlm_servidor.py`); {} se este nó não o tem."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"{_vlm_url()}/saude", timeout=timeout) as r:
            return dict(json.loads(r.read().decode()).get("motores") or {})
    except (OSError, ValueError):
        return {}


@contextlib.contextmanager
def vez_na_placa(sozinho: bool = False):
    """Entre processos: os lotes dos documentos entram JUNTOS (o servidor os reúne) e a prova de versão nova
    (`tools.atualizar_ocr`, `sozinho`) fica com a placa só para ela — em 24/12/2026 o modelo dela estourou os 8 GB com o da
    produção. A porta impede que a fila de documentos, que nunca para, deixe a prova esperando para sempre."""
    import fcntl
    import tempfile
    base, modo = Path(tempfile.gettempdir()), fcntl.LOCK_EX if sozinho else fcntl.LOCK_SH
    with (base / "jfn-ocr-vlm.porta").open("a") as porta, (base / "jfn-ocr-vlm.lock").open("a") as trava:
        fcntl.flock(porta, modo)
        fcntl.flock(trava, modo)
        if not sozinho:
            fcntl.flock(porta, fcntl.LOCK_UN)
        yield


class LeitorVLM:
    """4º passo LOCAL e de graça (24/12/2026, dono: «não é pra usar cota no OCR de jeito algum se há algo gratuito»): um
    modelo aberto na GPU do it-campo. Ele não recebe o número esperado; quem decide é a igualdade literal. `segundo` é o
    outro modelo, que lê só o que este não confirmou (cabe um na placa por vez)."""
    familia = FAMILIA_VISAO

    def __init__(self, nome: str, versao: str, segundo: "LeitorVLM | None" = None):
        self.nome, self.versao, self.segundo = nome, versao, segundo

    def motor(self) -> str:
        return f"{MOTOR_LOCAL} {self.versao} (GPU it-campo)"

    def ler_folha(self, recortes: dict):
        """{sha: imagem} → {sha: texto}, de `VLM_LOTE` em `VLM_LOTE`, os de tamanho parecido juntos (o lote anda no passo do
        maior)."""
        import base64
        import io

        from PIL import Image
        ordem = sorted(recortes, key=lambda s: recortes[s].size)
        for k in range(0, len(ordem), VLM_LOTE):
            sinal_de_vida.pulsar()
            shas, pngs = ordem[k:k + VLM_LOTE], []
            for sha in shas:
                buf = io.BytesIO()
                Image.fromarray(recortes[sha]).save(buf, format="PNG")
                pngs.append(base64.b64encode(buf.getvalue()).decode())
            # a vez é do LOTE, não do documento: um de mil números não segura os outros (a troca de modelo custa ~2 s)
            with vez_na_placa():
                textos = self._pedir(pngs)
            yield {s: _uma_linha(t) for s, t in zip(shas, textos, strict=True)}

    def _pedir(self, pngs: list[str]) -> list[str]:
        import json
        import urllib.request
        req = urllib.request.Request(f"{_vlm_url()}/ler?motor={self.nome}", data=json.dumps({"imagens": pngs}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                textos = [str(t) for t in json.loads(r.read().decode())["textos"]]
            if len(textos) != len(pngs):
                raise ValueError(f"{len(textos)} textos para {len(pngs)} imagens")
            return textos
        except (OSError, ValueError, KeyError) as e:
            raise LeitorIndisponivel(f"leitor local {self.nome}: {type(e).__name__}: {str(e)[:120]}") from e


def soltar_vlm() -> None:
    """Pede ao leitor local que devolva a memória da placa; fora do ar, não há o que soltar."""
    import urllib.request
    try:
        urllib.request.urlopen(urllib.request.Request(f"{_vlm_url()}/soltar", data=b""), timeout=60).close()
    except OSError as e:
        logger.info("leitor local sem resposta ao /soltar: %s", e)


def leitor_vlm() -> LeitorVLM | None:
    """O leitor local deste nó, com o segundo modelo pendurado nele; None se o servidor não responde."""
    achados, leitor = vlm_no_ar(), None
    for nome in reversed(VLM_NA_ORDEM):
        if nome in achados:
            leitor = LeitorVLM(nome, achados[nome], leitor)
    return leitor


def _uma_linha(texto: str) -> str:
    """Vírgula decimal lida como ponto volta a ser vírgula, como no leitor principal; a leitura ocupa uma linha só."""
    from tools.sei_ocr_reserva import corrigir
    return corrigir(" ".join(texto.split()))


def _folhas(recortes: dict):
    """(PNG, [sha de cada faixa]) — faixas empilhadas, numeradas em cada folha."""
    import io

    from PIL import Image, ImageDraw, ImageFont
    fonte = ImageFont.load_default(size=30)
    faixas = []
    for sha, c in recortes.items():
        im = Image.fromarray(c).convert("RGB")
        e = min(1.0, (FOLHA_PX - 110) / im.width, (FOLHA_PX - 20) / im.height, max(90 / im.height, 0.5))
        faixas.append((sha, im.resize((max(1, int(im.width * e)), max(1, int(im.height * e))), Image.LANCZOS)))
    while faixas:
        n, alt = 0, 0
        while n < len(faixas) and (n == 0 or alt + max(faixas[n][1].height, 36) + 14 <= FOLHA_PX):
            alt += max(faixas[n][1].height, 36) + 14
            n += 1
        tela, y = Image.new("RGB", (FOLHA_PX, alt), "white"), 0
        d = ImageDraw.Draw(tela)
        for i, (_, im) in enumerate(faixas[:n], 1):
            d.text((6, y + 4), f"#{i}", fill="red", font=fonte)
            tela.paste(im, (100, y + 4))
            y += max(im.height, 36) + 14
            d.line((0, y - 4, FOLHA_PX, y - 4), fill="#bbbbbb")
        buf = io.BytesIO()
        tela.save(buf, format="PNG")
        yield buf.getvalue(), [s for s, _ in faixas[:n]]
        faixas = faixas[n:]


def leitores_do_no() -> dict[str, Leitor]:
    """Os leitores de recorte que este nó tem (sem o pacote, a família fica de fora: `sem_leitor`, declarado)."""
    from importlib.util import find_spec
    out: dict[str, Leitor] = {}
    if find_spec("rapidocr") is not None:
        out["rapidocr"] = LeitorRapidOCR()
    if find_spec("pytesseract") is not None:
        from compliance_agent.sei import ocr_docs
        if ocr_docs._tesseract_ok():
            out["tesseract"] = LeitorTesseract()
    if find_spec("surya") is not None and os.environ.get("JFN_RECORTE_GPU", "1") != "0" and gpu_no_ar():
        out["gpu"] = LeitorGPU()
    if os.environ.get("JFN_RECORTE_VISAO", "1") != "0":
        trazer_chaves_visao()
    if os.environ.get("JFN_RECORTE_VISAO", "1") != "0" and visao_com_chave():
        out[FAMILIA_VISAO] = LeitorVisao()
    if os.environ.get("JFN_OCR_VISAO_ASSINATURA", "0") == "1":
        out[FAMILIA_VISAO] = LeitorFolha()
    if vlm := leitor_vlm():       # o local vence a IA da internet (teto diário) e a assinatura, mesmo ligada
        out[FAMILIA_VISAO] = vlm
    return out
