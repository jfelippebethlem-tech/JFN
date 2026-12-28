# -*- coding: utf-8 -*-
"""28/12/2026: OCR em corrente. O documento longo não pode perder a posse nem ser dado por preso."""
import time
from types import SimpleNamespace

from compliance_agent.fluxo import corrente as C


def _fila_falsa(monkeypatch, cai=False):
    vistos = []

    def conectar(*a):
        if cai:
            raise OSError("banco fora")
        return SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(C.fila, "conectar", conectar)
    monkeypatch.setattr(C.fila, "heartbeats", lambda c, fichas, prazo: vistos.append(list(fichas)))
    monkeypatch.setattr(C, "RENOVAR_S", 0.02)
    return vistos


def test_documento_longo_renova_a_posse_dele_e_dos_que_esperam(monkeypatch):
    vistos = _fila_falsa(monkeypatch)
    with C.posse([7, 8], "ocr", None, None):
        time.sleep(0.15)
    n = len(vistos)
    assert n >= 2 and vistos[0] == [7, 8]
    time.sleep(0.08)
    assert len(vistos) == n                                     # terminou: para de renovar


def test_estagio_leve_nao_abre_conexao_e_banco_fora_nao_derruba(monkeypatch):
    vistos = _fila_falsa(monkeypatch)
    with C.posse([7], "texto", None, None):
        time.sleep(0.06)
    assert not vistos
    _fila_falsa(monkeypatch, cai=True)
    with C.posse([7], "ocr", None, None):
        time.sleep(0.06)


def test_so_o_estagio_longo_ganha_prazo_longo():
    assert set(C.LONGOS) <= set(C.TIPOS) and "texto" not in C.LONGOS
    assert min(C.LONGOS.values()) > C.PRESO_S > C.RENOVAR_S
