# -*- coding: utf-8 -*-
"""Conferência por RECORTE do número crítico (plano mestre v2 §7 "conferência por recorte"; item O3.6).

O número que o OCR leu (valor, CNPJ, data, nº de processo) é procurado nas LINHAS do lateral do E5; a bbox da linha
que o contém é recortada da MESMA renderização (`ocr._imagens`, 200 dpi), com margem e ampliação, e relida por um
motor de OUTRA FAMÍLIA que a do motor que leu a página (Surya/GPU ⇒ RapidOCR; RapidOCR ⇒ Tesseract; Tesseract ⇒
RapidOCR). Só confirma se o número normalizado (`ocr_ia_prova.extrair(tolerante=True)`) sair IGUAL do recorte: é uma
leitura independente, focada no ponto onde o número está — fonte `recorte:<motor>` de NÍVEL A no E6.

Fora do recorte (declarado, não "confirmado por omissão"):
  · tipos que dependem de palavra-chave fora da linha (NF, contrato, ata) — ficam com as outras fontes;
  · QUANTIDADE: o `ocr_ia_prova` não extrai quantidade (é coluna de tabela; extrator por regex fabricaria o sinal);
  · número sem linha que o contenha inteiro (quebrado entre linhas) ou bbox fora da página: `sem_bbox`.

Puro sobre um leitor injetável (`Leitor`): os testes usam um falso; o real é RapidOCR/Tesseract da casa.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Protocol

from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.sei import ocr_ia_prova as P

TIPOS_RECORTE = ("valor", "cnpj", "data", "processo")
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


def _lidos(texto: str) -> set[tuple[str, str]]:
    return {(y["tipo"], y["norma"]) for y in P.extrair(compactar(texto), tolerante=True)}


def linhas_com(pagina: dict, tipo: str, norma: str) -> list[list[float]]:
    """bboxes das linhas do E5 cujo texto, sozinho, contém o número (mesma extração do E6)."""
    out = []
    for ln in pagina.get("linhas") or []:
        bb = ln.get("bbox") or []
        if len(bb) != 4:
            continue
        if any((x["tipo"], x["norma"]) == (tipo, norma) for x in P.extrair(ln.get("texto") or "", tolerante=True)):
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
                if (base["tipo"], base["norma"]) in _lidos(txt):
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
    """O 4º passo de todos os números do documento, com cada recorte lido uma vez. Mesma regra do passo a passo: só
    `confere` com o número igual no texto lido. Leitor fora do ar no meio: o que faltou fica `sem_leitor`."""
    unicos = {hashlib.sha256(c.tobytes()).hexdigest(): c for _, _, cs in folha for _, c in cs}
    lidos: dict[str, str] = {}
    motivo = "a folha voltou sem esta faixa"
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
                        "estado": "confere" if (base["tipo"], base["norma"]) in _lidos(lidos[sha]) else "nao_confere"}
            if r["estado"] == "confere":
                break
        out[pos] = r


def chaves_confirmadas(recortes: list[dict]) -> dict[str, set]:
    """{`recorte:<motor>`: {(tipo, norma)}} — conjunto re-derivado do TEXTO guardado do recorte (não do estado)."""
    out: dict[str, set] = {}
    for r in recortes:
        if r.get("estado") != "confere":
            continue
        if (r["tipo"], r["norma"]) in _lidos(r.get("texto") or ""):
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
FOLHA_PX = 1500                   # lado da folha: acima disto a imagem é reduzida antes de o modelo ver


class LeitorFolha:
    """4º passo pela ASSINATURA, vários recortes por chamada (22/12/2026: 72% dos números pendentes nunca tiveram a 4ª
    leitura — cota grátis esgotada — e seguravam 2.605 processos). Piloto às cegas, 163 recortes: Sonnet 5.6 leu igual
    100 de 100 já confirmados e 55 de 63 pendentes, e recusou erro real do OCR; o Haiku 5.5 errou 4 e trocou faixas."""
    familia = FAMILIA_VISAO

    def motor(self) -> str:
        return f"visao-folha {MODELO_FOLHA} (assinatura)"

    def ler_folha(self, recortes: dict):
        """{sha: imagem} → um {sha: texto} por folha lida."""
        from compliance_agent.llm import claude_motor as M
        for png, shas in _folhas(recortes):
            r = M.pensar("ocr_visao", _PROMPT_FOLHA, modelo=MODELO_FOLHA, imagens=(png,), backend="cli",
                         sistema="Você transcreve imagens de documentos.", timeout=300, espera=600)
            if r is None:
                raise LeitorIndisponivel(f"visão (assinatura): {M.ultimo_motivo[:160]}")
            lido = {int(m[1]): m[2].strip() for m in re.finditer(r"^#(\d+):(.*)$", r.texto, re.M)}
            yield {s: lido[n] for n, s in enumerate(shas, 1) if n in lido}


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
    return out
