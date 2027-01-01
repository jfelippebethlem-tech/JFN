# -*- coding: utf-8 -*-
"""OCR de documentos DIGITALIZADOS do SEI (scan PDF / imagem) — helper STANDALONE.

Por que existe
--------------
Documentos do SEI podem ser DIGITALIZADOS (PDF-imagem / scan). Esses NÃO têm texto
extraível: a leitura via ``innerText`` do browser (ou via extração nativa de PDF) volta
vazia. Este módulo lê esses casos por OCR — degradando HONESTO: se a lib/binário de OCR
não estiver disponível, retorna "" e loga um aviso (NUNCA inventa texto).

Estratégia (LEVE — VM 2 vCPU / 7,8 GB / sem swap)
------------------------------------------------
1. PDF: extrai o texto NATIVO primeiro (PyMuPDF/``fitz`` se instalado; senão pdfminer.six).
   Se o texto for vazio/ínfimo (heurística ``eh_escaneado``) → é SCAN → renderiza as
   páginas em imagem (PyMuPDF, ou poppler ``pdftoppm`` via subprocess) e roda OCR
   (pytesseract). Limita a ``MAX_PAGINAS_OCR`` páginas para não estourar memória/CPU.
2. Imagem (png/jpg/...): OCR direto (pytesseract).

Lazy-import das libs PESADAS (fitz/pytesseract/cv2) DENTRO das funções: se faltar lib, o
``import compliance_agent.sei.ocr_docs`` continua funcionando (degrada na chamada).

Dependências
------------
- pytesseract + binário ``tesseract`` (apt install tesseract-ocr tesseract-ocr-por) — OCR.
- pdfminer.six (extração nativa) OU PyMuPDF/``fitz`` (extração + render, mais rápido).
- Para renderizar scan→imagem sem fitz: poppler-utils (``pdftoppm``) + Pillow.
- opcional: opencv-python-headless + numpy (pré-processamento, melhora OCR de scan ruim).
NÃO usar torch/easyocr (pesado demais p/ esta VM).

PONTO DE WIRING (NÃO feito aqui — só documentado)
------------------------------------------------
Em ``tools/sei_reader.py::ler_processo``, no loop ``for doc in dump["documentos"]`` que
monta ``conteudo_documentos`` (~linha 216), quando o ``innerText`` do doc vier vazio/curto
(``not t or len(t) <= 50``) o doc é provavelmente um SCAN. Wiring sugerido:

    from compliance_agent.sei.ocr_docs import ocr_documento
    ...
    if not t or len(t) <= 50:
        # baixar o PDF/imagem do doc (mesma sessão/cookies do Playwright) e dar OCR
        pdf_bytes = await _baixar_doc(pg, doc["url"])   # helper a criar no sei_reader
        texto_ocr = ocr_documento(pdf_bytes)             # síncrono; rode em executor se preciso
        if texto_ocr:
            docs_txt.append({"doc": (doc.get("texto") or "")[:80],
                             "conteudo": texto_ocr, "_ocr": True})

(OCR é síncrono e CPU-bound; num contexto async convém envolver em
``loop.run_in_executor`` para não bloquear o event loop.)
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import http.client
import urllib.request
from pathlib import Path
from typing import Optional, Union

log = logging.getLogger(__name__)

Fonte = Union[str, Path, bytes]

# Limite de páginas para OCR (proteção de CPU/memória nesta VM sem swap).
# CONTROLE POR ORÇAMENTO DE TEMPO (não por nº de páginas). O OCR de scan roda página a
# página, acumula cada uma, e PARA LIMPO quando o orçamento acaba — declarando quantas
# páginas ficaram. Sem acoplamento cap×timeout (a fonte de erro do design antigo): um
# único botão (OCR_BUDGET_S) manda, nada é perdido, nada é cancelado no meio. O cap de
# páginas vira só uma trava de segurança anti-runaway (memória já é bounded pelo page-a-page).
OCR_BUDGET_S = int(os.environ.get("OCR_BUDGET_S", "300"))
MAX_PAGINAS_OCR = int(os.environ.get("MAX_PAGINAS_OCR", "300"))   # trava anti-runaway
# Abaixo de ~40 chars úteis por página, consideramos a página um scan (sem texto nativo).
MIN_CHARS_POR_PAGINA = 40
# Abaixo disso o OCR da página é "fraco" e vale reconferir sem pré-processamento.
_MIN_OCR_UTIL = 60


def eh_escaneado(texto_extraido: str, n_paginas: int) -> bool:
    """Heurística HONESTA: o documento parece um scan (sem texto nativo)?

    Considera scan quando a densidade de caracteres ÚTEIS por página fica abaixo de
    ``MIN_CHARS_POR_PAGINA``. Texto vazio/só-espaço → scan. ``n_paginas`` é saneado para
    >= 1 (evita divisão por zero e trata "documento de página única").
    """
    n = max(int(n_paginas or 0), 1)
    uteis = len((texto_extraido or "").strip())
    return (uteis / n) < MIN_CHARS_POR_PAGINA


# --------------------------------------------------------------------------- #
# Infra interna (lazy-import das libs pesadas)
# --------------------------------------------------------------------------- #
def _carregar_bytes(fonte: Fonte) -> tuple[Optional[bytes], Optional[str]]:
    """Normaliza ``fonte`` para (bytes, sufixo). Sufixo só quando vem de caminho."""
    if isinstance(fonte, bytes):
        return fonte, None
    if isinstance(fonte, (str, Path)):
        p = Path(fonte)
        if not p.exists():
            log.warning("ocr_documento: arquivo não encontrado: %s", fonte)
            return None, None
        return p.read_bytes(), p.suffix.lower()
    log.warning("ocr_documento: tipo de fonte não suportado: %s", type(fonte))
    return None, None


def _eh_pdf(dados: bytes, sufixo: Optional[str]) -> bool:
    if sufixo == ".pdf":
        return True
    if sufixo in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"}:
        return False
    # Sem sufixo confiável (bytes): assina pelo magic number do PDF.
    return dados[:5] == b"%PDF-"


def _tesseract_ok() -> bool:
    """pytesseract importável E binário tesseract no PATH?"""
    # 1 fio por página: mesmo resultado que 4, mais rápido e com ~4× menos CPU (medido em 22/12/2026 no it-campo)
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    try:
        import pytesseract  # noqa: F401
    except Exception as exc:  # pragma: no cover - ambiente sem a lib
        log.warning("ocr_documento: pytesseract indisponível (%s) — OCR desabilitado", exc)
        return False
    if shutil.which("tesseract") is None:
        log.warning("ocr_documento: binário 'tesseract' não está no PATH — OCR desabilitado")
        return False
    return True


def _preprocess_para_ocr(img):
    """Pré-processa imagem (grayscale + threshold adaptativo) p/ melhorar OCR de scan.

    Reusa a ideia do ``compliance_agent/captcha_solver.py``. Se opencv/numpy faltarem,
    devolve a imagem original (OCR ainda funciona, só menos robusto).
    """
    try:
        import cv2
        import numpy as np
    except Exception:
        return img
    arr = np.array(img)
    if arr.ndim == 3:
        arr = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    arr = cv2.adaptiveThreshold(
        arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10
    )
    return arr


def _ocr_gpu(img) -> str:
    """OCR por IA na GPU do it-campo (Surya 2.5 via `deploy/itcampo/ocr_gpu/ocr_servico.py`). Só existe onde
    `JFN_OCR_GPU_URL` está definida; qualquer falha devolve '' e o Tesseract assume. Gabarito de 18/11/2026 (79
    páginas): valores em R$ 99,7% (Tesseract 78,0%), datas 100% (89,8%), CNPJ 95,7% (92,5%)."""
    url = os.environ.get("JFN_OCR_GPU_URL")
    if not url:
        return ""
    try:
        from PIL import Image
        import io
        im = img if isinstance(img, Image.Image) else Image.fromarray(img)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "PNG")
        req = urllib.request.Request(url, data=buf.getvalue(), method="POST", headers={"Content-Type": "image/png"})
        with urllib.request.urlopen(req, timeout=float(os.environ.get("JFN_OCR_GPU_TIMEOUT", "180"))) as r:
            return r.read().decode("utf-8", "replace")
    except (OSError, ValueError, http.client.HTTPException) as exc:   # GPU fora do ar não pode parar a captura
        log.warning("ocr: GPU indisponível (%s) — Tesseract", type(exc).__name__)
        return ""


def _ocr_pil(img, lang: str) -> str:
    """OCR de UMA imagem: GPU do it-campo quando configurada (`_ocr_gpu`); senão (ou se ela falhar), Tesseract."""
    saida = _ocr_gpu(img)
    if len(saida.strip()) >= _MIN_OCR_UTIL:
        return saida
    return _ocr_tesseract(img, lang)


def _ocr_tesseract(img, lang: str) -> str:
    """OCR de UMA imagem PIL/ndarray via pytesseract (assume _tesseract_ok já checado).

    O pré-processamento AJUDA em scan sujo e ATRAPALHA em scan claro: numa NF real
    (2480×3508) o threshold adaptativo levou 2.272 caracteres a ZERO. Por isso o
    resultado é o MELHOR DOS DOIS — mesmo idioma de `ocr_documento`, que já devolve
    "ocr or texto_nativo". A 2ª passada só roda quando a 1ª veio fraca, então o
    custo extra é pago apenas nos casos em que o pré-processamento falhou.
    """
    return _ocr_tesseract_lido(img, lang)[0]


def _para_tesseract(img):
    """A imagem sem o rótulo de formato que o pytesseract recusa. 1º/01/2027: foto de celular («MPO», um JPEG com duas imagens) dava
    TypeError e derrubava a captura do processo inteiro."""
    if not (formato := getattr(img, "format", None)):
        return img
    import pytesseract
    if formato in pytesseract.pytesseract.SUPPORTED_FORMATS:
        return img
    return img.convert("RGB").copy()          # a cópia não leva o rótulo: vai como PNG


def _ocr_tesseract_lido(img, lang: str) -> tuple:
    """(texto, imagem que deu o texto, idioma) — o `_ocr_tesseract` dizendo QUAL das duas imagens (a pré-processada ou
    a crua) venceu, para a bbox sair da MESMA imagem do texto (E5, O8.5: o texto vinha da pré-processada e a bbox da
    crua, vazia ⇒ página com texto e sem bbox). Mesmo resultado de texto do `_ocr_tesseract`."""
    import pytesseract

    img = _para_tesseract(img)
    alvo = _preprocess_para_ocr(img)
    try:
        saida = pytesseract.image_to_string(alvo, lang=lang) or ""
        if len(saida.strip()) < _MIN_OCR_UTIL and alvo is not img:
            cru = pytesseract.image_to_string(img, lang=lang) or ""
            if len(cru.strip()) > len(saida.strip()):
                log.debug("ocr: pré-processamento piorou (%d → %d chars) — usando original",
                          len(saida.strip()), len(cru.strip()))
                return cru, img, lang
        return saida, alvo, lang
    except pytesseract.TesseractError as exc:
        # ex.: traineddata do idioma ausente → tenta o default ('eng') uma vez.
        if lang != "eng":
            log.warning("ocr_documento: idioma '%s' falhou (%s) — tentando 'eng'", lang, exc)
            try:
                return pytesseract.image_to_string(alvo) or "", alvo, "eng"
            except Exception as exc2:  # pragma: no cover
                log.warning("ocr_documento: OCR falhou também em 'eng' (%s)", exc2)
                return "", alvo, "eng"
        log.warning("ocr_documento: OCR falhou (%s)", exc)
        return "", alvo, lang


# --------------------------------------------------------------------------- #
# Extração de PDF
# --------------------------------------------------------------------------- #
def _texto_nativo_pdf(dados: bytes) -> tuple[str, int]:
    """Texto NATIVO do PDF + nº de páginas. Tenta fitz; cai p/ pdfminer; senão ('', 0)."""
    # 1) PyMuPDF / fitz (rápido) — opcional.
    try:
        import pymupdf as fitz  # PyMuPDF

        with fitz.open(stream=dados, filetype="pdf") as doc:
            n = doc.page_count
            partes = [doc.load_page(i).get_text() or "" for i in range(n)]
        return "\n".join(partes), n
    except ImportError as exc:
        log.warning("PyMuPDF (fitz) ausente — extração de texto PDF degrada silenciosamente: %s", exc)
    except Exception as exc:
        log.warning("ocr_documento: fitz falhou ao ler PDF (%s) — tentando pdfminer", exc)

    # 2) pdfminer.six (puro Python) — fallback.
    try:
        from io import BytesIO

        from pdfminer.high_level import extract_text
        from pdfminer.pdfpage import PDFPage

        texto = extract_text(BytesIO(dados)) or ""
        n = sum(1 for _ in PDFPage.get_pages(BytesIO(dados)))
        return texto, max(n, 1)
    except ImportError:
        log.warning("ocr_documento: nem fitz nem pdfminer disponíveis — sem extração nativa de PDF")
        return "", 0
    except Exception as exc:
        log.warning("ocr_documento: pdfminer falhou ao ler PDF (%s)", exc)
        return "", 0


def _iter_paginas_pdf(dados: bytes, max_paginas: int):
    """Rende as páginas UMA POR VEZ (memória bounded). fitz preferido; se faltar,
    cai para _render_paginas_pdf (lista) e itera sobre ela (mesma cobertura)."""
    try:
        import pymupdf as fitz
        from PIL import Image
        with fitz.open(stream=dados, filetype="pdf") as doc:
            for i in range(min(doc.page_count, max_paginas)):
                pix = doc.load_page(i).get_pixmap(dpi=200)
                yield Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return
    except ImportError:
        pass
    except (RuntimeError, ValueError, OSError, TypeError) as exc:
        log.warning("ocr_documento: render página-a-página via fitz falhou (%s) — poppler", exc)
    yield from _render_paginas_pdf(dados, max_paginas)


def _render_paginas_pdf(dados: bytes, max_paginas: int):
    """Renderiza páginas do PDF em imagens PIL. Tenta fitz; cai p/ poppler (pdftoppm).

    Retorna lista de imagens PIL (vazia se não houver como renderizar).
    """
    imagens = []

    # 1) fitz: render direto em pixmap → PIL.
    try:
        import pymupdf as fitz
        from PIL import Image

        with fitz.open(stream=dados, filetype="pdf") as doc:
            for i in range(min(doc.page_count, max_paginas)):
                pix = doc.load_page(i).get_pixmap(dpi=200)
                imagens.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        return imagens
    except ImportError as exc:
        log.warning("PyMuPDF (fitz) ausente — rasterização p/ OCR degrada silenciosamente: %s", exc)
    except Exception as exc:
        log.warning("ocr_documento: render via fitz falhou (%s) — tentando poppler", exc)

    # 2) poppler: pdftoppm via subprocess + Pillow.
    if shutil.which("pdftoppm") is None:
        log.warning(
            "ocr_documento: scan detectado mas sem renderizador "
            "(instale PyMuPDF OU poppler-utils) — OCR de PDF-imagem indisponível"
        )
        return imagens
    try:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "in.pdf"
            pdf_path.write_bytes(dados)
            prefixo = Path(tmp) / "pg"
            subprocess.run(
                ["pdftoppm", "-r", "200", "-png", "-l", str(max_paginas),
                 str(pdf_path), str(prefixo)],
                check=True, capture_output=True, timeout=120,
            )
            for png in sorted(Path(tmp).glob("pg*.png")):
                imagens.append(Image.open(png).convert("RGB"))
        return imagens
    except Exception as exc:
        log.warning("ocr_documento: render via poppler falhou (%s)", exc)
        return imagens


# --------------------------------------------------------------------------- #
# API pública
# --------------------------------------------------------------------------- #
def liberar_memoria_pdf() -> None:
    """Devolve ao sistema o que o último PDF ocupou. Para laços longos de captura (centenas de anexos por processo).

    O MuPDF guarda páginas/imagens decodificadas num cache global (até 256 MB) e a glibc não devolve sozinha o
    que os PDFs e as páginas a 200 dpi ocuparam. Medido no it-campo em 14/11/2026 sobre 250 PDFs (181 MB) de um
    processo real: pico de RSS 0,58 GB sem liberar, 0,25 só com `store_shrink`, 0,37 só com `malloc_trim`, 0,10
    com os dois — ao custo de 0,03 s por documento. Com ~13 sessões no nó, é a memória de 3 a 4 sessões."""
    try:
        import pymupdf as fitz
        fitz.TOOLS.store_shrink(100)
    except (ImportError, AttributeError, RuntimeError) as exc:
        log.debug("liberar_memoria_pdf: store_shrink indisponível: %s", exc)
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError) as exc:           # libc sem malloc_trim (não-glibc): segue sem
        log.debug("liberar_memoria_pdf: malloc_trim indisponível: %s", exc)


# Documento MISTO (23/11/2026): a decisão de OCR era do documento inteiro — média ≥ 40 caracteres por página e o
# texto nativo voltava sozinho, sem as páginas escaneadas do meio (capa digitada + nota fiscal escaneada). Página
# escaneada = sem camada de texto (< MIN_CHARS_POR_PAGINA) E com imagem cobrindo ≥ 35% dela (o mesmo critério de
# `tools/sei_arquivar._pagina_com_imagem_grande`); logotipo em página digitada não conta. OCR_PAGINAS_MISTAS=0 desliga.
_FRACAO_IMAGEM_PAGINA = 0.35

# 26/12/2026 MEDIDO: em 201 de 6.000 documentos com página «nativa» curta, 22.699 páginas eram folha digitalizada (contrato,
# proposta, nota fiscal, mapa de preços) cujo único texto era o rodapé que o SEI põe ao exportar: «Proposta X (124365940)
# SEI SEI-080002/031709/2025 / pg. 2191». Passava de 40 letras, era «nativa» e ninguém lia a folha. O mesmo vale para o
# envelope da DocuSign e para o cabeçalho do navegador na nota fiscal impressa como figura.
_RX_MOLDURA = re.compile(
    r"^[^\n]*\bSEI\s+(?:SEI-?)?\s*(?:E-)?\d[\d/.]{8,}(?:[ \t]*/)?(?:[ \t]*p(?:g\.?)?[ \t]*\d*)?[ \t]*(?=\n|\Z)"
    r"|^[^\n]*\bEnvelope ID:[ \t]*[0-9A-F-]{30,}|^[ \t]*\d\d/\d\d/\d{2,4},? \d\d:\d\d\b[^\n]*|^[ \t]*https?://[^\n]*|^[ \t]*\d+/\d+[ \t]*$",
    re.M | re.I)
# ↑ as duas primeiras presas ao começo da linha (29/12/2026): soltas, cada posição relia a linha inteira, e um CSV de 38 MB
#   levava 1 s por página só aqui (texto morto por tempo, rc=124)
FRACAO_FOLHA, MAX_CARIMBO = 0.9, 220         # figura na folha inteira com poucas letras por cima: atesto, assinatura, etiqueta


# 30/12/2026 MEDIDO em 143.661 documentos: a chancela eletrônica do CREA (227 a 238 letras), da junta comercial, do cartório e do
# registro civil passava do teto de 220, e a folha digitalizada por baixo era «nativa»: ninguém lia o atestado de capacidade
# técnica nem o contrato social. Cada trecho tem começo e fim próprios e tamanho limitado: texto de verdade fica.
_RX_CARIMBO = re.compile(
    r"Documento assinado digitalmente\. Verificação em: https?://docflow\.crea-[^\n]*"
    r"|^Este documento foi assinado digitalmente por [^\n]{3,90}$"
    r"|Junta Comercial do Estado[^\n]{0,40}\n(?:(?!Junta Comercial)[\s\S]){0,500}?CERTIFICO O ARQUIVAMENTO"
    r"(?:(?!Junta Comercial)[\s\S]){0,600}?Pag\. ?\d+/\d+"
    r"|(?:Junta Comercial[^\n]{0,60}\s+(?:Distrito Federal\s+)?)?Certifico (?:o )?registro sob o nº(?:(?!Certifico )[\s\S]){0,900}?"
    r"(?:p[áa]g\. ?\d+/\d+|jucesponline\.sp\.gov\.br\.?)"
    r"|O presente documento digital foi conferido com o original[\s\S]{0,800}?Provimento nº 100/2020 CNJ[^\n]*"
    r"|Este documento foi registrado e assinado digitalmente pelo Registro Civil[\s\S]{0,330}?fl\.: ?\d+/\d+"
    r"|Documento Autenticado Digital\w+ de acordo com os artigos[\s\S]{0,900}?\bTJPB\b",
    re.M)


def texto_proprio(texto: str) -> str:
    """O texto que é da folha: sem o rodapé do SEI, o envelope da DocuSign, o cabeçalho do navegador e a chancela eletrônica."""
    return _RX_MOLDURA.sub("", _RX_CARIMBO.sub("", texto or "")).strip()


def paginas_escaneadas(dados: bytes) -> list[int]:
    """Índices (0-based) das páginas sem camada de texto e com imagem grande. [] se não houver ou se o PDF não abrir."""
    try:
        import pymupdf as fitz
        with fitz.open(stream=dados, filetype="pdf") as doc:
            out = []
            for i in range(doc.page_count):
                pg = doc.load_page(i)
                chars = len(texto_proprio(pg.get_text() or ""))
                if chars >= MAX_CARIMBO:
                    continue
                piso = (_FRACAO_IMAGEM_PAGINA if chars < MIN_CHARS_POR_PAGINA else FRACAO_FOLHA) * abs(pg.rect)
                if any(abs(fitz.Rect(im["bbox"])) >= piso for im in pg.get_image_info()):
                    out.append(i)
            return out
    except ImportError:
        return []
    except (RuntimeError, ValueError, OSError, TypeError) as exc:
        log.warning("paginas_escaneadas: PDF não abriu (%s)", exc)
        return []


def _completar_paginas_escaneadas(dados: bytes, lang: str) -> str:
    """Texto nativo de TODAS as páginas, na ordem, com o OCR acrescentado nas páginas escaneadas. '' quando não há
    página escaneada (ou o OCR não rendeu nada) — quem chama fica com o texto nativo de sempre. O texto nativo nunca
    é trocado: a página escaneada leva o pouco nativo que tinha e, depois, o OCR."""
    escaneadas = paginas_escaneadas(dados)
    if not escaneadas or not _tesseract_ok():
        return ""
    import pymupdf as fitz
    from PIL import Image
    with fitz.open(stream=dados, filetype="pdf") as doc:
        nativos = [doc.load_page(i).get_text() or "" for i in range(doc.page_count)]   # cru: sai byte a byte

        def _imagens():
            for i in escaneadas:
                pix = doc.load_page(i).get_pixmap(dpi=200)
                yield Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

        partes, feitas = _ocr_ate_orcamento(_imagens(), lang, OCR_BUDGET_S)
    ocr = dict(zip(escaneadas, partes))
    if not any((t or "").strip() for t in ocr.values()):
        return ""
    # mesma junção de `_texto_nativo_pdf` ("\n" entre páginas, texto cru): o OCR entra logo após a página que leu,
    # e o texto nativo de cada página sai idêntico ao que a extração nativa devolveria
    paginas = []
    for i, nat in enumerate(nativos):
        extra = (ocr.get(i) or "").strip()
        paginas.append(f"{nat}\n{extra}\n" if extra else nat)
    texto = "\n".join(paginas).strip()
    if feitas < len(escaneadas):
        texto += (f"\n\n[⚠️ OCR PARCIAL: transcritas {feitas} de {len(escaneadas)} páginas escaneadas deste "
                  "documento (limite de tempo de processamento). As demais NÃO foram lidas; reprocessar com "
                  "OCR_BUDGET_S maior se necessário.]")
    return texto


def ocr_documento(fonte: Fonte, *, tipo: Optional[str] = None, lang: str = "por",
                  completar_mistas: bool = False) -> str:
    """Lê um documento do SEI (PDF ou imagem), usando OCR quando for um SCAN.

    Parâmetros
    ----------
    fonte : str | Path | bytes
        Caminho de arquivo OU bytes do documento (PDF ou imagem).
    tipo : {"pdf", "imagem", None}, opcional
        Força o tratamento. ``None`` → detecta por sufixo/magic number.
    lang : str
        Idioma do tesseract (default "por"; cai p/ "eng" se o traineddata faltar).
    completar_mistas : bool
        PDF com texto nativo que também tem páginas ESCANEADAS: faz OCR só delas e devolve tudo na ordem
        (`_completar_paginas_escaneadas`). Default False = comportamento antigo (o leitor ao vivo não paga o custo).

    Retorno
    -------
    str
        Texto extraído (nativo OU via OCR). DEGRADA HONESTO: "" se a fonte for inválida ou
        se as libs de OCR estiverem indisponíveis (e loga o motivo). NUNCA inventa texto.
    """
    dados, sufixo = _carregar_bytes(fonte)
    if not dados:
        return ""

    if tipo == "imagem":
        eh_pdf = False
    elif tipo == "pdf":
        eh_pdf = True
    else:
        eh_pdf = _eh_pdf(dados, sufixo)

    # --- Caminho IMAGEM: OCR direto ---
    if not eh_pdf:
        if not _tesseract_ok():
            return ""
        try:
            from io import BytesIO

            from PIL import Image

            img = Image.open(BytesIO(dados))
        except Exception as exc:
            log.warning("ocr_documento: não consegui abrir a imagem (%s)", exc)
            return ""
        return _ocr_pil(img, lang).strip()

    # --- Caminho PDF: texto nativo primeiro ---
    texto, n_pag = _texto_nativo_pdf(dados)
    if texto.strip() and not eh_escaneado(texto, n_pag):
        if completar_mistas and os.environ.get("OCR_PAGINAS_MISTAS", "1") != "0":
            misto = _completar_paginas_escaneadas(dados, lang)
            if misto:
                return misto
        return texto.strip()

    # Vazio/ínfimo → provável SCAN → render + OCR.
    if not _tesseract_ok():
        return texto.strip()  # sem OCR: devolve o pouco que houver (honesto)

    partes, n_feitas = _ocr_ate_orcamento(
        _iter_paginas_pdf(dados, MAX_PAGINAS_OCR), lang, OCR_BUDGET_S)
    if not partes:
        return texto.strip()
    ocr = _texto_ocr_com_ressalva(partes, n_pag, n_feitas)
    # Devolve o melhor dos dois: o OCR, ou o texto nativo se o OCR vier vazio.
    return ocr or texto.strip()


def _ocr_ate_orcamento(imagens, lang: str, budget_s: int):
    """OCR das páginas (iterável de imagens PIL) até o ORÇAMENTO DE TEMPO acabar.
    Para LIMPO ENTRE páginas — nunca no meio de uma, então nada é perdido nem cancelado.
    Sempre faz ao menos a 1ª página (para não devolver vazio por orçamento zero).
    Retorna (lista de textos, nº de páginas feitas)."""
    partes, n = [], 0
    t0 = time.monotonic()
    for img in imagens:
        if n and time.monotonic() - t0 > budget_s:
            break
        partes.append(_ocr_pil(img, lang))
        n += 1
    return partes, n


def _texto_ocr_com_ressalva(partes: list, n_pag: int, n_feitas: int) -> str:
    """Junta o OCR das páginas FEITAS e, se sobraram páginas (por tempo/trava), DECLARA
    quantas ficaram — INDISPONÍVEL ≠ 0, nunca some com página em silêncio. A ressalva
    depende só de 'quantas fiz vs total', não do PORQUÊ parei (tempo ou trava)."""
    ocr = "\n".join(p for p in partes if p).strip()
    if ocr and n_pag and n_feitas < n_pag:
        ocr += (f"\n\n[⚠️ OCR PARCIAL: transcritas {n_feitas} de {n_pag} páginas deste "
                "documento escaneado (limite de tempo de processamento). As demais NÃO "
                "foram lidas; reprocessar com OCR_BUDGET_S maior se necessário.]")
    return ocr
