# -*- coding: utf-8 -*-
"""2/12/2026 (dono: «a fila de OCR tem que funcionar sempre… e tudo tem que sair perfeito»): a trava da GPU segurava
o documento INTEIRO — um PDF longo (25+ min) parava a fila de 698. Com N vagas, outro documento manda páginas ao vLLM
ao mesmo tempo (ele junta em lote). A vaga 0 continua sendo `e5.lock` (o lote legado e a sombra O3.6 usam a mesma)."""
import threading

from compliance_agent.aplicacao.estagios import ocr as O


def _tentar_em_thread():
    pegou = threading.Event()

    def alvo():
        with O._trava_gpu():
            pegou.set()
    t = threading.Thread(target=alvo, daemon=True)
    t.start()
    return pegou


def test_segunda_leitura_entra_com_duas_vagas(tmp_path, monkeypatch):
    monkeypatch.setenv(O.ENV_TRAVA_GPU, str(tmp_path / "e5.lock"))
    monkeypatch.setenv("JFN_OCR_GPU_VAGAS", "2")
    with O._trava_gpu():
        assert _tentar_em_thread().wait(3)                    # a 2ª leitura não espera a 1ª
    assert (tmp_path / "e5.lock").exists() and (tmp_path / "e5.lock.1").exists()


def test_uma_vaga_continua_serializando(tmp_path, monkeypatch):
    monkeypatch.setenv(O.ENV_TRAVA_GPU, str(tmp_path / "e5.lock"))
    monkeypatch.setenv("JFN_OCR_GPU_VAGAS", "1")
    with O._trava_gpu():
        pegou = _tentar_em_thread()
        assert not pegou.wait(1)                             # espera a 1ª soltar
    assert pegou.wait(3)
