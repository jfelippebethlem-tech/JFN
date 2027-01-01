# -*- coding: utf-8 -*-
"""E5 `ocr` — OCR SÓ ONDE ESTÁ VAZIO, com bbox e motor@versão (plano mestre v2 §3.2 E5, §3.5 (b); item O3.4).
Absorve `sei_ocr_gpu*` (GPU do it-campo), `sei_ocr_reserva` / `vm2_ocr_reserva` / `itcampo_ocr_cpu` (CPU) e
`ocr_contratos_imagem` — como MOTORES (não reescritos): o Surya do `deploy/itcampo/ocr_gpu/ocr_gpu_worker.py` e o
RapidOCR configurado em `tools/sei_ocr_reserva.motor_ocr` (o melhor motor de CPU medido no gabarito de 18/11/2026).

Entrada: `ocr:<processo>|<doc_id>|<sha16>` — o evento `texto/pagina_escaneada` do E4 (ou a fila legada migrada,
`texto_ocr_legado`). Payload `{processo, doc_id, sha256, arquivo?, rel?}`.

REGRAS (lições ocr-novo-nunca-substitui-texto e ocr-gpu-vazio-marcado-feito):
  1. SÓ página `escaneada` do E4 (camada de texto < 40 caracteres E imagem ≥ 35%) vai ao OCR. Página com texto
     nativo NUNCA é lida: o texto do PDF é a verdade. Na página escaneada que tinha algum texto nativo (carimbo,
     "Página 1 de 3"), o nativo FICA, inteiro e primeiro; o OCR vem depois dele (nunca no lugar). O efeito confere
     que o texto composto de cada página começa pelo nativo dela.
  2. VAZIO NUNCA VIRA FEITO. Página que o motor devolve sem nenhum caractere alfanumérico vai a um SEGUNDO motor de
     outra família (GPU → RapidOCR; RapidOCR → Tesseract). Os dois vazios ⇒ `vazia_conferida` (declarado, com os dois
     motores). Sem segundo motor ⇒ `vazia_pendente` ⇒ NADA é gravado no PG e o efeito falha: o job volta (backoff) e,
     esgotado, vai à quarentena — backlog visível, nunca "feito". Erro de inferência (bloco com error e sem texto,
     o modo de falha do Surya de 22/11) é ERRO, não vazio: o job tenta de novo.
     2b. INCOMPLETA TAMBÉM NÃO (O3.6). O Surya devolve bloco de TEXTO com o html vazio e SEM a flag de erro: no
     controle nativo da O3.6 (200 páginas com camada de texto, renderizadas), 27 páginas saíram com < 60% dos
     caracteres e o acerto de número caiu a 69,4% (RapidOCR 94,7%). Página com bloco de texto vazio (rótulo fora
     de `ROTULOS_SEM_TEXTO`) vai ao 2º motor como a vazia; o texto dele entra (`primeiro_incompleto`); sem 2º
     motor, ou com ele também sem texto, a página fica `vazia_pendente` (nada vira feito com pedaço faltando).
  3. bbox de cada linha (coordenadas em pixels na resolução `dpi`, com a dimensão da página), o perfil do E4 e
     motor@versão por página no arquivo lateral `…/<doc>.<sha16>.e5.json`; o sha256 dele vai em
     `transformacao.parametros`. A bbox é o que o E6 recorta para a conferência por recorte (O3.6).
  4. DEDUP POR HASH DE IMAGEM (O3.6, plano §7): cada página escaneada leva `img_sha` = sha256 dos PIXELS renderizados
     a `dpi` (a entrada exata do motor). Página idêntica a outra do mesmo documento, ou a uma já lida pelo MESMO
     motor@versão (cache `CacheImagem`, em `<raiz>/_dedup_imagem/`), reusa a leitura — `dedup_de` diz de onde. Hash
     EXATO de propósito: um hash perceptual juntaria a nota que difere só num dígito do valor. Só leitura ÚTIL entra
     no cache (o vazio segue a regra 2, sempre relido pelo 2º motor).

EXECUTOR (roteamento por capacidade com VOLTA DECLARADA, §3.5): no it-campo com o Surya importável ⇒ GPU; em qualquer
outro nó (ou `JFN_OCR_EXECUTOR=cpu`) ⇒ RapidOCR na CPU (VM-2: mais lento, nunca parado). O job pede `cpu_pesado`
(todo nó tem) com nó preferido it-campo e volta VM-2 — a reserva do motor só troca de NÓ na volta, não de recurso
(fila.reservar: `recursos <@ livres`), então pedir `gpu` deixaria o job preso sem o it-campo. A GPU é serializada
por uma trava de arquivo no próprio it-campo (`JFN_OCR_GPU_TRAVA`), não pelo slot.

Saída (PG): `transformacao` tipo `ocr` (entrada = sha256 do binário, saída = sha256 do texto composto, motor e
versão do motor principal; `parametros`: páginas por estado, motores usados, sha do lateral) e `versoes` (hash_de
`texto`, origem `sei:e5`, `ocr` = motor@versão). Eventos: `ocr/texto_novo` (E8), `ocr/numero_ia` (E6, SEMPRE — com
`numeros` = 0 quando o OCR não traz número crítico: o E6 confirma com 0 números). O E7 (o original pode sair) nasce
da conclusão do E6, não daqui (26/11/2026: corrida E6 × E7).

Efeito conferido (outro processo): transformacao no PG; lateral com o sha gravado; TODA página pedida resolvida
(`texto` com texto e bbox, ou `vazia_conferida` com dois motores); nenhuma página nativa lida; o composto de cada
página começa pelo nativo; sha256 do composto recalculado = saída; versão de texto no PG.

CLI:
    python -m compliance_agent.aplicacao.estagios.ocr ensaio --pdf A.pdf [--pdf B.pdf …] --paginas 20 \\
        [--executor cpu] [--saida rel.json]        # mede páginas/min do executor (não grava no PG)
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import socket
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from compliance_agent import sinal_de_vida
from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente, Estagio
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.armazenamento import HD_EXTERNO
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo.fila import Adiado, Resultado

VERSAO = "e5-3"                              # e5-2 (O3.6): img_sha por página + dedup por hash de imagem; e5-3
#                                              (O8.5): bbox do Tesseract da MESMA imagem que deu o texto
ORIGEM = "sei:e5"
TIPO_TRANSFORMACAO = "ocr"
DPI = 200                                    # = tools/sei_ocr_reserva.DPI e o worker da GPU (200 dpi)
MAX_PAGINAS = 20                             # páginas por LOTE do E5 (até o MAX_PAG do worker da GPU, 120); o
#                                              documento maior é lido inteiro, um lote por vez (achado 1.10)
TEXTO, VAZIA_CONFERIDA, VAZIA_PENDENTE = "texto", "vazia_conferida", "vazia_pendente"
ENV_EXECUTOR = "JFN_OCR_EXECUTOR"            # ppocrv6 | gpu | cpu | tesseract (força; padrão = pelo nó)
ENV_PPOCRV6_URL = "JFN_PPOCRV6_URL"         # servidor local do PP-OCRv6 (padrão http://127.0.0.1:8792)
ENV_TRAVA_GPU = "JFN_OCR_GPU_TRAVA"
ENV_WORKER_GPU = "JFN_OCR_GPU_DIR"           # onde mora o ocr_gpu_worker.py no it-campo
ENV_RAIZES = "JFN_OCR_RAIZES"                # raízes extras onde procurar o PDF legado (":"-separadas)
PASTA_DEDUP = T.PASTA_DEDUP
ORCAMENTO_RASTER = 1536 << 20                # bytes de páginas rasterizadas guardadas no job (120 págs A4 a 200 dpi
#                                              ≈ 1,4 GB); acima, a página é renderizada de novo e CONTADA como repetida
# 28/12/2026 (medido no it-campo): 2 trabalhos de OCR com 1,4 e 1,5 GB cada deixaram a memória a 10% e o governador fechou a
# placa. 29/12/2026: com 384 MB e lote de 120, 45% das páginas eram desenhadas duas vezes e 9 GB do it-campo estavam no disco de
# troca, com a placa parada 56% do tempo. Lote de 20 (`MAX_PAGINAS`) cabe em 256 MB: cada página é desenhada uma vez só
ORCAMENTO_RASTER_E5 = 256 << 20
# rótulos de bloco do Surya que podem vir sem texto sem perda (figura, foto, logotipo, assinatura desenhada)
# 24/12/2026: página gigante (planta, banner) estourava o MuPDF («Overly large image») ou o leitor de barras (65.535 pontos
# por lado). Acima disto a resolução cai o quanto baste; A0 a 300 dpi (139 milhões) ainda passa inteiro.
MAX_LADO, MAX_PIXELS = 65_000, 150_000_000
ROTULOS_SEM_TEXTO = frozenset({"Picture", "Figure", "Image", "Logo", "Signature"})                # cache das leituras por hash de imagem, dentro da raiz do texto
_RX_UTIL = re.compile(r"\w", re.UNICODE)


class ErroInferencia(RuntimeError):
    """O motor falhou (não é página vazia): o job tenta de novo."""


@dataclass
class Leitura:
    texto: str
    linhas: list[dict] = field(default_factory=list)       # [{texto, bbox: [x0, y0, x1, y1], conf}]
    largura: int = 0
    altura: int = 0
    blocos_vazios: int = 0          # O3.6: blocos de TEXTO que o motor achou e devolveu sem texto (leitura incompleta)


class Executor(Protocol):
    familia: str                                            # gpu | rapidocr | tesseract (2º motor = outra família)

    def motor(self) -> str: ...

    def ler(self, pdf: Path, paginas: list[int]) -> dict[int, Leitura]: ...


def util(texto: str) -> bool:
    """Página tem leitura útil: ao menos um caractere alfanumérico (o vazio do Surya era '' ou só marcação)."""
    return bool(_RX_UTIL.search(texto or ""))


def dpi_da_pagina(pg, dpi: int) -> int:
    """`dpi`, ou menos se a página, nele, passar de `MAX_LADO` pontos num lado ou de `MAX_PIXELS`."""
    w, h = pg.rect.width / 72, pg.rect.height / 72
    cabe = min(MAX_LADO / max(w, h), (MAX_PIXELS / (w * h)) ** 0.5)
    return dpi if cabe >= dpi else max(1, int(cabe))


class Rasterizacao:
    """LEITURA ÚNICA dentro do job (O8.5, plano §19): cada PDF é aberto UMA vez e cada (sha256 do documento, página,
    dpi, cor) é rasterizado UMA vez; o hash da imagem, o 1º motor, o 2º motor (E5) e a leitura independente e o
    recorte (E6) usam a mesma imagem. Antes, o E5 rasterizava cada página 2–3× (hash + motor 1 + motor 2) e o E6 2×
    (leitura + recorte), cada vez com um `fitz.open` novo. A imagem guardada é só-leitura (quem a mudasse no lugar
    corromperia o hash e o reuso). Acima de `ORCAMENTO_RASTER` a página não é guardada e a próxima vez renderiza de
    novo — contada em `repetidas`, nunca calada."""

    def __init__(self, orcamento: int | None = None):
        self.orcamento = ORCAMENTO_RASTER if orcamento is None else orcamento
        self._docs: dict[str, tuple] = {}            # caminho → (fitz.Document, sha256 do arquivo)
        self._imgs: dict[tuple, object] = {}
        self._bytes = 0
        self.contagem: dict[tuple, int] = {}         # (sha, página, dpi, cor) → vezes renderizada
        self.aberturas = 0

    def _doc(self, pdf: Path):
        k = str(Path(pdf).resolve())
        if k not in self._docs:
            import pymupdf as fitz
            from compliance_agent.sei import pacote as PC
            self._docs[k] = (fitz.open(PC.documento(pdf)), T.sha256_arquivo(Path(pdf)))
            self.aberturas += 1
        return self._docs[k]

    def documento(self, pdf: Path):
        """O `fitz.Document` aberto do job (quem usa não fecha: `fechar` fecha)."""
        return self._doc(pdf)[0]

    def paginas(self, pdf: Path) -> int:
        return self._doc(pdf)[0].page_count

    def imagem(self, pdf: Path, n: int, dpi: int = DPI, cinza: bool = False, guardar: bool = True):
        """ndarray da página `n` (1-based): RGB (h, w, 3) ou cinza (h, w). `guardar=False`: quem a usa uma vez só."""
        import pymupdf as fitz
        import numpy as np
        sinal_de_vida.pulsar()                             # toda leitura do job passa aqui, página a página
        doc, sha = self._doc(pdf)
        k = (sha, n, dpi, "cinza" if cinza else "rgb")
        if k in self._imgs:
            return self._imgs[k]
        pg = doc.load_page(n - 1)
        dpi = dpi_da_pagina(pg, dpi)
        if cinza:
            pix = pg.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
        else:
            pix = pg.get_pixmap(dpi=dpi)
            img = np.ascontiguousarray(
                np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3])
        self.contagem[k] = self.contagem.get(k, 0) + 1
        img.setflags(write=False)
        if guardar and self._bytes + img.nbytes <= self.orcamento:
            self._imgs[k] = img
            self._bytes += img.nbytes
        return img

    def resumo(self) -> dict:
        n = sum(self.contagem.values())
        return {"rasterizacoes": n, "rasterizacoes_distintas": len(self.contagem),
                "rasterizacoes_repetidas": n - len(self.contagem), "pdf_aberturas": self.aberturas}

    def soltar_imagens(self) -> None:
        """Solta as imagens guardadas (o PDF segue aberto e a contagem segue): o E5 chama entre lotes, quando as
        páginas do lote anterior não serão mais pedidas no job."""
        self._imgs.clear()
        self._bytes = 0

    def fechar(self) -> None:
        for doc, _ in self._docs.values():
            doc.close()
        self._docs.clear()
        self._imgs.clear()
        self._bytes = 0


_RASTER: Rasterizacao | None = None


@contextlib.contextmanager
def rasterizacao_unica(orcamento: int | None = None):
    """Liga a `Rasterizacao` do job: `_imagens` (executores, hash, recorte) e as páginas do E6 passam por ela."""
    global _RASTER
    anterior, _RASTER = _RASTER, Rasterizacao(orcamento)
    try:
        yield _RASTER
    finally:
        _RASTER.fechar()
        _RASTER = anterior


def raster_atual() -> Rasterizacao | None:
    return _RASTER


def soltar_paginas() -> None:
    """Larga as páginas guardadas e devolve a memória ao sistema antes de uma espera longa (a IA leva minutos).
    23/12/2026, it-campo: conferências paradas à espera da resposta seguravam 800–930 MB cada e, com a memória a 10%,
    o governador fechava a placa. Página pedida de novo é renderizada outra vez, contada em `repetidas`."""
    from compliance_agent.sei.ocr_docs import liberar_memoria_pdf
    if _RASTER is not None:
        _RASTER.soltar_imagens()
    liberar_memoria_pdf()                    # também o que o MuPDF guardou (até 256 MB por processo)


def _imagens(pdf: Path, paginas: list[int]):
    """(página 1-based, ndarray RGB, largura, altura) a `DPI`, uma por vez (memória limitada). Com a
    `rasterizacao_unica` ligada, a imagem vem dela (uma renderização por página no job)."""
    r = _RASTER
    if r is not None:
        total = r.paginas(pdf)
        for n in paginas:
            if not 1 <= n <= total:
                raise ErroPermanente(f"{pdf.name}: página {n} fora do documento")
            img = r.imagem(pdf, n)
            yield n, img, img.shape[1], img.shape[0]
        return
    import pymupdf as fitz
    import numpy as np
    from compliance_agent.sei import pacote as PC
    with fitz.open(PC.documento(pdf)) as doc:
        for n in paginas:
            if not 1 <= n <= doc.page_count:
                raise ErroPermanente(f"{pdf.name}: página {n} fora do documento")
            sinal_de_vida.pulsar()
            pg = doc.load_page(n - 1)
            pix = pg.get_pixmap(dpi=dpi_da_pagina(pg, DPI))
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
            yield n, np.ascontiguousarray(img), pix.width, pix.height


def sha_imagem(img) -> str:
    """sha256 da forma + bytes dos pixels (a imagem que o motor recebe)."""
    import hashlib
    h = hashlib.sha256(str(tuple(img.shape)).encode("ascii"))
    h.update(img.tobytes())
    return h.hexdigest()


def hashes_imagem(pdf: Path, paginas: list[int]) -> dict[int, str]:
    """{página: img_sha} das páginas pedidas, na mesma renderização dos executores (`_imagens`)."""
    return {n: sha_imagem(img) for n, img, _, _ in _imagens(pdf, paginas)}


class CacheImagem:
    """Leituras ÚTEIS já feitas, por (img_sha, motor@versão). Arquivo por chave, gravado atômico; a leitura confere
    que o registro é da mesma imagem e do mesmo motor (senão é como se não houvesse)."""

    def __init__(self, raiz: Path):
        self.raiz = Path(raiz)

    def _arq(self, img_sha: str, motor: str) -> Path:
        import hashlib
        return self.raiz / img_sha[:2] / f"{img_sha}.{hashlib.sha1(motor.encode('utf-8')).hexdigest()[:12]}.json"

    def trazer(self, imagens: Iterable[str], motor: str) -> None:
        """Busca na VM-2, de uma vez, as leituras que faltam neste disco. Falhou = relê a página, nunca erro."""
        T.espelhar_varios([a for h in imagens if not (a := self._arq(h, motor)).exists()], trazer=True)

    def levar(self, imagens: Iterable[str], motor: str) -> None:
        T.espelhar_varios([a for h in imagens if (a := self._arq(h, motor)).exists()])

    def obter(self, img_sha: str, motor: str) -> tuple[Leitura, str] | None:
        try:
            d = json.loads(self._arq(img_sha, motor).read_bytes())
        except (OSError, ValueError):
            return None
        if d.get("img_sha") != img_sha or d.get("motor") != motor or not util(d.get("texto") or ""):
            return None
        return Leitura(d["texto"], d.get("linhas") or [], d.get("largura") or 0, d.get("altura") or 0), d.get("origem")

    def guardar(self, img_sha: str, motor: str, le: Leitura, origem: str) -> None:
        if util(le.texto) and not le.blocos_vazios:           # incompleta nunca é reusada
            T.gravar_local(self._arq(img_sha, motor), {"img_sha": img_sha, "motor": motor, "texto": le.texto,
                                                       "linhas": le.linhas, "largura": le.largura,
                                                       "altura": le.altura, "origem": origem})


def _ler_dedup(executor: "Executor", motor: str, pdf: Path, paginas: list[int], hashes: dict[int, str],
               cache: CacheImagem | None, origem: str) -> tuple[dict[int, Leitura], dict[int, dict]]:
    """Lê só UMA página por imagem distinta e só o que o cache não tem; devolve (leituras de todas, dedup_de)."""
    rep: dict[str, int] = {}
    dedup: dict[int, dict] = {}
    for n in paginas:
        h = hashes[n]
        if h in rep:
            dedup[n] = {"pagina": rep[h]}
        else:
            rep[h] = n
    lidas: dict[int, Leitura] = {}
    a_ler = []
    if cache is not None:
        cache.trazer(rep, motor)
    for h, n in rep.items():
        achado = cache.obter(h, motor) if cache is not None else None
        if achado is not None:
            lidas[n] = achado[0]
            dedup[n] = {"cache": achado[1]}
        else:
            a_ler.append(n)
    if a_ler:
        novas = executor.ler(pdf, a_ler)
        lidas.update(novas)
        if cache is not None:
            for n in a_ler:
                if n in novas:
                    cache.guardar(hashes[n], motor, novas[n], f"{origem}#p{n}")
            cache.levar([hashes[n] for n in a_ler], motor)
    for n, d in dedup.items():
        if "pagina" in d and d["pagina"] in lidas:
            lidas[n] = lidas[d["pagina"]]
    return lidas, dedup


# ── executores (motores da casa, chamados como estão) ──────────────────────────────────────────────────────────
class ExecutorCPU:
    """RapidOCR (PP-OCRv5 mobile, ONNX) com a configuração e a correção decimal de `tools/sei_ocr_reserva`."""
    familia = "rapidocr"

    def __init__(self):
        self._eng = None

    def motor(self) -> str:
        from importlib.metadata import version
        return f"rapidocr@{version('rapidocr')} PP-OCRv5 mobile+latin (CPU) dpi{DPI}"

    def ler(self, pdf: Path, paginas: list[int]) -> dict[int, Leitura]:
        return {n: self.ler_img(img) for n, img, _, _ in _imagens(pdf, paginas)}

    def ler_img(self, img) -> Leitura:
        """Uma página já renderizada (RGB a `DPI`) — o mesmo caminho do `ler` (a bancada da O3.6 usa este)."""
        import numpy as np

        from tools import sei_ocr_reserva as R
        self._eng = self._eng or R.motor_ocr()
        r = self._eng(img)
        itens, linhas = [], []
        scores = list(r.scores) if getattr(r, "scores", None) is not None else []
        for k, (b, t) in enumerate(zip(r.boxes if r.boxes is not None else [], r.txts or [])):
            b = np.asarray(b)
            itens.append(((b[:, 1].min() + b[:, 1].max()) / 2, b[:, 0].min(), b[:, 1].max() - b[:, 1].min(), t))
            linhas.append({"texto": t, "bbox": [round(float(b[:, 0].min()), 1), round(float(b[:, 1].min()), 1),
                                                round(float(b[:, 0].max()), 1), round(float(b[:, 1].max()), 1)],
                           "conf": round(float(scores[k]), 4) if k < len(scores) else None})
        return Leitura(R.corrigir(R._linhas(itens)), linhas, img.shape[1], img.shape[0])


class ExecutorTesseract:
    """Tesseract da casa (`sei/ocr_docs._ocr_tesseract`, melhor dos dois pré-processamentos) + bbox por palavra da
    mesma imagem que deu o texto."""
    familia = "tesseract"

    def motor(self) -> str:
        import pytesseract
        return f"tesseract@{pytesseract.get_tesseract_version()} por dpi{DPI}"

    def ler(self, pdf: Path, paginas: list[int]) -> dict[int, Leitura]:
        from compliance_agent.sei import ocr_docs
        if not ocr_docs._tesseract_ok():
            raise ErroInferencia("tesseract indisponível neste nó")
        return {n: self.ler_img(img) for n, img, _, _ in _imagens(pdf, paginas)}

    def ler_img(self, img) -> Leitura:
        import pytesseract

        from compliance_agent.sei import ocr_docs
        # a bbox da MESMA imagem que deu o texto (O8.5): o texto vinha da pré-processada e a bbox da crua, que na
        # página suja vem vazia ⇒ `texto_com_bbox: false` e o efeito recusava (030002/006189/2026 sei:132894206 p3)
        texto, lida, lang = ocr_docs._ocr_tesseract_lido(img, "por")
        d = pytesseract.image_to_data(lida, lang=lang, output_type=pytesseract.Output.DICT)
        linhas = [{"texto": t, "bbox": [d["left"][i], d["top"][i], d["left"][i] + d["width"][i],
                                        d["top"][i] + d["height"][i]], "conf": float(d["conf"][i])}
                  for i, t in enumerate(d["text"]) if str(t).strip()]
        return Leitura(texto, linhas, img.shape[1], img.shape[0])


class ExecutorGPU:
    """Surya 2.5 (vLLM) do it-campo pelo próprio `ocr_gpu_worker` (mesma montagem do texto, mesma regra de erro)."""
    familia = "gpu"

    def __init__(self):
        self._rec = None
        self._w = None

    def _worker(self):
        if self._w is None:
            d = os.environ.get(ENV_WORKER_GPU) or str(A.RAIZ / "deploy" / "itcampo" / "ocr_gpu")
            if d not in sys.path:
                sys.path.insert(0, d)
            import ocr_gpu_worker as W
            import surya_utf8
            surya_utf8.instalar()
            self._w = W
        return self._w

    def motor(self) -> str:
        from importlib.metadata import version
        return f"surya@{version('surya-ocr')} (vLLM, GPU it-campo) dpi{DPI}"

    def ler(self, pdf: Path, paginas: list[int]) -> dict[int, Leitura]:
        out = {}
        with _trava_gpu():
            for n, img, _, _ in _imagens(pdf, paginas):
                try:
                    out[n] = self.ler_img(img)
                except ErroInferencia as e:
                    raise ErroInferencia(f"{pdf.name} p{n}: {e}") from e
        return out

    def ler_img(self, img) -> Leitura:
        return self.ler_imgs([img])[0]

    def ler_imgs(self, imgs: list) -> list[Leitura]:
        """Lote de páginas numa chamada (o vLLM serve várias ao mesmo tempo; a bancada mede 1 × lote). Quem chama
        segura a trava da GPU (o `ler` segura)."""
        from PIL import Image
        W = self._worker()
        if self._rec is None:
            from surya import RecognitionPredictor, SuryaInferenceManager
            self._rec = RecognitionPredictor(SuryaInferenceManager())
        out = []
        for img, res in zip(imgs, self._rec([Image.fromarray(i) for i in imgs])):
            # bloco com `error` e sem texto conta como bloco VAZIO (página incompleta → o lote manda ao 2º motor, CPU).
            # 26/11/2026: antes lançava ErroInferencia e derrubava o job inteiro; com temperatura 0 o resultado se
            # repete a cada tentativa e a página nunca era lida (ia à quarentena sem OCR nenhum).
            linhas = [{"texto": "" if (getattr(b, "error", False) and not getattr(b, "html", "")) else W._txt(b.html),
                       "bbox": [round(float(x), 1) for x in (b.bbox or [])],
                       "conf": getattr(b, "confidence", None), "rotulo": getattr(b, "label", None),
                       "pulado": bool(getattr(b, "skipped", False))}
                      for b in sorted(res.blocks, key=lambda b: b.reading_order or 0)]
            # `skipped` = o Surya pulou de propósito (rótulo de figura); vazio SEM skipped = a geração da página inteira
            # foi cortada (max_tokens) e os blocos do fim voltaram sem texto e sem `error` (surya/recognition)
            vazios = sum(1 for ln in linhas if not util(ln["texto"]) and not ln["pulado"]
                         and ln["rotulo"] not in ROTULOS_SEM_TEXTO)
            out.append(Leitura(W._texto(res), linhas, img.shape[1], img.shape[0], vazios))
        return out


class ExecutorPPOCRv6:
    """PP-OCRv6 medium (GPU do it-campo) pelo servidor local `deploy/itcampo/ocr_gpu/ppocrv6_servidor.py` — o motor
    principal desde 27/11/2026: no controle nativo (200 páginas, verdade = texto do PDF) acerta 97,07% dos números
    contra 69,42% do Surya, a 1,19 s/página (p50). Este executor é só o CLIENTE (o paddle com CUDA vive no ambiente
    isolado ~/ocr-ppocrv6). Falha do servidor = ErroInferencia (o job tenta de novo), nunca página vazia."""
    familia = "ppocrv6"

    def __init__(self, url: str | None = None):
        self.url = (url or os.environ.get(ENV_PPOCRV6_URL) or "http://127.0.0.1:8792").rstrip("/")
        self._motor: str | None = None

    def motor(self) -> str:
        if self._motor is None:
            import urllib.request
            with urllib.request.urlopen(f"{self.url}/saude", timeout=10) as r:
                self._motor = json.loads(r.read().decode())["motor"]
        return self._motor

    def ler(self, pdf: Path, paginas: list[int]) -> dict[int, Leitura]:
        out = {}
        with _trava_gpu():
            for n, img, _, _ in _imagens(pdf, paginas):
                try:
                    out[n] = self.ler_img(img)
                except ErroInferencia as e:
                    raise ErroInferencia(f"{pdf.name} p{n}: {e}") from e
        return out

    def ler_img(self, img) -> Leitura:
        import io
        import urllib.error
        import urllib.request

        from PIL import Image
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, format="BMP")       # mesmos pixels sem comprimir: 19 ms por página, eram 144 (PNG)
        req = urllib.request.Request(f"{self.url}/ler", data=buf.getvalue(), headers={"Content-Type": "image/bmp"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:        # 5/12/2026: o 500 traz o motivo no corpo ({"erro": ...}); sem ele a
            try:                                   # quarentena só dizia «HTTP Error 500» (13 jobs sem causa)
                corpo = e.read().decode(errors="replace")[:300]
            except OSError:
                corpo = ""
            raise ErroInferencia(f"PP-OCRv6: HTTP {e.code}: {corpo}") from e
        except (urllib.error.URLError, OSError, ValueError) as e:      # servidor fora/erro HTTP/JSON: tenta de novo
            raise ErroInferencia(f"PP-OCRv6: {type(e).__name__}: {str(e)[:200]}") from e
        if "texto" not in d:
            raise ErroInferencia(f"PP-OCRv6: resposta sem texto ({str(d)[:200]})")
        return Leitura(d["texto"], d.get("linhas") or [], int(d.get("largura") or img.shape[1]),
                       int(d.get("altura") or img.shape[0]))


def _ppocrv6_disponivel(url: str | None = None) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(f"{(url or os.environ.get(ENV_PPOCRV6_URL) or 'http://127.0.0.1:8792').rstrip('/')}/saude",
                                    timeout=3) as r:
            return bool(json.loads(r.read().decode()).get("pronto"))
    except (OSError, ValueError):
        return False


ESPERA_TRAVA_S = 0.3


@contextlib.contextmanager
def _trava_gpu():
    """Até `JFN_OCR_GPU_VAGAS` leituras ao mesmo tempo na GPU deste nó (padrão 4 desde 17/12/2026). 2/12/2026: com uma vaga só, um PDF
    longo (25+ min) parava a fila inteira; o vLLM do Surya junta pedidos simultâneos em lote (a VRAM dele é fixa). A
    vaga 0 é o `e5.lock` de sempre — o lote legado e a sombra O3.6 seguram o mesmo arquivo e seguem coordenados."""
    import fcntl
    base = Path(os.environ.get(ENV_TRAVA_GPU) or Path.home() / "jfn-gpu" / "ocr" / "e5.lock")
    base.parent.mkdir(parents=True, exist_ok=True)
    # 17/12/2026 (dono: abrir espaço no it-campo para o OCR): padrão 2→4, igual às 4 vagas gpu do governador
    n = max(1, int(os.environ.get("JFN_OCR_GPU_VAGAS") or 4))
    vagas = [base] + [base.with_name(f"{base.name}.{i}") for i in range(1, n)]
    f = None
    while f is None:
        for c in vagas:
            g = open(c, "w")
            try:
                fcntl.flock(g, fcntl.LOCK_EX | fcntl.LOCK_NB)
                f = g
                break
            except BlockingIOError:
                g.close()
        else:       # todas ocupadas: a PRIMEIRA que vagar. 23/12/2026: esperava só a vaga 0; com um PDF longo nela, as
            time.sleep(ESPERA_TRAVA_S)     # outras esvaziavam sem ninguém usar e a placa ficava a 0% com fila
    try:
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def escolher(no: str | None = None) -> tuple[Executor, Executor | None]:
    """(principal, segundo motor para a página vazia). Forçado por `JFN_OCR_EXECUTOR`; senão, no it-campo: PP-OCRv6 na
    GPU (27/11/2026: 97,07% contra 69,42% do Surya no controle nativo); fora dele, CPU (a volta declarada). O servidor
    religa a cada 3 h: nesses segundos o trabalho ESPERA. Até 25/12/2026 caía no Surya, que saiu da produção em 25/11 e não
    tem servidor: 116 documentos gastaram as tentativas nisso e 26 foram à quarentena."""
    forcado = (os.environ.get(ENV_EXECUTOR) or "").strip().lower()
    no = no or os.environ.get("JFN_NO") or socket.gethostname()
    if forcado == "tesseract":
        return ExecutorTesseract(), ExecutorCPU()
    no_itcampo = "itcampo" in str(no).replace("-", "")
    if forcado == "gpu":
        return ExecutorGPU(), ExecutorCPU()
    if forcado == "ppocrv6" or (not forcado and no_itcampo):
        if not forcado and not _ppocrv6_disponivel():
            raise Adiado("leitor da placa (PP-OCRv6, 8792) fora do ar ou religando: o documento espera por ele",
                         datetime.now(timezone.utc) + timedelta(minutes=3))
        return ExecutorPPOCRv6(), ExecutorCPU()
    return ExecutorCPU(), ExecutorTesseract()


# ── OCR de um documento (puro sobre os executores) ─────────────────────────────────────────────────────────────
def _ocr_lote(pdf: Path, alvo: list[int], principal: Executor, m1: str, segundo: Executor | None,
              cache: CacheImagem | None) -> tuple[dict[int, dict], dict[int, str], dict[int, dict]]:
    """Um lote de páginas escaneadas (até `MAX_PAGINAS`): (estado por página, img_sha, dedup_de)."""
    hashes = hashes_imagem(pdf, alvo)
    lidas, dedup = _ler_dedup(principal, m1, pdf, alvo, hashes, cache, pdf.name)
    pags: dict[int, dict] = {}
    vazias: list[int] = []
    incompletas: dict[int, Leitura] = {}
    for n in alvo:
        le = lidas.get(n)
        if le is None:
            raise ErroInferencia(f"{pdf.name}: o motor não devolveu a página {n}")
        if util(le.texto) and not le.blocos_vazios:
            pags[n] = {"estado": TEXTO, "motor": m1, "texto": le.texto, "linhas": le.linhas, "largura": le.largura,
                       "altura": le.altura}
        else:
            vazias.append(n)                          # vazia OU incompleta (bloco de texto sem texto): 2º motor
            if util(le.texto):
                incompletas[n] = le
    if vazias and segundo is not None and segundo.familia != principal.familia:
        m2 = segundo.motor()
        relidas, dedup2 = _ler_dedup(segundo, m2, pdf, vazias, hashes, cache, pdf.name)
        for n in vazias:
            le = relidas.get(n)
            if le is None:                            # achado 1.9: o 2º não leu ⇒ não é "conferida por dois"
                raise ErroInferencia(f"{pdf.name}: o 2º motor ({m2}) não devolveu a página {n}")
            if util(le.texto) and not le.blocos_vazios:
                pags[n] = {"estado": TEXTO, "motor": m2, "texto": le.texto, "linhas": le.linhas,
                           "largura": le.largura, "altura": le.altura,
                           "primeiro_incompleto" if n in incompletas else "primeiro_vazio": m1}
                if n in incompletas:
                    pags[n]["blocos_vazios_do_primeiro"] = incompletas[n].blocos_vazios
                if n in dedup2:
                    dedup[n] = dedup2[n]
            elif n in incompletas:
                # os dois incompletos/vazios: o que o 1º leu não vira "feito" — fica pendente, visível
                pags[n] = {"estado": VAZIA_PENDENTE, "motor": m1, "texto": "", "linhas": [],
                           "motivo": f"leitura incompleta ({incompletas[n].blocos_vazios} bloco(s) de texto vazios) "
                                     f"e o 2º motor não leu a página"}
                dedup.pop(n, None)
            else:
                pags[n] = {"estado": VAZIA_CONFERIDA, "motor": m1, "conferido_por": m2, "texto": "", "linhas": []}
                dedup.pop(n, None)
    else:
        for n in vazias:
            pags[n] = {"estado": VAZIA_PENDENTE, "motor": m1, "texto": "", "linhas": [],
                       "motivo": "incompleta (bloco de texto vazio) no único motor disponível" if n in incompletas
                       else "vazia no único motor disponível: precisa de leitura de outra família"}
            dedup.pop(n, None)
    return pags, hashes, dedup


def _compor(nativo: dict[int, str], pags: dict[int, dict]) -> list[str]:
    """O texto de cada página: o nativo intacto e, abaixo dele, o do OCR."""
    out = []
    for n in sorted(nativo):
        nat, o = nativo[n], pags.get(n)
        if o and o["estado"] == TEXTO:
            out.append(nat.rstrip() + "\n" + o["texto"] if nat.strip() else o["texto"])
        else:
            out.append(nat)
    return out


def _recompor(e5: dict) -> list[str]:
    return _compor({int(n): t for n, t in e5["nativo"].items()}, {int(n): v for n, v in e5["paginas"].items()})


def corrigivel(e5: dict) -> bool:
    """O lateral tem o nativo e, recomposto, dá exatamente o texto gravado (o legado e formatos antigos não dão)."""
    return bool(e5.get("nativo")) and T.QUEBRA.join(_recompor(e5)) == e5.get("texto_composto")


def _onde_na_linha(pg: dict, x: dict) -> int:
    """Posição de `de` no texto da página pela LINHA (bbox) em que a prova o leu, quando ele se repete na folha (valor de
    tabela). Só vale se as linhas, na ordem, compõem o texto inteiro; senão -1."""
    texto, pos, achado = pg["texto"], 0, []
    if "".join(texto.split()) != "".join("".join(ln["texto"].split()) for ln in pg["linhas"]):
        return -1
    for ln in pg["linhas"]:
        i = texto.find(ln["texto"], pos)
        if i < 0:
            return -1
        if [float(v) for v in ln.get("bbox") or []] == x["bbox"] and ln["texto"].count(x["de"]) == 1:
            achado.append(i + ln["texto"].index(x["de"]))
        pos = i + len(ln["texto"])
    return achado[0] if len(achado) == 1 else -1


def corrigir(e5: dict, correcoes: list[dict]) -> dict:
    """O lateral do E5 com os erros PROVADOS trocados (`ocr_recorte.correcoes`), em cópia. O que o OCR leu não se perde:
    vai em `correcoes` (de → para, com as leituras) e em `texto_sha_original`. Só mexe em página lida por OCR.

    A que não se localiza (o valor repetido na folha) fica de fora e o número segue «a conferir»: 29/12/2026, um «5,80»
    repetido derrubava a conferência do documento inteiro, em toda tentativa. Nenhuma localizada: devolve o próprio `e5`."""
    novo, feitas = json.loads(json.dumps(e5)), []
    for x in correcoes:
        pg = novo["paginas"][str(x["pagina"])]
        i = pg["texto"].find(x["de"]) if pg["texto"].count(x["de"]) == 1 else _onde_na_linha(pg, x)
        if i < 0:
            print(f"correção ambígua na página {x['pagina']}: {x['de']!r} segue a conferir", file=sys.stderr)
            continue
        feitas.append(x)
        pg["texto"] = pg["texto"][:i] + x["para"] + pg["texto"][i + len(x["de"]):]
        for ln in pg["linhas"]:
            if [float(v) for v in ln.get("bbox") or []] == x["bbox"]:
                ln["texto"] = ln["texto"].replace(x["de"], x["para"])
    if not feitas:
        return e5
    compostas = _recompor(novo)
    composto = T.QUEBRA.join(compostas)
    novo.update(compostas=compostas, texto_composto=composto, texto_sha=T.sha256_texto(composto),
                chars=len(composto.strip()), correcoes=[*(e5.get("correcoes") or []), *feitas],
                texto_sha_original=e5.get("texto_sha_original") or e5["texto_sha"])
    return novo


def ocr_documento(pdf: Path, e4: dict, principal: Executor, segundo: Executor | None,
                  cache: CacheImagem | None = None) -> dict:
    """Lê SÓ as páginas escaneadas do E4 e compõe o texto sem tocar no nativo. Devolve o conteúdo do lateral.
    Página com imagem idêntica (no documento ou no `cache`, mesmo motor@versão) não é relida (regra 4)."""
    nativas = {p["pagina"]: p for p in e4["paginas"]}
    todas = [p["pagina"] for p in e4["paginas"] if p["perfil"] == T.ESCANEADA]
    if not todas:
        raise ErroPermanente("documento sem página escaneada: nada a fazer no E5 (o E4 manda direto ao E7)")
    # achado 1.10: o teto é o tamanho do LOTE, não um corte. Antes, a página acima dele ficava `vazia_pendente` ⇒ nada
    # no PG, `falhou_efeito` terminal sem evento e o E7 preso em `ocr_pendente`. Lote a lote, as imagens do anterior
    # são soltas (memória limitada) e cada página segue rasterizada uma vez (hash, 1º e 2º motor na mesma imagem)
    m1 = principal.motor()
    pags: dict[int, dict] = {}
    hashes: dict[int, str] = {}
    dedup: dict[int, dict] = {}
    for i in range(0, len(todas), MAX_PAGINAS):
        if i and _RASTER is not None:
            soltar_paginas()
        p, h, d = _ocr_lote(pdf, todas[i:i + MAX_PAGINAS], principal, m1, segundo, cache)
        pags.update(p)
        hashes.update(h)
        dedup.update(d)
    for n, v in pags.items():
        if n in hashes:
            v["img_sha"] = hashes[n]
        v["perfil"] = T.ESCANEADA
        if "pagina" in dedup.get(n, {}) and v["estado"] == TEXTO:
            v["dedup_de"] = dedup[n]                  # só o reuso DENTRO do documento vai ao lateral (determinístico)
    cache_reusadas = sorted(n for n, d in dedup.items() if "cache" in d and pags[n]["estado"] == TEXTO)
    compostas = _compor({n: nativas[n].get("texto") or "" for n in nativas}, pags)
    composto = T.QUEBRA.join(compostas)
    return {"paginas": {str(n): v for n, v in sorted(pags.items())}, "alvo": todas, "dpi": DPI,
            "texto_composto": composto, "texto_sha": T.sha256_texto(composto), "chars": len(composto.strip()),
            # O3.6: as páginas compostas, uma a uma — o texto NATIVO pode trazer `\f` (o PyMuPDF emite em 5,5% dos
            # mistos medidos), e partir o composto pelo separador desalinhava as páginas e reprovava o efeito
            "compostas": compostas,
            "motores": sorted({v["motor"] for v in pags.values()} | {v["conferido_por"] for v in pags.values()
                                                                      if v.get("conferido_por")}),
            "pendentes": [n for n, v in pags.items() if v["estado"] == VAZIA_PENDENTE],
            "dedup": {"paginas": len(todas), "imagens_distintas": len(set(hashes.values())),
                      "reusadas": sorted(n for n, v in pags.items() if v.get("dedup_de"))},
            # FORA do lateral (o `_handler` tira): de onde veio a leitura reusada do cache depende do estado do cache,
            # e o lateral da mesma versão tem de sair igual na reexecução (o sha dele está no PG)
            "cache_reusadas": cache_reusadas}


# ── onde está o PDF ────────────────────────────────────────────────────────────────────────────────────────────
HD1_ANTIGO = Path("/mnt/d/JFN-Frio")      # HD1 (aposentado 6/12/2026): ainda é o caminho nas chaves da porta
SUBS_HD = ("sei/integras_cache", "sei/pdfs_escaneados", "sei_pdfs")


def raizes_legado() -> list[Path]:
    """Onde o PDF da fila legada pode estar, na ordem: o cache da VM-1, o morno da VM-2, o disco e os HDs do it-campo.
    4/12/2026: 2.769 PDFs da fila legada foram ao frio da VM-2 (2/12) sem índice e o job é só do it-campo — cópia
    conferida por md5 no HD2 (F:, 4 TB) em `/mnt/f/JFN-Frio/sei_pdfs`, mesmo layout `integra_<tag>/NNN.pdf`."""
    extra = [Path(p) for p in (os.environ.get(ENV_RAIZES) or "").split(":") if p]
    return extra + [A.RAIZ / "data" / "sei_cache", Path.home() / "arquivo_frio" / "sei_cache",
                    Path.home() / "arquivo_frio" / "sei_pdfs", Path("/mnt/c/JFN-Arquivo/sei_pdfs"),
                    HD_EXTERNO / "sei_pdfs", HD_EXTERNO / "sei" / "pdfs_escaneados", HD_EXTERNO / "sei" / "integras_cache"]


# 2/12/2026: o C:\JFN-Arquivo do it-campo foi para o HD em pacotes .tar (deploy/itcampo/empacotar_para_hd.py); o
# manifesto (uma linha por arquivo: origem, pacote, membro, md5) é o índice. 656 PDFs da fila legada só existem lá.
MANIFESTO_TAR = Path(os.environ.get("JFN_OCR_MANIFESTO_TAR") or HD_EXTERNO / "_indice" / "itcampo_c_tar_20261202.jsonl")
EXTRAIDO = A.RAIZ / "data" / "hd_tar_extraido"     # o zelador do it-campo limpa (tmp_globs, > 2 dias)
_PACOTES: dict[str, dict] | None = None


def _pacotes_sei_pdfs() -> dict[str, dict]:
    global _PACOTES
    if _PACOTES is None:
        _PACOTES = {}
        if MANIFESTO_TAR.is_file():
            with MANIFESTO_TAR.open(encoding="utf-8") as f:
                for ln in f:
                    if "/JFN-Arquivo/sei_pdfs/" in ln:
                        d = json.loads(ln)
                        _PACOTES[d["origem"].split("/JFN-Arquivo/sei_pdfs/", 1)[1]] = d
    return _PACOTES


def _do_pacote(rel: str) -> Path | None:
    """`rel` extraído do .tar do HD (conferido pelo md5 do manifesto); None se não estiver em pacote nenhum."""
    import hashlib
    import tarfile
    d = _pacotes_sei_pdfs().get(rel)
    if not d:
        return None
    # o manifesto diz D:/JFN-Frio/… (HD1, 2/12); o pacote está no HD externo de hoje, mesmo layout (5/12/2026)
    pac = HD_EXTERNO / d["pacote"].split("/JFN-Frio/", 1)[1] if "/JFN-Frio/" in d["pacote"] else Path(d["pacote"])
    alvo = EXTRAIDO / rel
    if not (alvo.is_file() and hashlib.md5(alvo.read_bytes()).hexdigest() == d["md5"]):
        with tarfile.open(pac, "r:") as t:
            corpo = t.extractfile(d["membro"]).read()
        if hashlib.md5(corpo).hexdigest() != d["md5"]:
            raise ErroPermanente(f"{rel}: md5 do membro em {pac.name} difere do manifesto")
        alvo.parent.mkdir(parents=True, exist_ok=True)
        tmp = alvo.with_suffix(".parcial")
        tmp.write_bytes(corpo)
        tmp.replace(alvo)
    return alvo


def shas_pelo_rel(con, rel: str) -> list[str]:
    """Os sha256 que o índice `binario_onde` conhece para um caminho terminado em `/<rel>` (qualquer nó)."""
    return [s for (s,) in con.execute(
        "SELECT DISTINCT sha256 FROM binario_onde WHERE caminho LIKE %s", ("%/" + rel,))]


TIPOS_OCR = ("ocr", "confirmar_ocr")


def localizar_pdf(con, processo: str, doc_id: str, sha: str, payload: dict, no: str | None = None) -> Path:
    """O binário do E3 (pela aquisição) ou, na fila legada, `rel` (`integra_<tag>/NNN.pdf`) nas raízes conhecidas e,
    não achando, pela porta única (`armazenamento.obter`) antes de concluir que não existe."""
    if not payload.get("rel"):
        return T.localizar_binario(con, processo, doc_id, sha, payload.get("arquivo"), TIPOS_OCR)
    rel = str(payload["rel"])
    if ".." in Path(rel).parts or Path(rel).is_absolute():
        raise ErroPermanente(f"rel inválido: {rel!r}")
    # 3/12/2026: a mesma `rel` pode ter OUTRA versão numa raiz (recaptura) — o E5 leu uma cópia e o E6, noutro nó, achava
    # outra e ia à quarentena. Cópia com sha errado é pulada; a busca segue (raízes, pacote do HD, índice pelo sha256)
    outra = False
    for raiz in raizes_legado():
        p = raiz / rel
        if p.is_file():
            if sha and T.sha256_arquivo(p) != sha:
                outra = True
                continue
            return p
    if (p := _do_pacote(rel)) is not None:
        if not sha or T.sha256_arquivo(p) == sha:
            return p
        outra = True
    if con is not None:
        from compliance_agent.aplicacao.estagios import binario_onde as BO
        # 4/12/2026: item legado sem sha (fila_gpu) — acha pelo caminho relativo no índice e segue pelo sha de lá
        # (2.769 PDFs foram ao frio da VM-2 em 24/11 e o job, só do it-campo, falhava «nem no índice»)
        for s_ in ([sha] if sha else shas_pelo_rel(con, rel)):
            if (p := BO.buscar(con, s_, A.RAIZ) or BO.do_arquivo(con, s_)) is not None:
                return p
    if outra:
        # 9/12/2026: 63 foram à quarentena «permanente» com a cópia certa indexada no HD2 do it-campo, desligado
        # em 6–8/12. Cópia certa CONHECIDA e fora de alcance = espera (transitório); permanente só sem nenhuma.
        # 24/12/2026: a ARQUIVADA também conta (24 de 30 tinham), e a espera não gasta tentativa
        if con is not None and sha and (conhecidas := BO.copias(con, sha) or con.execute(
                "SELECT 'arquivada', origem FROM arquivamento WHERE sha256 = %s AND apagado LIMIT 1", (sha,)).fetchall()):
            no_, cam = conhecidas[0]
            raise Adiado(f"{rel}: cópia com o sha certo indexada em {no_}:{cam}, fora de alcance agora "
                         "(HD desligado?) — tento de novo", datetime.now(timezone.utc) + timedelta(hours=1))
        raise ErroPermanente(f"{rel}: sha256 diferente do declarado na migração (nenhuma cópia com o sha certo)")
    from compliance_agent import armazenamento
    # 6/12/2026: o E7 arquivou PDFs da fila legada com a chave do lugar onde ESTAVAM — as pastas do HD (o atual e a
    # montagem antiga do HD1 em /mnt/d) —; pedir só por `data/sei_cache/<rel>` deixava 801 jobs «nem na porta»
    ultimo: FileNotFoundError | None = None
    for base in [A.RAIZ / "data" / "sei_cache"] + [r / sub for r in (HD_EXTERNO, HD1_ANTIGO) for sub in SUBS_HD]:
        try:
            return armazenamento.obter(base / rel)
        except FileNotFoundError as e:
            ultimo = e
    if no and no != "itcampo":               # 2/12/2026: o legado mora no HD do it-campo — fora dele é espera, não falha
        from compliance_agent.aplicacao.estagios import binario_onde as BO
        if BO.no_fora("itcampo"):
            BO.esperar_no(["itcampo"], TIPOS_OCR, f"{rel}: PDF só no HD do it-campo — espera o it-campo voltar")
        raise Adiado(f"{rel}: PDF só no HD do it-campo — espera o it-campo voltar") from ultimo
    raise RuntimeError(f"{rel}: PDF não está em nenhuma raiz nem na porta única (HD desligado?)") from ultimo


def e4_do(con, processo: str, doc_id: str, sha: str, pdf: Path, raiz: Path | None) -> dict:
    """O lateral do E4 desta versão; sem ele (fila legada, antes da esteira), extrai agora — declarado `e4_implicito`."""
    lat = T.ler_lateral(T.caminho_lateral(processo, doc_id, sha, "e4", raiz))
    # 26/12/2026: o E4 releu o arquivo com a mesma versão (página embaralhada passou a «escaneada») noutro nó, e o lateral
    # daqui seguia dizendo «nativa»: 11 OCR reprovados. Vale o lateral que o PG aponta; sem registro no PG, o que houver.
    if lat is not None and lat[0].get("versao") == T.VERSAO:
        pg = con and T.transformacao_de(con, processo, doc_id, T.TIPO_TRANSFORMACAO, sha, T.VERSAO)
        if not pg or (pg["parametros"] or {}).get("lateral_sha") in (None, lat[1]):
            return lat[0] | {"e4_implicito": False}
    # 4/12/2026: o nome do lateral é chaveado pela versão do ARQUIVO, não do E4 — o E5 no it-campo lia um lateral
    # `e4-1` (página em curvas = «branca») enquanto o E4 `e4-2` da VM-1 dizia «escaneada» e mandava ao E5: 14
    # quarentenas/dia «sem página escaneada». Lateral de outra versão do E4 não vale: reextrai com a régua atual.
    antigo = None if lat is None else lat[0].get("versao")
    return T.extrair(pdf) | {"e4_implicito": True, **({"e4_lateral_antigo": antigo} if antigo else {})}


# ── PG ─────────────────────────────────────────────────────────────────────────────────────────────────────────
# a versão do ESTÁGIO entra na chave (texto_ocr_002): reprocessar com lógica nova grava linha nova (histórico), nunca
# DO NOTHING sobre a linha da versão velha
_INS_TR = ("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, motor, versao_motor, parametros, "
           "versao_estagio) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
           # 23/12/2026: o mesmo texto relido regrava o lateral, e o `lateral_sha` antigo ficava no PG: 70 OCR reprovados sem fim;
           # `id` novo porque quem lê pega a linha de maior id, e outro motor pode ter gravado o mesmo texto depois
           "ON CONFLICT ON CONSTRAINT transformacao_unica DO UPDATE SET id = excluded.id, parametros = excluded.parametros")


def transformacao_da_versao(con, processo: str, doc_id: str, entrada_sha: str, versao: str) -> dict | None:
    """A transformação `ocr` desta entrada gravada pela MESMA versão do estágio (a conferência do efeito)."""
    r = con.execute("SELECT saida_sha, motor, versao_motor, parametros FROM transformacao WHERE processo = %s AND "
                    "doc_id = %s AND tipo = %s AND entrada_sha = %s AND versao_estagio = %s ORDER BY id DESC LIMIT 1",
                    (processo, doc_id, TIPO_TRANSFORMACAO, entrada_sha, versao)).fetchone()
    return None if r is None else {"saida_sha": r[0], "motor": r[1], "versao_motor": r[2], "parametros": r[3]}


def registrar(con, processo: str, doc_id: str, sha: str, ocr: dict, lateral: Path, lateral_sha: str,
              ctx: Contexto) -> dict:
    por_estado: dict[str, list[int]] = {}
    for n, v in ocr["paginas"].items():
        por_estado.setdefault(v["estado"], []).append(int(n))
    principal = ocr["paginas"][str(ocr["alvo"][0])]["motor"]
    motor, _, versao = principal.partition("@")
    params = {"paginas": por_estado, "motores": ocr["motores"], "lateral": str(lateral), "lateral_sha": lateral_sha,
              "dpi": DPI, "versao": VERSAO, "job": ctx.chave, "ficha": ctx.ficha}
    with con.transaction():
        con.execute(_INS_TR, (processo, doc_id, TIPO_TRANSFORMACAO, sha, ocr["texto_sha"], motor, versao,
                              json.dumps(params, ensure_ascii=False), VERSAO))
        con.execute(T._INS_VER, (processo, doc_id, ocr["texto_sha"], ocr["chars"], ORIGEM, principal,
                                 time.strftime("%Y-%m-%d %H:%M:%S")))
    return {"processo": processo, "doc_id": doc_id, "entrada_sha": sha, "texto_sha": ocr["texto_sha"],
            "paginas": por_estado, "motores": ocr["motores"], "lateral": str(lateral), "chars": ocr["chars"],
            "versao": VERSAO, "gravado": True}


def ja_lido(con, sha: str) -> bool:
    """Algum processo já tem este arquivo lido por esta versão: `reusar_documento` resolve sem o PDF."""
    return con.execute("SELECT 1 FROM transformacao WHERE entrada_sha = %s AND tipo = %s AND versao_estagio = %s LIMIT 1",
                       (sha, TIPO_TRANSFORMACAO, VERSAO)).fetchone() is not None


def reusar_documento(con, processo: str, doc_id: str, sha: str, raiz: Path | None) -> tuple[dict, Path, str] | None:
    """O MESMO arquivo (sha256) já lido em outro processo por esta versão: copia a leitura conferida, sem abrir o PDF nem
    ocupar a placa. Medido em 01/01/2027: 494 mil das 2,1 milhões de páginas da fila eram cópia de outra da fila, e cada
    cópia de 93 páginas tomava uma vaga por ~100 s (o reuso por imagem só vale depois de desenhar a página). Lateral
    ausente ou com sha diferente do gravado no PG não serve: lê de novo."""
    if not sha:
        return None
    for lateral, lateral_sha, saida in con.execute(
            "SELECT parametros->>'lateral', parametros->>'lateral_sha', saida_sha FROM transformacao WHERE entrada_sha = %s "
            "AND tipo = %s AND versao_estagio = %s AND NOT (processo = %s AND doc_id = %s) ORDER BY id DESC LIMIT 3",
            (sha, TIPO_TRANSFORMACAO, VERSAO, processo, doc_id)).fetchall():
        origem = T.lateral_local(lateral)
        try:
            lido = T.ler_lateral(origem) if origem else None
        except T.TextoIndisponivel:
            continue
        if lido is None or lido[1] != lateral_sha:
            continue
        d = lido[0]
        if d.get("entrada_sha") != sha or d.get("texto_sha") != saida or d.get("pendentes") or not d.get("alvo"):
            continue
        d.update(processo=processo, doc_id=doc_id)
        lat = T.caminho_lateral(processo, doc_id, sha, "e5", raiz)
        return d, lat, T.gravar_lateral(lat, d)
    return None


A_CAMINHO = "arquivo a caminho"
A_CAMINHO_S = 1800          # se a busca antecipada não passar por ele até lá, o trabalho confere de novo


def exigir_aqui(con, sha: str, payload: dict, no: str) -> None:
    """A vaga da placa é de quem já tem o arquivo NESTA máquina: o resto volta à fila e `ocr_adiantar` traz. Só no it-campo, que
    tem a rotina; item legado (`rel`) e o que a busca não achou (`buscar_na_vaga`) seguem o caminho completo."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    if no != "itcampo" or not sha or payload.get("rel") or payload.get("buscar_na_vaga"):
        return
    if BO.neste_no(con, sha, A.RAIZ) is None:
        raise Adiado(f"{A_CAMINHO}: {sha[:12]} ainda não está nesta máquina",
                     datetime.now(timezone.utc) + timedelta(seconds=A_CAMINHO_S))


