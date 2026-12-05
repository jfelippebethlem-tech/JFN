# -*- coding: utf-8 -*-
"""Servidor PP-OCRv6 do it-campo (5/12/2026): CUDA sem memória ENVENENA o processo — depois do 1º OOM até imagem de
200×100 dava 500 (12 jobs na quarentena), enquanto um processo novo alocava 5 GB na mesma placa. O 500 sai com o motivo,
vai ao log e o processo sai para o systemd (Restart=always) religar; erro de imagem só responde 500."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("numpy")
_ARQ = Path(__file__).resolve().parents[1] / "deploy/itcampo/ocr_gpu/ppocrv6_servidor.py"
_spec = importlib.util.spec_from_file_location("ppocrv6_servidor", _ARQ)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

OOM = ("(External) CUDA error(2), out of memory. \n  [Hint: 'cudaErrorMemoryAllocation'. The API call failed because "
       "it was unable to allocate enough memory to perform the requested operation. ] "
       "(at /paddle/paddle/phi/backends/gpu/cuda/cuda_info.cc:286)\n")


class Handler:
    def __init__(self):
        self.respostas = []

    def _json(self, cod, obj):
        self.respostas.append((cod, obj))


def test_oom_de_cuda_responde_500_com_motivo_loga_e_sai_para_religar(capsys):
    h, saidas = Handler(), []
    S._falha(h, OSError(OOM), sair=saidas.append)
    assert h.respostas == [(500, {"erro": f"OSError: {OOM[:300]}"})]
    assert saidas == [1]                                         # processo envenenado: o systemd religa
    assert "out of memory" in capsys.readouterr().out             # e o journal mostra a causa


def test_erro_de_imagem_responde_500_e_loga_sem_sair(capsys):
    h, saidas = Handler(), []
    S._falha(h, ValueError("cannot identify image file"), sair=saidas.append)
    assert h.respostas == [(500, {"erro": "ValueError: cannot identify image file"})]
    assert saidas == []
    assert "cannot identify image file" in capsys.readouterr().out
