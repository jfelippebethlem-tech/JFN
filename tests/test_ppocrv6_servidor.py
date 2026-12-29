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


class _Decodificador:
    letras = ["", "a", "b", "c"]

    def decode(self, indice, conf, is_remove_duplicate):
        assert is_remove_duplicate
        saida = []
        for linha, c in zip(indice, conf):
            fica = [k for k, i in enumerate(linha) if i and (k == 0 or i != linha[k - 1])]
            saida.append(("".join(self.letras[linha[k]] for k in fica), float(sum(c[k] for k in fica) / len(fica))))
        return saida


def test_reconhecedor_curto_le_igual_ao_original_em_qualquer_ordem_de_saida():
    """27/12/2026: a placa devolve (índice, maior valor), não a tabela inteira; a leitura não pode mudar."""
    import numpy as np
    prob = np.random.default_rng(7).random((3, 40, 4), dtype="float32")
    d, indice, conf = _Decodificador(), prob.argmax(-1).astype("int32"), prob.max(-1)
    esperado = d.decode(prob.argmax(-1), prob.max(-1), True)
    for saida in ([indice, conf], [conf, indice]):
        textos, confs = S.decodificar_curto(d, saida)
        assert (textos, confs) == ([t for t, _ in esperado], [c for _, c in esperado])


def test_sem_o_modelo_baixado_ou_com_falha_na_copia_vale_o_original(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert S.preparar_reconhecedor() is None
    m = tmp_path / ".paddlex/official_models/PP-OCRv6_medium_rec"
    m.mkdir(parents=True)
    (m / "inference.pdiparams").write_bytes(b"x")

    class Falha:
        exitcode = 1

        def __init__(self, **_): pass
        def start(self): pass
        def join(self, _): pass
        def kill(self): pass

    monkeypatch.setattr(S.multiprocessing, "get_context", lambda _: type("C", (), {"Process": Falha}))
    assert S.preparar_reconhecedor() is None and "segue o original" in capsys.readouterr().out
    pronta = m.with_name(f"{m.name}_curto_{int((m / 'inference.pdiparams').stat().st_mtime)}")
    pronta.mkdir()
    assert S.preparar_reconhecedor() == str(pronta)


def test_so_o_leitor_que_passou_do_limite_de_memoria_e_trocado(monkeypatch):
    """29/12/2026: os dois leitores encheram o teto do serviço e as bibliotecas eram relidas do SSD a 500 MB/s."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(S, "_pronto", lambda: True)
    feitos = []

    def novo():
        feitos.append(ThreadPoolExecutor(1))
        return feitos[-1]
    ls = S.Leitores(2, novo)
    a, b = feitos
    with ls.vaga() as eu:
        eu[2] = S.MB_POR_LEITOR + 1                 # o primeiro inchou
    with ls.vaga() as eu:
        assert eu[0] is b
        eu[2] = 900
    for _ in range(100):
        if len(feitos) == 3 and len(ls.vivos) == 2:
            break
        time.sleep(0.02)
    assert a not in ls.vivos and b in ls.vivos and len(feitos) == 3
    with ls.vaga() as x, ls.vaga() as y:            # as duas vagas continuam existindo
        assert {id(x[0]), id(y[0])} == {id(b), id(feitos[2])}


def test_memoria_devolvida_depois_da_pagina():
    antes = S.devolver_memoria()
    peso = [bytes(1000) for _ in range(200_000)]
    assert S.devolver_memoria() > antes + 100
    del peso
    assert S.devolver_memoria() < antes + 60


def test_leitor_da_o_mesmo_resultado_com_a_pagina_ja_reduzida(monkeypatch):
    """29/12/2026: a gigante é reduzida antes de reservar a placa; o motor tem de receber os mesmos pixels e a mesma escala."""
    np, Image = pytest.importorskip("numpy"), pytest.importorskip("PIL.Image")
    import io
    vistos = []
    monkeypatch.setattr(S, "_ler", lambda img: vistos.append(img) or {"texto": "t", "linhas": [
        {"texto": "t", "bbox": [1.0, 2.0, 3.0, 4.0], "conf": 0.9}]})
    monkeypatch.setattr(S, "PROCESSOS", 1)
    monkeypatch.setattr(S, "devolver_memoria", lambda: 0)
    b = io.BytesIO()
    Image.effect_noise((5000, 3000), 60).convert("RGB").save(b, "BMP")
    dados = b.getvalue()
    assert S.grande(dados)
    assert S._ler_pagina(dados) == S._ler_pagina(S.abrir(dados))
    assert np.array_equal(*vistos)


def test_pagina_grande_so_toma_a_placa_se_nao_couber_ao_lado():
    """29/12/2026: folha ofício (4,8 Mpx) derrubava os modelos da conferência a cada página."""
    oficio, a3 = 1700 * 2806, 4000 * 2828
    assert S.cabe_ao_lado(oficio, 4000) and not S.cabe_ao_lado(oficio, 3000)
    assert not S.cabe_ao_lado(a3, 4000) and S.cabe_ao_lado(a3, 7500)
    assert not S.cabe_ao_lado(oficio, None)                        # sem medida, vale o cuidado antigo


def test_placa_livre_sem_medida_nao_vira_zero(monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 9, "", "falhou"))
    assert S.livre_na_placa() is None
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "5012\n", ""))
    assert S.livre_na_placa() == 5012
