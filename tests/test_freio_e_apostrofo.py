# -*- coding: utf-8 -*-
"""Freio de carga único e nome com apóstrofo igual nas duas fontes (25/12/2026)."""
import importlib

import pytest

from compliance_agent.acumulo_cargos import _norm as acumulo
from compliance_agent.detectores.c6_vinculo_politico import _norm_nome as c6
from compliance_agent.nomeados_candidatos import normalizar as nomeados
from tools import freio_carga


@pytest.mark.parametrize("f", [acumulo, c6, nomeados])
def test_apostrofo_e_espaco_sao_o_mesmo_nome(f):
    assert f("Ana D'Ávila") == f("ANA D AVILA")


def test_freio_espera_ate_ter_folga(monkeypatch, capsys):
    medidas = iter([(9.0, 5000), (1.0, 100), (1.0, 5000)])
    monkeypatch.setattr(freio_carga, "_medir", lambda: next(medidas))
    freio_carga.esperar_folga("x", pausa_s=0)
    assert capsys.readouterr().out.count("pausa") == 2


def test_freio_sem_medida_avisa_e_segue(monkeypatch, capsys):
    def sem():
        raise OSError("sem /proc")
    monkeypatch.setattr(freio_carga, "_medir", sem)
    freio_carga.esperar_folga("x")
    assert "indisponível" in capsys.readouterr().out


@pytest.mark.parametrize("m", ["empresas_dump_sweep", "socios_dump_sweep", "empresas_min_build", "socios_reverso_build"])
def test_as_quatro_leituras_usam_o_mesmo_freio(m, monkeypatch):
    chamadas = []
    monkeypatch.setattr(freio_carga, "esperar_folga", chamadas.append)
    importlib.import_module(f"tools.{m}")._guarda_recursos()
    assert len(chamadas) == 1
