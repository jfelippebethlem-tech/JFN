# -*- coding: utf-8 -*-
"""28/12/2026: com o it-campo desligado, cada texto sem endereço custava uma varredura de 11 s no banco."""
import os
import tempfile
import time

import pytest

from compliance_agent.aplicacao.estagios import binario_onde as B
from compliance_agent.fluxo.fila import Adiado


def test_uma_varredura_a_cada_dez_minutos_e_o_job_sempre_espera(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    vezes = []
    monkeypatch.setattr(B, "adiar_sem_alcance", lambda fora, tipos: vezes.append(tipos))
    for _ in range(5):
        with pytest.raises(Adiado):
            B.esperar_no(["itcampo"], ("texto",), "espera")
    assert vezes == [("texto",)]
    with pytest.raises(Adiado):                    # outro tipo tem a vez dele
        B.esperar_no(["itcampo"], ("ocr",), "espera")
    assert len(vezes) == 2
    for m in tmp_path.iterdir():
        os.utime(m, (time.time() - B.ENTRE_VARREDURAS_S - 1,) * 2)
    with pytest.raises(Adiado):
        B.esperar_no(["itcampo"], ("texto",), "espera")
    assert len(vezes) == 3
