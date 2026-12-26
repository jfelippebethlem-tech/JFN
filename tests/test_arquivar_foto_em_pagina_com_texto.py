"""Foto dentro de página COM texto tem de virar página fotográfica no acervo (26/12/2026, peça 97157422)."""
from __future__ import annotations

import io
import json

import numpy as np
import pymupdf as fitz
import pytest
from PIL import Image

from tools import sei_arquivar as SA

TEXTO = "Totem 29 instalado na Avenida, com painel de LED, gerador e câmera, durante o Carnaval de 2025. " * 4


def _png(im: Image.Image) -> bytes:
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _foto() -> bytes:
    """Gradiente colorido com ruído: cor e meio-tom contínuo, como fotografia."""
    y, x = np.mgrid[0:300, 0:400]
    a = np.stack([90 + x / 5, 60 + y / 3, 150 - x / 6], axis=2) + np.random.default_rng(1).normal(0, 8, (300, 400, 3))
    return _png(Image.fromarray(a.clip(0, 255).astype("uint8")))


def _scan() -> bytes:
    """Folha escaneada: papel branco com linhas pretas de texto."""
    a = np.full((800, 600, 3), 250, "uint8")
    for y in range(60, 760, 18):
        a[y:y + 5, 50:550:2] = 20
    return _png(Image.fromarray(a))


def _timbre() -> bytes:
    """Papel timbrado como imagem de fundo: folha branca, logotipo e faixa vermelhos com meio-tom."""
    a = np.full((842, 595, 3), 255, "uint8")
    a[30:110, 180:420] = (200, 60, 60)
    a[770:842] = (190, 20, 30)
    return _png(Image.fromarray(a))


def _montar(tmp_path, titulo, paginas):
    origem, destino = tmp_path / "integra_x", tmp_path / "arq"
    origem.mkdir()
    doc = fitz.open()
    for img, caixa in paginas:
        pg = doc.new_page()
        pg.insert_textbox(fitz.Rect(50, 40, 550, 200), TEXTO, fontsize=10)
        if img:
            pg.insert_image(fitz.Rect(*caixa), stream=img, keep_proportion=False)
    doc.save(origem / "000.pdf")
    (origem / "manifest.json").write_text(json.dumps([{"i": 0, "titulo": titulo}]), encoding="utf-8")
    m = SA.arquivar(origem, destino, ocr=False)
    return m["docs"][0], destino


def test_foto_com_legenda_longa_e_guardada(tmp_path):
    d, destino = _montar(tmp_path, "Foto Carnaval 2025: Tecnologia e Segurança (97157422)",
                         [(_foto(), (60, 250, 530, 600)), (None, None), (_foto(), (60, 250, 260, 400))])
    assert d["chars"] > 600
    assert d["fotos"] == ["fotos/000_p01.jpg", "fotos/000_p03.jpg"]
    assert all((destino / f).stat().st_size > 1000 for f in d["fotos"])


@pytest.mark.parametrize("img,caixa", [(_scan(), (0, 0, 595, 842)), (_timbre(), (0, 0, 595, 842)),
                                       (_foto(), (270, 210, 330, 260))])
def test_escaneado_timbre_e_brasao_nao_sao_foto(tmp_path, img, caixa):
    d, _ = _montar(tmp_path, "Contrato 12/2025 (1)", [(img, caixa)])
    assert d["fotos"] == []


def test_corte_do_teto_e_declarado(tmp_path, monkeypatch):
    monkeypatch.setattr(SA, "_MAX_FOTOS_DOC", 2)
    d, _ = _montar(tmp_path, "Anexo I (2)", [(_foto(), (60, 250, 530, 600))] * 3)
    assert len(d["fotos"]) == 2 and d["fotos_fora_do_teto"] == 1