def _handler(payload: dict, ctx: Contexto) -> Resultado:
    processo, doc_id, sha = T.alvo_do(payload, ctx)
    raiz = Path(payload["raiz_texto"]) if payload.get("raiz_texto") else None
    con = T.conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        reuso = reusar_documento(con, processo, doc_id, sha, raiz)
        if reuso:
            ocr, lat, lat_sha = reuso
            cache_reusadas, rasterizacao = len(ocr["paginas"]), {"documento_reusado": True}
        else:
            exigir_aqui(con, sha, payload, ctx.no)
            pdf = localizar_pdf(con, processo, doc_id, sha, payload, ctx.no)
            sha = sha or T.sha256_arquivo(pdf)                    # item legado: a versão é o arquivo achado
            e4 = e4_do(con, processo, doc_id, sha, pdf, raiz)
            if not any(pg["perfil"] == T.ESCANEADA for pg in e4["paginas"]):
                # 3/12/2026: a fila LEGADA mandou ao E5 documento só com páginas nativas (24/h iam à quarentena). Sem página
                # escaneada não há OCR a fazer: conclui como o E4 concluiria — `texto/sem_ocr` leva ao E7 (arquivar).
                # 4/12/2026: vale para QUALQUER origem (evento do E4 de outra versão/nó também chegava aqui).
                det = {"sha256": sha, **({"rel": str(payload["rel"])} if payload.get("rel") else {})}
                return Resultado(efeito={"sem_escaneadas": True, "processo": processo, "doc_id": doc_id,
                                         "entrada_sha": sha, "pdf": str(pdf), "versao": VERSAO},
                                 eventos=[{"fonte": "texto", "tipo": "sem_ocr", "chave": f"{processo}|{doc_id}",
                                           "detalhe": det}])
            principal, segundo = obter_executores(ctx.no)
            cache = CacheImagem((raiz or T.raiz_texto()) / PASTA_DEDUP)
            with rasterizacao_unica(ORCAMENTO_RASTER_E5) as ras:
                ocr = ocr_documento(pdf, e4, principal, segundo, cache)
            rasterizacao = ras.resumo()
            cache_reusadas = ocr.pop("cache_reusadas")
            lat = T.caminho_lateral(processo, doc_id, sha, "e5", raiz)
            nat = {str(p["pagina"]): p.get("texto") or "" for p in e4["paginas"]}
            lat_sha = T.gravar_lateral(lat, {"versao": VERSAO, "processo": processo, "doc_id": doc_id, "entrada_sha": sha,
                                             "e4_texto_sha": e4.get("texto_sha"), "e4_implicito": e4["e4_implicito"],
                                             "nativo": nat, "perfis": {str(p["pagina"]): p["perfil"]
                                                                       for p in e4["paginas"]}, **ocr})
            if ocr["pendentes"]:
                # vazio NUNCA vira feito: nada no PG; o efeito falha e o job volta (ou vai à quarentena, visível)
                ef = {"processo": processo, "doc_id": doc_id, "entrada_sha": sha, "texto_sha": ocr["texto_sha"],
                      "pendentes": ocr["pendentes"], "lateral": str(lat), "gravado": False, "versao": VERSAO,
                      **rasterizacao}
                return Resultado(efeito=ef, eventos=[])
        ef = registrar(con, processo, doc_id, sha, ocr, lat, lat_sha, ctx)
    finally:
        con.close()
    ef["pendentes"] = []
    ef["cache_reusadas"] = cache_reusadas
    ef.update(rasterizacao)
    k = f"{processo}|{doc_id}"
    det = {"sha256": sha, "texto_sha": ocr["texto_sha"]}
    if payload.get("rel"):
        # 3/12/2026: item da fila legada não tem aquisição no PG; sem o `rel` o E6 procurava o PDF pela aquisição e
        # 2.621 confirmar_ocr foram à quarentena («versão binária … sem aquisição no PG») — o caminho segue com o evento
        det["rel"] = str(payload["rel"])
    eventos = [{"fonte": "ocr", "tipo": "texto_novo", "chave": k, "detalhe": det}]
    from compliance_agent.sei import ocr_ia_prova as P
    # SEMPRE vai ao E6 (O8.5, frente B1): a porta do E8 exige a conferência do E6 de todo documento com OCR; só com
    # número crítico, o OCR sem número nunca era conferido e o processo ficava barrado para sempre (330002/028372/2026
    # sei:142180617). Sem número, o E6 grava `confirmado` com 0 números (sem abrir o PDF)
    n_num = sum(len(P.extrair(v["texto"])) for v in ocr["paginas"].values() if v["estado"] == TEXTO)
    eventos.append({"fonte": "ocr", "tipo": "numero_ia", "chave": k, "detalhe": det | {"numeros": n_num}})
    # 26/11/2026: sem `ocr/terminado` — o E7 nascia dele ao mesmo tempo que o E6 e arquivava o original ANTES de o E6
    # conferir o número no PDF («binário não está no disco»); o E7 agora nasce da conclusão do E6 (confirmar_ocr/*)
    return Resultado(efeito=ef, eventos=eventos)


