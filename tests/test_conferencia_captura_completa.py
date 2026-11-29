# -*- coding: utf-8 -*-
"""Dono 29/11/2026: «primeiro captura todos os documentos e só depois faz qualquer perícia» — a conferência do Opus
só pega item de processo com captura COMPLETA e laudo posterior a ela; o resto fica pendente."""
from compliance_agent.llm import conferencia_opus as C


def test_so_confere_processo_completo_e_laudo_depois_da_captura(monkeypatch):
    monkeypatch.setenv("JFN_CONFERENCIA_SO_CAPTURA_COMPLETA", "1")
    estado = {"SEI-1/1/2025": (True, "", "2026-11-20T10:00:00+00:00"),
              "SEI-2/1/2025": (False, "documento de OCR ainda não confirmado", "2026-11-20T10:00:00+00:00")}
    monkeypatch.setattr("compliance_agent.leitura_integral.portao_do_processo",
                        lambda n: estado.get(n.removeprefix("sei:"), (False, "sem acervo capturado", None)))
    assert C.conferivel("sei:SEI-1/1/2025", "2026-11-21T09:00:00")
    assert not C.conferivel("sei:SEI-1/1/2025", "2026-11-19T09:00:00")      # laudo ANTES da captura fechar
    assert not C.conferivel("sei:SEI-2/1/2025", "2026-11-21T09:00:00")      # OCR pendente
    assert not C.conferivel("sei:SEI-9/1/2025", "2026-11-21T09:00:00")      # sem acervo
    assert C.conferivel("lote:camada_subjetiva:7", None)                     # item sem processo: sempre
    monkeypatch.setenv("JFN_CONFERENCIA_SO_CAPTURA_COMPLETA", "0")
    assert C.conferivel("sei:SEI-2/1/2025", "2026-11-21T09:00:00")
