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


def test_pagina_gigante_e_reduzida_antes_de_abrir_e_caixas_voltam_a_escala_original(tmp_path):
    """5/12/2026 16h30: página escaneada de 228.922.500 px estourou o limite do Pillow (DecompressionBombError, 500).
    O PP-OCR já reduz tudo a 4.000 px no lado maior — reduzir ANTES dá a mesma leitura sem 690 MB de RGB na memória.
    As caixas e a largura/altura voltam na escala da imagem enviada (o cliente não percebe a redução)."""
    Image = pytest.importorskip("PIL.Image")
    import io
    b = io.BytesIO()
    Image.new("1", (14000, 13100)).save(b, "PNG")                # 183,4 Mpx > 178.956.970 do Pillow
    img, fator, (larg, alt) = S.abrir(b.getvalue())
    assert img.shape[1] == 4000 and (larg, alt) == (14000, 13100) and fator == pytest.approx(3.5)
    linhas = S.reescalar([{"texto": "x", "bbox": [10.0, 20.0, 100.0, 40.0], "conf": 0.9}], fator)
    assert linhas[0]["bbox"] == [35.0, 70.0, 350.0, 140.0]
    b = io.BytesIO()
    Image.new("RGB", (800, 600)).save(b, "PNG")
    img, fator, dims = S.abrir(b.getvalue())
    assert img.shape[:2] == (600, 800) and fator == 1.0 and dims == (800, 600)    # pequena: intocada


def test_qualquer_erro_de_cuda_envenena_e_sai(capsys):
    """11/12/2026: CUDA 999 depois da troca do driver — toda página falhava com /saude dizendo «pronto»."""
    h, saidas = Handler(), []
    S._falha(h, OSError("(External) CUDA error(999), unknown error."), sair=saidas.append)
    assert saidas == [1]


def test_porta_comuns_juntas_e_a_grande_sozinha():
    """23/12/2026: a A4 pede 2,5 GB da placa e a de 4000 px, 6,4 GB: duas grandes juntas derrubam o leitor."""
    import threading
    import time
    porta, dentro, junto = S.Porta(), [], []

    def passar(grande):
        with porta.passar(grande):
            dentro.append(grande)
            junto.append(list(dentro))
            time.sleep(0.03)
            dentro.remove(grande)
    ts = [threading.Thread(target=passar, args=(g,)) for g in (False, False, True, False, True, False)]
    [t.start() for t in ts]
    [t.join(5) for t in ts]
    assert len(junto) == 6 and all(x == [True] for x in junto if True in x)
    assert any(len(x) > 1 for x in junto)


def test_grande_e_so_acima_do_a4():
    import io

    from PIL import Image

    def png(tam):
        b = io.BytesIO()
        Image.new("L", tam).save(b, format="PNG")
        return b.getvalue()
    assert not S.grande(png((1654, 2339))) and S.grande(png((2900, 4000)))
