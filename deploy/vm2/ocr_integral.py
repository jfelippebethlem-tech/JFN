# -*- coding: utf-8 -*-
"""OCR local de PDF escaneado, TODAS as páginas (VM-2, `~/sei-pcrj`; só biblioteca padrão, pdfinfo, pdftoppm e tesseract).

26/12/2026: `ccon_anexos` e `sei_pcrj_conferir` liam só as 6 primeiras páginas, sem dizer. Medido: 873 anexos de contrato da Prefeitura
com 10.326 páginas fora do texto. Uma página por vez (contrato de 300 páginas não enche o disco nem a memória). O que não deu para ler
sai DECLARADO no cabeçalho."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path

PRAZO_S = 3600          # por documento
INCOMPLETO = "OCR parcial por falta de tempo"      # erro gravado: o documento volta à fila, depois dos nunca tentados


def total_paginas(pdf: Path | str) -> int:
    saida = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
    return next((int(ln.split()[1]) for ln in saida.splitlines() if ln.startswith("Pages:")), 0)


def _pagina(pdf: Path | str, n: int) -> str | None:
    """Texto da página, '' se em branco, None se não deu para ler."""
    with tempfile.TemporaryDirectory() as d:
        try:
            subprocess.run(["pdftoppm", "-r", "200", "-f", str(n), "-l", str(n), "-png", str(pdf), f"{d}/p"],
                           capture_output=True, timeout=120)
            png = next(Path(d).glob("p*.png"), None)
            if png is None:
                return None
            r = subprocess.run(["tesseract", str(png), "-", "-l", "por"], capture_output=True, timeout=240,
                               env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired:
            return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def faltou_tempo(texto: str | None, prazo_s: float, rodada_s: float) -> bool:
    """Leitura parcial que começou com menos de meia rodada: vale tentar de novo com mais tempo. Se já teve meia rodada ou mais, fica
    como está (declarada PARCIAL), senão o documento gigante voltaria toda noite."""
    return prazo_s < rodada_s / 2 and (texto or "").startswith("[OCR PARCIAL")


def ocr_pdf(pdf: Path | str, prazo_s: float = PRAZO_S) -> str:
    """'' quando nenhuma página tem texto; senão `[OCR N pág.]` ou `[OCR PARCIAL: lidas N de T páginas; faltam …]` e o texto."""
    total, fim = total_paginas(pdf), time.monotonic() + prazo_s
    lidas, faltam, sem_tempo = [], [], False
    for n in range(1, total + 1):
        sem_tempo = sem_tempo or time.monotonic() >= fim
        t = None if sem_tempo else _pagina(pdf, n)
        if t is None:
            faltam.append(n)
        else:
            lidas.append(t)
    texto = "\n".join(lidas).strip()
    if len(texto) < 40 and not sem_tempo:
        return ""
    cab = f"[OCR {total} pág.]" if not faltam else (
        f"[OCR PARCIAL: lidas {len(lidas)} de {total} páginas; faltam {', '.join(map(str, faltam[:20]))}{'…' if len(faltam) > 20 else ''}]")
    return f"{cab}\n{texto}"
