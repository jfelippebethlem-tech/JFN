# -*- coding: utf-8 -*-
"""`tools/ensaio_a_conferir`: só entra o processo preso por NADA além do número não confirmado."""
from tools.ensaio_a_conferir import so_a_conferir

A = {"doc_id": "sei:1", "motivo": "OCR ainda não confirmado pelo E6: conferência 'a_conferir'"}
RESTRITO = {"doc_id": "sei:2", "motivo": "restrito no SEI: pesquisa pública e conferência de autenticidade sem acesso — INDISPONÍVEL, não ausência"}


def test_so_o_motivo_autorizado():
    assert so_a_conferir([A, RESTRITO]) == ["sei:1"]
    for outro in ("OCR ainda não confirmado pelo E6: sem conferência do E6 para este texto",
                  "OCR ainda não confirmado: página escaneada sem saída do E5", "sem texto do E4"):
        assert so_a_conferir([A, {"doc_id": "sei:3", "motivo": outro}]) == []
    assert so_a_conferir([RESTRITO]) == [] and so_a_conferir([]) == []
