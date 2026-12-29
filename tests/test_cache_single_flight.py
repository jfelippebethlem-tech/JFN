"""`_cache_calc`: com o cache frio, N visitas simultâneas fazem UM cálculo (24/09/2026: 25 threads refaziam
`fornecedor_dependente` ao mesmo tempo, carga 29 em 2 vCPU, painel sem responder por mais de 120 s)."""
import threading
import time

from rotas import investigacao as inv


def test_dez_visitas_simultaneas_calculam_uma_vez():
    chave = "teste:single-flight"
    inv._cache.pop(chave, None)
    chamadas = []

    def lento():
        chamadas.append(1)
        time.sleep(0.3)
        return {"ok": True}

    res = []
    ts = [threading.Thread(target=lambda: res.append(inv._cache_calc(chave, 60, lento))) for _ in range(10)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(chamadas) == 1
    assert res == [{"ok": True}] * 10


def test_chaves_diferentes_nao_se_esperam():
    for k in ("teste:a", "teste:b"):
        inv._cache.pop(k, None)
    assert inv._cache_calc("teste:a", 60, lambda: {"v": 1}) == {"v": 1}
    assert inv._cache_calc("teste:b", 60, lambda: {"v": 2}) == {"v": 2}


def test_resultado_vazio_nao_fica_preso_no_cache():
    """Mesma semântica de antes: resultado falso (dict vazio) conta como ausência e recalcula."""
    inv._cache.pop("teste:vazio", None)
    n = []
    inv._cache_calc("teste:vazio", 60, lambda: n.append(1) or {})
    inv._cache_calc("teste:vazio", 60, lambda: n.append(1) or {})
    assert len(n) == 2


def test_cache_vence_quando_o_codigo_que_o_calcula_muda(monkeypatch):
    """22/12/2026: conserto no ar e a tela seguiu 30 min com o número do código anterior."""
    from pathlib import Path

    from rotas import investigacao as inv
    for mods in inv._CACHE_CODIGO.values():
        for m in mods:
            assert (Path(inv.__file__).parents[1] / "compliance_agent" / f"{m}.py").exists(), m
    mudou = inv._codigo_mudou_em("comp:catalogo:todas")
    assert mudou > 0 and inv._codigo_mudou_em("pago:133100:2026:") == 0.0
    inv._cache["comp:prova"] = (mudou - 1, {"ok": True})
    try:
        assert inv._cache_get("comp:prova", 10**12) is None
        monkeypatch.setattr(inv, "_cache_put", lambda k, v: v)
        assert inv._cache_calc("comp:prova", 600, lambda: {"novo": True}) == {"novo": True}     # nem uma vez o velho
        inv._cache["comp:prova"] = (mudou + 1, {"ok": True})
        assert inv._cache_get("comp:prova", 10**12) == {"ok": True}
    finally:
        inv._cache.pop("comp:prova", None)


def test_calculo_pesado_roda_fora_do_processo_do_painel():
    """22/12/2026: `nomcand:v2` renovado numa thread deixava o painel inteiro até 60 s mudo."""
    import json
    import platform

    import pytest
    assert inv._noutro_processo(platform.node) == platform.node()
    assert inv._noutro_processo(json.loads, s='{"ação": [1]}') == {"ação": [1]}
    with pytest.raises(RuntimeError, match="JSONDecodeError"):       # o erro do filho chega a quem pediu
        inv._noutro_processo(json.loads, s="{")


def test_registro_de_acesso_nao_espera_o_disco(monkeypatch, tmp_path):
    """22/12/2026: o `open` do trace, no laço do servidor, parou o painel inteiro por 80 s com o disco ocupado."""
    from compliance_agent import obs_trace as OT
    solta = threading.Event()

    def disco_parado():
        solta.wait(5)
        return tmp_path / "t.jsonl"
    monkeypatch.setattr(OT, "_arquivo_do_dia", disco_parado)
    monkeypatch.setattr(OT, "_TRACE_DIR", tmp_path)
    t0 = time.monotonic()
    for i in range(50):
        OT._append({"correlation_id": "c1", "ts": f"{i:03d}"})
    assert time.monotonic() - t0 < 1
    solta.set()
    assert [r["ts"] for r in OT.etapas_de("c1")] == [f"{i:03d}" for i in range(50)]


def test_o_cache_descobre_sozinho_o_codigo_que_gerou_a_resposta(monkeypatch):
    """29/12/2026: só 3 famílias de rota estavam na lista; o quadro do SIAFE seguiu com o formato antigo depois da entrega."""
    from compliance_agent import cruzamentos_intel
    from compliance_agent.reporting import cobertura_siafe
    from rotas import investigacao as inv

    def nomes(f):
        return {a.name for a in inv._fontes_do_calculo(f)}
    empresa_fenix = cruzamentos_intel.empresa_fenix
    assert nomes(cobertura_siafe.medir) == {"cobertura_siafe.py"}                                   # a própria função
    assert "cruzamentos_intel.py" in nomes(lambda: inv._noutro_processo(empresa_fenix, limite=5))    # presa no lambda
    assert "cobertura_siafe.py" in nomes(lambda: cobertura_siafe.medir())                            # pelo módulo
    assert nomes(lambda: {"ok": True}) == set()
    arq = next(iter(inv._fontes_do_calculo(cobertura_siafe.medir)))
    mudou, chave = arq.stat().st_mtime, "siafe_truncamento:prova"
    monkeypatch.setattr(inv, "_cache_put", lambda k, v: v)
    monkeypatch.setitem(inv._CACHE_FONTES, chave, frozenset({arq}))
    monkeypatch.setitem(inv._cache, chave, (mudou - 1, {"velho": True}))
    assert inv._cache_calc(chave, 10**12, lambda: {"novo": True}) == {"novo": True}
    monkeypatch.setitem(inv._cache, chave, (mudou + 1, {"velho": True}))
    assert inv._cache_calc(chave, 10**12, lambda: {"novo": True}) == {"velho": True}
