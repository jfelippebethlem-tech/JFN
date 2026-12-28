# -*- coding: utf-8 -*-
"""28/12/2026: a rede solta na casa da Vivo não pode ir junto para a Nárnia, onde derruba as TVs."""
import json
import subprocess

import pytest

from tools import rede_por_casa as R


@pytest.fixture
def m(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "ESTADO", tmp_path / "e.json")
    r = type("M", (), {"mac": "D4-D6-DF-AD-7B-79", "vms": [], "ps": [], "vm_ok": True})()

    def ps(c):
        r.ps.append(c)
        saida = f"MAC={r.mac}" if "MAC=" in c else "QOS-OK"
        return subprocess.CompletedProcess([], 0, saida if r.mac else "", "")
    monkeypatch.setattr(R, "_ps", ps)
    monkeypatch.setattr(R, "_vm", lambda *a: r.vms.append(a) or r.vm_ok)
    return r


def test_troca_de_casa_troca_o_limite_uma_vez(m):
    assert R.main(["--aplicar"]) == 0 and ("vm3-ts", 40, 30) in m.vms and "90000000" in m.ps[-1]
    m.vms.clear()
    assert R.main(["--aplicar"]) == 0 and m.vms == []                       # mesma casa: não mexe
    m.mac = "48-22-54-24-59-AC"
    assert R.main(["--aplicar"]) == 0 and ("vm3-ts", 3, 18) in m.vms and "13000000" in m.ps[-1]


def test_casa_desconhecida_usa_o_limite_baixo_e_falha_tenta_de_novo(m):
    m.mac, m.vm_ok = "AA-BB-CC-00-11-22", False
    assert R.main(["--aplicar"]) == 2 and not R.ESTADO.exists()
    m.vm_ok = True
    assert R.main(["--aplicar"]) == 0 and ("vm1", 2, 2) in m.vms
    assert json.loads(R.ESTADO.read_text()) == {"casa": "desconhecida"}


def test_desligado_ou_sem_aplicar_nao_muda_nada(m):
    assert R.main([]) == 0 and m.vms == []
    m.mac = ""
    assert R.main(["--aplicar"]) == 0 and m.vms == [] and not R.ESTADO.exists()
