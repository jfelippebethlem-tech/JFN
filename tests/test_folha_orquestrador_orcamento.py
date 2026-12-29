"""9/12/2026: o coletor do Estado (último) recebe o tempo que SOBRA até o teto da rotina, não 600 s fixos."""
import sys
import types

import pytest

from compliance_agent.collectors import folha_orquestrador as O


def test_estado_recebe_o_que_sobra_e_declara_quando_nao_sobra(monkeypatch):
    pedidos = []
    falso = types.SimpleNamespace(coletar=lambda segundos: pedidos.append(segundos) or {"ok": True})
    monkeypatch.setitem(sys.modules, "compliance_agent.collectors.folha_estado", falso)
    import compliance_agent.collectors as pkg
    monkeypatch.setattr(pkg, "folha_estado", falso, raising=False)
    agora = [1000.0]
    monkeypatch.setattr(O.time, "monotonic", lambda: agora[0])
    O._inicio = 1000.0
    O._coletor_estado()
    agora[0] = 1000.0 + 700
    O._coletor_estado()
    agora[0] = 1000.0 + 1050
    r = O._coletor_estado()
    assert pedidos == [600, O._TETO_S - O._FOLGA_S - 700]
    assert r["ok"] is False and "sem tempo" in r["erro"]


def test_fonte_fica_anotada_mesmo_se_o_run_morre_na_seguinte(monkeypatch):
    """29/12/2026: a conferência era gravada só no fim; o teto do job matava o run e o pulso não via fonte nenhuma."""
    anotadas = []
    monkeypatch.setattr(O.folha_mes, "conferencia", lambda fonte, r: anotadas.append((fonte, r["no_ar"])))
    monkeypatch.setattr(O, "_no_ar", lambda url: url != "fora")

    def morre():
        raise KeyboardInterrupt
    monkeypatch.setattr(O, "_FONTES", [("DPRJ", "fora", None), ("MPRJ", "no-ar", morre)])
    with pytest.raises(KeyboardInterrupt):
        O.rodar()
    assert anotadas == [("dprj_transparencia", False)]
