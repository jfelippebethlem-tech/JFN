# -*- coding: utf-8 -*-
"""Data de assinatura eletrônica possível: ninguém assina no futuro nem antes de haver SEI.

27/12/2026: o OCR leu um ano «2222» e um «31/12/2026» em rodapés do SEI, e «a última assinatura» de dois processos virou
essa data (atraso de 71.464 dias). A regra vale só para ASSINATURA: vigência e validade podem ser futuras.
Todo leitor de «assinado eletronicamente» passa por aqui (`tests/test_catraca_data_assinatura.py`).
"""
from __future__ import annotations

from datetime import date, timedelta

PRIMEIRO_ANO = 2009   # nenhum ato do acervo tem assinatura eletrônica anterior


def possivel(d: date | None, hoje: date | None = None) -> bool:
    """Um dia de folga: os nós rodam em UTC e o SEI, em Brasília."""
    return d is not None and d.year >= PRIMEIRO_ANO and d <= (hoje or date.today()) + timedelta(days=1)
