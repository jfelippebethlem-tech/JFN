# -*- coding: utf-8 -*-
"""Lista branca de grátis na porta comum (`free_llm._requisicao`, §4.1): Kilo só com `isFree` + preço 0 no catálogo
vivo (≤ 48 h; sem catálogo, falha fechada); Z.AI só `glm-4.x-flash` (o `glm-5.3-flash*` é pago)."""
import json
import time

import pytest

from compliance_agent.llm import free_llm as FL

MSG = [{"role": "user", "content": "oi"}]


@pytest.fixture
def catalogo(tmp_path, monkeypatch):
    arq = tmp_path / "kilo.json"
    monkeypatch.setattr(FL, "KILO_CATALOGO", arq)
    monkeypatch.delenv("KILO_API_KEY", raising=False)          # teste nunca vai à rede
    monkeypatch.setattr(FL, "_kilo_tentou_em", 0.0)
    return arq


def _grava(arq, ids, idade=0.0):
    arq.write_text(json.dumps({"em_epoch": time.time() - idade, "ids": ids}), encoding="utf-8")


def test_kilo_id_grati_vivo_passa(catalogo):
    _grava(catalogo, ["particle-ai/particle-1:free"])
    _, payload = FL._requisicao(FL.KILO_BASE, "k", "particle-ai/particle-1:free", MSG, 10, None)
    assert payload["model"] == "particle-ai/particle-1:free"


def test_kilo_modelo_pago_e_recusado(catalogo):
    _grava(catalogo, ["particle-ai/particle-1:free"])
    with pytest.raises(FL.ModeloNaoGratis):
        FL._requisicao(FL.KILO_BASE, "k", "anthropic/claude-opus-5.5", MSG, 10, None)


def test_kilo_sem_catalogo_ou_velho_falha_fechada(catalogo):
    with pytest.raises(FL.ModeloNaoGratis):
        FL._requisicao(FL.KILO_BASE, "k", "particle-ai/particle-1:free", MSG, 10, None)
    _grava(catalogo, ["particle-ai/particle-1:free"], idade=FL.KILO_VALIDADE_S + 60)
    with pytest.raises(FL.ModeloNaoGratis):
        FL._requisicao(FL.KILO_BASE, "k", "particle-ai/particle-1:free", MSG, 10, None)


def test_kilo_roteador_cego_fica_fora_mesmo_no_catalogo(catalogo):
    _grava(catalogo, ["kilo-auto/free", "stealth/glyph-cluster"])
    assert FL.kilo_ids_free() == frozenset()


def test_catalogo_exige_isfree_e_preco_zero():
    ms = [{"id": "a:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}},
          {"id": "b", "isFree": True, "pricing": {"prompt": "0.000001", "completion": "0"}},   # "free" com preço: fora
          {"id": "c", "isFree": False, "pricing": {"prompt": "0", "completion": "0"}},
          {"id": "kilo-auto/free", "isFree": True, "pricing": {"prompt": "0"}}]
    assert FL.kilo_free_do_catalogo(ms) == ["a:free"]


def test_catalogo_vivo_registra_o_que_sumiu(catalogo, monkeypatch):
    _grava(catalogo, ["velho:free", "a:free"])
    monkeypatch.setenv("KILO_API_KEY", "k")

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": "a:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}}]}

    class C:
        def get(self, url, headers):
            assert url.endswith("/models")
            return R()
    out = FL.atualizar_catalogo_kilo(C())
    assert out["ids"] == ["a:free"] and out["sumiram"] == ["velho:free"]
    assert FL.kilo_ids_free() == frozenset({"a:free"})


@pytest.mark.parametrize("m", ["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"])
def test_zai_gratis_passa(m):
    FL._requisicao("https://api.z.ai/api/paas/v4", "k", m, MSG, 10, None)


@pytest.mark.parametrize("m", ["glm-5.3-flash", "glm-5.3-flashx", "glm-4.7", "glm-5"])
def test_zai_pago_e_recusado(m):
    with pytest.raises(FL.ModeloNaoGratis):
        FL._requisicao("https://api.z.ai/api/paas/v4", "k", m, MSG, 10, None)


def test_kilo_fora_do_pool_geral():
    assert "kilo" not in FL._get_provider_order()


def test_catalogo_velho_e_renovado_no_uso(catalogo, monkeypatch):
    _grava(catalogo, ["velho:free"], idade=FL.KILO_RENOVAR_S + 60)
    chamadas = []

    def renova(cliente=None):
        chamadas.append(1)
        _grava(catalogo, ["particle-ai/particle-1:free"])
        return {"ok": True}
    monkeypatch.setattr(FL, "atualizar_catalogo_kilo", renova)
    FL._requisicao(FL.KILO_BASE, "k", "particle-ai/particle-1:free", MSG, 10, None)
    FL._requisicao(FL.KILO_BASE, "k", "particle-ai/particle-1:free", MSG, 10, None)
    assert chamadas == [1]                                   # 1 GET por dia, não por chamada


def test_runcrate_so_modelos_gratis_comprovados(monkeypatch):
    """29/11/2026: na Runcrate só os modelos que a doc OFICIAL mostra na cota grátis; o resto é recusado antes da rede."""
    import pytest
    from compliance_agent.llm import free_llm as F
    monkeypatch.setenv("RUNCRATE_API_KEY", "rc_live_teste")
    monkeypatch.setenv("RUNCRATE_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash")
    assert F._extra_cfg("runcrate")[2] == "deepseek-ai/DeepSeek-V4.1-Flash"
    monkeypatch.setenv("RUNCRATE_MODEL", "Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo")    # pago no catálogo
    with pytest.raises(F.ModeloNaoGratis):
        F._extra_cfg("runcrate")


def test_novos_gratis_tem_cap_e_ficam_fora_da_ordem_automatica():
    """AxForge tem cartão cadastrado: cap abaixo da cota grátis; Gonka são 100 mil tokens uma vez. Nenhum dos três entra
    na cascata automática antes da bancada de coleta (regra do dono: ≥ Sonnet e zero erro)."""
    from compliance_agent.llm import free_llm as F
    assert F._MONTH_CAP["axforge"] <= 300 and F._MONTH_CAP["gonka"] <= 20 and "runcrate" in F._MONTH_CAP
    assert not {"runcrate", "axforge", "gonka", "aion", "scaleway"} & set(F._get_provider_order())
    assert F._MONTH_CAP["scaleway"] <= 150
    assert F._MONTH_CAP["aion"] <= 400


def test_credito_novo_fora_da_reserva_da_cascata(monkeypatch):
    """29/11/2026: os provedores de crédito novo só rodam pela bancada — nem na ordem do pool nem na reserva final
    do direcionamento_cerebro (que percorria TODO o _EXTRA)."""
    import inspect

    from compliance_agent import direcionamento_cerebro as D
    assert FL.SO_BANCADA <= set(FL._EXTRA)
    assert not {"runcrate", "axforge", "aion", "gonka", "scaleway"} & FL.SO_BANCADA   # dono 29/11: produção + Opus confere
    assert FL._MONTH_CAP["axforge"] <= 250                    # cartão no arquivo: o cap é a trava
    assert "SO_BANCADA" in inspect.getsource(D._gerar_default)