def obter_executores(no: str) -> tuple[Executor, Executor | None]:
    """Injetável nos testes (o real escolhe pelo nó: GPU no it-campo, CPU no resto)."""
    return escolher(no)


def conferir(con, ef: dict) -> dict:
    if ef.get("sem_escaneadas"):            # item legado só nativo: o PDF é a versão e, relido, não tem página escaneada
        p = Path(ef.get("pdf") or "")
        if not p.is_file() or T.sha256_arquivo(p) != ef.get("entrada_sha"):
            return {"ok": False, "motivo": "PDF do item sem página escaneada não confere com a versão"}
        esc = T.extrair(p).get("escaneadas") or []
        return {"ok": not esc, "motivo": "" if not esc else f"o PDF tem página escaneada: {esc[:5]}"}
    if not ef.get("gravado"):
        return {"ok": False, "motivo": f"páginas vazias sem 2ª leitura: {ef.get('pendentes')} (vazio não é feito)"}
    t = transformacao_da_versao(con, ef["processo"], ef["doc_id"], ef["entrada_sha"], ef.get("versao") or VERSAO)
    if t is None:
        return {"ok": False, "motivo": "transformacao ocr desta versão do estágio não está no PG"}
    lat = T.ler_lateral(T.lateral_local(ef["lateral"]))
    if lat is None:
        return {"ok": False, "motivo": "lateral do E5 ausente"}
    d, lat_sha = lat
    pags = d.get("paginas") or {}
    perfis = d.get("perfis") or {}
    nativo = d.get("nativo") or {}
    alvo = [str(n) for n in d.get("alvo") or []]
    compostas = d.get("compostas")
    if compostas is None:                                    # lateral e5-1 (antes da O3.6)
        compostas = (d.get("texto_composto") or "").split(T.QUEBRA)
    c = {"lateral_sha": lat_sha == (t["parametros"] or {}).get("lateral_sha"),
         "saida_sha": t["saida_sha"] == ef["texto_sha"] == T.sha256_texto(d.get("texto_composto") or ""),
         "todas_resolvidas": bool(alvo) and all((pags.get(n) or {}).get("estado") in (TEXTO, VAZIA_CONFERIDA)
                                                for n in alvo),
         "texto_com_bbox": all(util(v["texto"]) and v.get("linhas") and v.get("motor") for v in pags.values()
                               if v["estado"] == TEXTO),
         "vazia_com_dois_motores": all(v.get("conferido_por") and v["conferido_por"] != v["motor"]
                                       for v in pags.values() if v["estado"] == VAZIA_CONFERIDA),
         "nativa_nao_lida": all(perfis.get(n) == T.ESCANEADA for n in pags),
         "img_sha_por_pagina": all(len(v.get("img_sha") or "") == 64 for v in pags.values()),
         "dedup_coerente": all(_dedup_ok(pags, v) for v in pags.values() if v.get("dedup_de")),
         "nativo_preservado": len(compostas) == len(nativo) and all(
             compostas[int(n) - 1].startswith((nativo[n] or "").rstrip()) for n in nativo),
         "compostas_formam_o_texto": T.QUEBRA.join(compostas) == (d.get("texto_composto") or "")}
    # página escaneada em branco: o texto final é igual ao nativo, e a versão (única por conteúdo) já existe com a origem do E4
    c["versao_texto"] = con.execute("SELECT 1 FROM versoes WHERE processo = %s AND doc_id = %s AND sha256 = %s AND "
                                    "hash_de = 'texto'", (ef["processo"], ef["doc_id"], ef["texto_sha"])).fetchone() is not None
    c["ok"] = all(c.values())
    return c


