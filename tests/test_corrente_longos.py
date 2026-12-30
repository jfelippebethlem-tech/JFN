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
    with C.posse([7, 8], None, None):
        time.sleep(0.15)
    n = len(vistos)
    assert n >= 2 and vistos[0] == [7, 8]
    time.sleep(0.08)
    assert len(vistos) == n                                     # terminou: para de renovar


def test_documento_curto_nao_abre_conexao_e_banco_fora_nao_derruba(monkeypatch):
    vistos = _fila_falsa(monkeypatch)
    monkeypatch.setattr(C, "RENOVAR_S", 60.0)
    with C.posse([7], None, None):
        time.sleep(0.06)
    assert not vistos
    _fila_falsa(monkeypatch, cai=True)
    with C.posse([7], None, None):
        time.sleep(0.06)


def test_so_o_estagio_longo_ganha_prazo_longo():
    assert set(C.LONGOS) <= set(C.TIPOS) and "texto" not in C.LONGOS
    assert min(C.LONGOS.values()) > C.PRESO_S > C.RENOVAR_S


def test_texto_longo_so_e_dado_por_preso_no_prazo_do_proprio_estagio():
    """29/12/2026: catálogo de 197 páginas morto aos 7 min, cinco vezes, com o E4 permitindo 31."""
    from compliance_agent.aplicacao.estagios import estagio_de
    assert C.PRESO_DO_TIPO["texto"] == 1860.0 and set(C.LONGOS) < set(C.PRESO_DO_TIPO)
    assert estagio_de("texto") is not None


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


def test_colega_segue_so_enquanto_o_documento_longo_comecou_antes_do_fim(monkeypatch):
    """29/12/2026: três dos quatro trabalhadores da conferência ficaram 24 min parados à espera de um PDF, com 25 mil na fila."""
    from compliance_agent.fluxo import corrente as C
    agora = [1000.0]
    monkeypatch.setattr(C.time, "time", lambda: agora[0])
    ate = 900.0
    assert C._colega_no_longo([0.0, 800.0], 0, ate)                  # o colega ainda está no longo
    assert not C._colega_no_longo([0.0, 800.0], 1, ate)              # o próprio documento não conta
    assert not C._colega_no_longo([0.0, 950.0], 0, ate)              # começou depois do fim: não estende
    assert not C._colega_no_longo([0.0, 0.0], 0, ate) and not C._colega_no_longo(None, 0, ate)
    # 30/12/2026: pego 4 min depois do fim, levou mais de 45 min e deixou três vagas da conferência paradas com 26 mil na fila
    agora[0] = 950.0 + C.LONGO_S + 1
    assert C._colega_no_longo([0.0, 950.0], 0, ate)                  # virou documento longo: os outros seguem
    assert not C._colega_no_longo([0.0, 950.0], 1, ate)
    agora[0] = ate + C.ALEM_DO_FIM_S
    assert not C._colega_no_longo([0.0, 950.0], 0, ate)              # e tem limite


def test_depois_do_fim_reserva_um_por_vez_e_para_quando_o_longo_acaba(monkeypatch):
    import multiprocessing
    from types import SimpleNamespace as N

    from compliance_agent.fluxo import corrente as C
    turma, pedidos, feitos = multiprocessing.get_context("spawn").Array("d", 2), [], []
    turma[1] = 50.0                                                  # o colega começou antes do fim
    monkeypatch.setattr(C.fila, "conectar", lambda *a, **k: N(close=lambda: None, execute=lambda *a: None))
    monkeypatch.setattr(C, "contido", lambda *a: False)
    monkeypatch.setattr(C, "_viva", lambda con, *a: con)
    monkeypatch.setattr(C.fila, "reservar_lote", lambda *a, **k: pedidos.append(k["maximo"]) or [N(ficha=len(pedidos))])

    def um(con, job, *a):
        assert turma[0] > 0                                          # os colegas veem este documento em curso
        feitos.append(job.ficha)
        if len(feitos) == 3:
            turma[1] = 0.0                                           # o longo terminou
        return "feito"
    monkeypatch.setattr(C, "um", um)
    monkeypatch.setattr(C, "posse", lambda *a: __import__("contextlib").nullcontext())
    assert C.trabalhar("confirmar_ocr", "itcampo", C.time.time() - 60, turma=turma, eu=0) == {"feito": 3}
    assert pedidos == [1, 1, 1] and turma[0] == 0.0


def test_ocr_avisa_que_esta_andando_a_cada_pagina_e_a_cada_lote(monkeypatch, tmp_path):
    """30/12/2026: 1.102 páginas com 6.192 números foram mortas aos 60 min em pleno trabalho, sem nenhum sinal, e recomeçaram do zero."""
    import contextlib

    import numpy as np
    import pymupdf

    from compliance_agent import sinal_de_vida as V
    from compliance_agent.aplicacao.estagios import ocr as O
    from compliance_agent.aplicacao.estagios import ocr_recorte as R
    pulsos = []
    monkeypatch.setattr(V, "PULSO", lambda: pulsos.append(1))
    pdf = tmp_path / "a.pdf"
    with pymupdf.open() as d:
        for _ in range(3):
            d.new_page(width=80, height=80)
        d.save(pdf)
    assert len(list(O._imagens(pdf, [1, 2, 3]))) == 3 and len(pulsos) == 3
    pulsos.clear()
    with O.rasterizacao_unica(1 << 20):
        assert len(list(O._imagens(pdf, [1, 2, 3]))) == 3 and len(pulsos) == 3
    pulsos.clear()
    monkeypatch.setattr(R, "vez_na_placa", contextlib.nullcontext)
    leitor = R.LeitorVLM.__new__(R.LeitorVLM)
    monkeypatch.setattr(leitor, "_pedir", lambda pngs: ["x"] * len(pngs))
    recortes = {str(i): np.zeros((4, 4, 3), dtype=np.uint8) for i in range(R.VLM_LOTE + 1)}
    assert len(list(leitor.ler_folha(recortes))) == 2 and len(pulsos) == 2
