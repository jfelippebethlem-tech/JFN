"""O OCR de reserva das VMs (RapidOCR, CPU) lê uma página de números conhecidos, borrada e girada (24/12/2026). É a prova do
ambiente novo em `tools.sincronizar_venv`: versão que não lê tudo certo não entra. Saída 0 = leu todos."""
from __future__ import annotations

import sys

NUMEROS = ("1.234,56", "98.765.432,10", "13/02/2024", "29/11/2026", "11.222.333/0001-81", "45.997.418/0001-53",
           "610.198,00", "7.043,17", "31/08/2025", "804.683,95", "2.016.389,44", "06/09/2023")


def pagina():
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    im = Image.new("L", (1654, 1100), 255)
    d = ImageDraw.Draw(im)
    fonte = ImageFont.load_default(size=30)
    for i, n in enumerate(NUMEROS):
        d.text((150, 90 + i * 78), f"Documento {chr(65 + i)} do processo: {n}", fill=30, font=fonte)
    im = im.rotate(0.5, fillcolor=255).filter(ImageFilter.GaussianBlur(1.1))
    return np.asarray(im.convert("RGB"))


def faltam(texto: str) -> list[str]:
    from compliance_agent.aplicacao.estagios.ocr_recorte import _lidos
    lidos = _lidos(texto)
    return [n for n in NUMEROS if not _lidos(n) <= lidos]


def main() -> int:
    from compliance_agent.aplicacao.estagios.ocr import ExecutorCPU
    resta = faltam(ExecutorCPU().ler_img(pagina()).texto)
    print(f"prova_rapidocr: {len(NUMEROS) - len(resta)} de {len(NUMEROS)}" + (f"; faltaram {resta}" if resta else ""))
    return 1 if resta else 0


if __name__ == "__main__":
    sys.exit(main())
