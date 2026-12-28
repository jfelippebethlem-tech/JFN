# -*- coding: utf-8 -*-
"""28/12/2026: a rede solta na casa da Vivo não pode ir junto para a Nárnia, onde derruba as TVs."""
import json
import subprocess

import pytest

from tools import rede_por_casa as R


@pytest.fixture
def m(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "ESTADO", tmp_path / "e.json")
    r = type("M", (), {"mac": "D4-D6-DF-AD-7B-79", "vms": [], "ps": [], "linux": [], "vm_ok": True})()

    def ps(c):
        r.ps.append(c)
        saida = f"MAC={r.mac}" if "MAC=" in c else "QOS-OK"
        return subprocess.CompletedProcess([], 0, saida if r.mac else "", "")
    monkeypatch.setattr(R, "_ps", ps)
    monkeypatch.setattr(R, "_vm", lambda *a: r.vms.append(a) or r.vm_ok)
    monkeypatch.setattr(R, "_linux", lambda solto: r.linux.append(solto) or True)
    return r


def test_troca_de_casa_troca_o_limite_uma_vez(m):
    assert R.main(["--aplicar"]) == 0 and ("vm3-ts", 400, 400) in m.vms and "900000000" in m.ps[-1] and m.linux == [True]
    m.vms.clear()
    assert R.main(["--aplicar"]) == 0 and m.vms == []                       # mesma casa: não mexe
    m.mac = "48-22-54-24-59-AC"
    assert R.main(["--aplicar"]) == 0 and ("vm3-ts", 3, 18) in m.vms and "13000000" in m.ps[-1]
    assert m.linux == [True, True, False]                                   # o do Linux é conferido toda vez


def test_casa_desconhecida_usa_o_limite_baixo_e_falha_tenta_de_novo(m):
    m.mac, m.vm_ok = "AA-BB-CC-00-11-22", False
    assert R.main(["--aplicar"]) == 2 and not R.ESTADO.exists()
    m.vm_ok = True
    assert R.main(["--aplicar"]) == 0 and ("vm1", 2, 2) in m.vms
    assert json.loads(R.ESTADO.read_text())["casa"] == "desconhecida"


def test_desligado_ou_sem_aplicar_nao_muda_nada(m):
    assert R.main([]) == 0 and m.vms == []
    m.mac = ""
    assert R.main(["--aplicar"]) == 0 and m.vms == [] and not R.ESTADO.exists()


@pytest.mark.parametrize("solto,tc,mexe", [(True, "qdisc htb 1: root", " solta"), (True, "qdisc mq 0: root", None),
                                           (False, "qdisc mq 0: root", ""), (False, "qdisc htb 1: root", None)])
def test_teto_do_linux_so_muda_se_estiver_diferente(monkeypatch, solto, tc, mexe):
    cmds = []
    monkeypatch.setattr(R.subprocess, "run", lambda c, **k: cmds.append(c[-1]) or subprocess.CompletedProcess(c, 0, tc, ""))
    assert R._linux(solto)
    assert cmds[1:] == ([] if mexe is None else ["wsl -d Ubuntu -u root -- /usr/local/sbin/jfn-rede" + mexe])


def test_numeros_novos_na_mesma_casa_sao_aplicados(m, monkeypatch):
    R.ESTADO.write_text(json.dumps({"casa": "felippe"}))                    # estado antigo, sem os números
    assert R.main(["--aplicar"]) == 0 and ("vm1", 400, 400) in m.vms
    m.vms.clear()
    monkeypatch.setitem(R.PERFIS, "felippe", ({"vm1": (50, 50)}, 60, True))
    assert R.main(["--aplicar"]) == 0 and m.vms == [("vm1", 50, 50)]
