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


def test_corrente_oferece_todos_os_recursos_do_estagio(monkeypatch):
    """28/12/2026: a conferência do OCR pede dois recursos; a corrente oferecia só o 1º e saía em 9 s com 25 mil prontos."""
    pedidos = []
    monkeypatch.setattr(C.fila, "conectar", lambda *a: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(C, "contido", lambda con, no: False)
    monkeypatch.setattr(C.fila, "reservar_lote", lambda con, no, livres, *a, **k: pedidos.append(dict(livres)) or [])
    for tipo in C.TIPOS:
        C.trabalhar(tipo, "itcampo", time.time() + 5)
        assert set(pedidos[-1]) == set(C.estagio_de(tipo).recursos) and min(pedidos[-1].values()) >= 1
    assert len(C.estagio_de("confirmar_ocr").recursos) == 2