def _dedup_ok(pags: dict, v: dict) -> bool:
    """Reuso de página do mesmo documento: a origem tem a MESMA imagem e o mesmo texto (o reuso do cache não vai ao
    lateral; o registro do cache é conferido na leitura: imagem e motor iguais aos pedidos)."""
    o = pags.get(str(v["dedup_de"].get("pagina"))) or {}
    return o.get("img_sha") == v.get("img_sha") and o.get("texto") == v.get("texto")


def _efeito(payload: dict, ctx: Contexto, resultado: Resultado) -> bool:
    con = T.conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        c = conferir(con, resultado.efeito)
    finally:
        con.close()
    resultado.efeito["conferencia"] = c
    return bool(c["ok"])


ESTAGIO = Estagio(handler=_handler, efeito=_efeito, recursos=["gpu"], prioridade=55,
                  volta={"nos": ["vm3", "vm2"], "nota": "GPU no it-campo; sem ele, RapidOCR na CPU da VM-3 e da VM-2 (§3.5 b)"})
NOS = ["itcampo"]                                  # nó preferido do job (payload.nos); a volta acima são as VMs


# ── ensaio: páginas/min de um executor sobre PDFs reais (cópias), sem PG ────────────────────────────────────────
def ensaio(pdfs: list[Path], n_paginas: int, executor: Executor) -> dict:
    """Lê até `n_paginas` páginas ESCANEADAS (perfil do E4) dos PDFs dados com o executor e mede o tempo. Não grava
    nada no PG; o texto fica só no resultado (contagens), nunca no log."""
    alvo: list[tuple[Path, int]] = []
    for p in pdfs:
        ex = T.extrair(p)
        alvo += [(p, n) for n in ex["escaneadas"]]
        if len(alvo) >= n_paginas:
            break
    alvo = alvo[:n_paginas]
    motor = executor.motor()
    t0 = time.monotonic()
    uteis, vazias, chars = 0, 0, 0
    por_pdf: dict[Path, list[int]] = {}
    for p, n in alvo:
        por_pdf.setdefault(p, []).append(n)
    for p, ns in por_pdf.items():
        for le in executor.ler(p, ns).values():
            if util(le.texto):
                uteis += 1
                chars += len(le.texto.strip())
            else:
                vazias += 1
    s = time.monotonic() - t0
    return {"motor": motor, "paginas": len(alvo), "pdfs": len(por_pdf), "uteis": uteis, "vazias": vazias,
            "chars": chars, "segundos": round(s, 1), "s_por_pagina": round(s / max(len(alvo), 1), 2),
            "paginas_por_min": round(60 * len(alvo) / s, 2) if s else None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="E5 ocr (O3.4)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensaio")
    e.add_argument("--pdf", action="append", required=True)
    e.add_argument("--paginas", type=int, default=20)
    e.add_argument("--executor", choices=["cpu", "gpu", "tesseract"], default="cpu")
    e.add_argument("--saida")
    a = ap.parse_args(argv)
    ex = {"cpu": ExecutorCPU, "gpu": ExecutorGPU, "tesseract": ExecutorTesseract}[a.executor]()
    r = ensaio([Path(p) for p in a.pdf], a.paginas, ex) | {"no": socket.gethostname(),
                                                           "em": time.strftime("%Y-%m-%d %H:%M:%S%z")}
    if a.saida:
        Path(a.saida).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
