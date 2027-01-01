# -*- coding: utf-8 -*-
"""28/12/2026: o leitor de páginas e a conferência disputavam a placa (1.824 páginas por hora juntos, ~6.500 sozinho)."""
import importlib.util
import threading
import time
from pathlib import Path

PASTA = Path(__file__).resolve().parents[1] / "deploy" / "itcampo" / "ocr_gpu"


def _modulo(nome):
    spec = importlib.util.spec_from_file_location(nome, PASTA / f"{nome}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


V = _modulo("vez_da_placa")


def test_paginas_juntas_e_o_lote_sozinho(tmp_path):
    a, b = V.Vez(str(tmp_path)), V.Vez(str(tmp_path))          # dois servidores
    dentro, visto = [], []

    def lote():
        with b.lote():
            visto.append(list(dentro))
    with a.pagina(), a.pagina():                               # páginas entram juntas
        dentro.append("pagina")
        t = threading.Thread(target=lote)
        t.start()
        time.sleep(0.15)
        assert not visto                                       # o lote espera as que já estão na placa
        dentro.clear()
    t.join(5)
    assert visto == [[]]


def test_pagina_nova_nao_passa_na_frente_do_lote_que_espera(tmp_path):
    v, ordem = V.Vez(str(tmp_path)), []

    def lote():
        with v.lote():
            ordem.append("lote")

    def pagina():
        with v.pagina():
            ordem.append("pagina")
    with v.pagina():
        t1 = threading.Thread(target=lote)
        t1.start()
        time.sleep(0.15)
        t2 = threading.Thread(target=pagina)
        t2.start()
        time.sleep(0.15)
        assert ordem == []
    t1.join(5)
    t2.join(5)
    assert ordem == ["lote", "pagina"]


def test_a_conferencia_descansa_com_pagina_na_placa_e_segue_direto_sem(tmp_path):
    agora = [0.0]

    def dorme(s):
        agora[0] += s
    v = V.Vez(str(tmp_path), relogio=lambda: agora[0], dorme=dorme)
    with v.lote():
        agora[0] += 7
    with v.lote():                                             # placa sem página por SEM_PAGINA: não espera o descanso todo
        assert 7 + V.SEM_PAGINA <= agora[0] < 7 + V.SEM_PAGINA + 0.5
        agora[0] = 14.0
    v._volta = 14 + 7 * V.FOLGA
    soltou = []

    def dorme_e_solta(s):                                      # a página sai só depois do descanso
        agora[0] += s
        if agora[0] >= 14 + 7 * V.FOLGA and not soltou:
            soltou.append(agora[0])
            pag.__exit__(None, None, None)
    v._dorme = dorme_e_solta
    pag = v.pagina()
    pag.__enter__()
    with v.lote():
        assert agora[0] >= 14 + 7 * V.FOLGA
        agora[0] += 1000                                       # modelo relido do disco: o descanso tem teto
    assert v._volta - agora[0] == V.DESCANSO_MAX


def test_respiro_entre_duas_paginas_nao_fura_o_descanso(tmp_path):
    """1º/01/2027: um respiro de 0,1 s bastava, e a conferência segurava a placa 58% do tempo."""
    agora, passos, pag = [0.0], [0], []
    v = V.Vez(str(tmp_path), relogio=lambda: agora[0])

    def dorme(s):                                              # 0,5 s de página, 0,2 s de respiro, até o fim do descanso
        agora[0] += s
        passos[0] += 1
        if pag and (passos[0] % 7 == 6 or agora[0] >= 20):
            pag.pop().__exit__(None, None, None)
        elif not pag and passos[0] % 7 == 1 and agora[0] < 19:
            pag.append(v.pagina())
            pag[-1].__enter__()
    v._dorme, v._volta = dorme, 20.0
    with v.lote():
        assert agora[0] >= 20


def test_pagina_gigante_pede_a_memoria_sem_travar_com_o_lote_que_espera(tmp_path):
    """A gigante segura a vez e chama `soltar`; o lote que espera a vez não pode estar com a trava do `soltar`."""
    S, vez = _modulo("vlm_servidor"), V.Vez(str(tmp_path))
    placa = S.Placa(lambda nome: lambda dados: ["x"] * len(dados), vez=vez.lote)
    assert placa.ler("glm-ocr", [b"1"]) == ["x"]
    lidos = []
    with vez.pagina():
        t = threading.Thread(target=lambda: lidos.append(placa.ler("glm-ocr", [b"2"])))
        t.start()
        time.sleep(0.2)
        solta = threading.Thread(target=placa.soltar)
        solta.start()
        solta.join(3)
        assert not solta.is_alive() and not lidos
    t.join(5)
    assert lidos == [["x"]] and placa.conta["lotes"] == 2


def test_pesos_saem_do_disco_antes_da_vez_e_so_quando_o_modelo_nao_esta_na_placa(tmp_path):
    """29/12/2026: 276 dos 487 s da conferência eram leitura do SSD com a placa reservada e as páginas esperando."""
    import contextlib
    S, passos = _modulo("vlm_servidor"), []

    @contextlib.contextmanager
    def vez():
        passos.append("vez")
        yield
    placa = S.Placa(lambda nome: passos.append("carrega") or (lambda dados: ["x"] * len(dados)), vez=vez,
                    aquecer=lambda nome: passos.append(f"disco {nome}"))
    placa.ler("glm-ocr", [b"1"])
    placa.ler("glm-ocr", [b"2"])
    assert passos == ["disco glm-ocr", "vez", "carrega", "vez"]
    (tmp_path / "glm-ocr").mkdir()
    (tmp_path / "glm-ocr" / "model.safetensors").write_bytes(b"x" * 100)
    S.aquecer("glm-ocr", tmp_path)
    S.aquecer("ausente", tmp_path)                             # sem o modelo, quem reclama é a carga


def test_pagina_presa_e_reconhecida_e_a_que_termina_nao():
    """29/12/2026: a placa parou de responder e os leitores ficaram 23 min «prontos», sem vigia que percebesse."""
    agora = [0.0]
    r = V.Relogio(relogio=lambda: agora[0])
    with r.medir():
        agora[0] = 100.0
        with r.medir():
            agora[0] = 230.0
            assert not r.preso()
        agora[0] = 241.0
        assert r.preso()
    assert not r.preso()
