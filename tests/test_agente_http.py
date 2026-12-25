# -*- coding: utf-8 -*-
"""Cliente LLM único dos dois agentes de conversa (25/12/2026): eram duas cópias e a do SIAFE tinha ficado para trás."""
import asyncio
import json

import httpx
import pytest

import compliance_agent.llm.agente_http as H
import compliance_agent.llm.free_llm as F

FERRAMENTA = [{"type": "function", "function": {"name": "x", "description": "d", "parameters": {"type": "object"}}}]


@pytest.fixture
def rede(monkeypatch):
    """Rede falsa: `respostas` são consumidas em ordem; `pedidos` guarda o que saiu. Nada toca disco nem internet."""
    pedidos, respostas, frio = [], [], set()

    def responder(req):
        pedidos.append(req)
        cod, corpo = respostas.pop(0)
        return httpx.Response(cod, json=corpo)
    real = httpx.AsyncClient
    monkeypatch.setattr(H.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(responder), **k))

    async def _ja(_s):
        return None
    monkeypatch.setattr(H.asyncio, "sleep", _ja)
    monkeypatch.setattr(F, "_em_cooldown", lambda p: p in frio)
    monkeypatch.setattr(F, "_marcar_cooldown", lambda p, e: frio.add(p))
    monkeypatch.setattr(F, "_limpar_cooldown", lambda p: frio.discard(p))
    for k in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "FREE_LLM_PREFER", "OPENROUTER_SMART_MODEL"):
        monkeypatch.delenv(k, raising=False)
    return pedidos, respostas, frio


OK = {"choices": [{"message": {"role": "assistant", "content": "oi"}, "finish_reason": "stop"}]}


def test_os_dois_agentes_usam_o_mesmo_cliente():
    import compliance_agent.agent as A
    import siafe_agent.agent as S
    for nome in ("llm_request", "detect_provider", "detect_fallback"):
        assert getattr(A, nome) is getattr(S, nome) is getattr(H, nome)


def test_modelo_pago_do_openrouter_vira_gratis(rede, monkeypatch):
    """CONTROLE POSITIVO do dinheiro: a cópia do SIAFE devolvia o modelo do `.env` como estava."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_SMART_MODEL", "anthropic/claude-opus")
    assert H.detect_provider() == ("openrouter", "k", "anthropic/claude-opus:free")
    monkeypatch.setenv("OPENROUTER_SMART_MODEL", "openrouter/free")
    assert H.detect_provider()[2] == "openrouter/free"
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(RuntimeError):
        H.detect_provider()                                  # a chave paga nunca é lida do ambiente aqui
    assert H.detect_provider("paga")[0] == "anthropic"


def test_429_repetido_vai_ao_reserva_e_deixa_o_principal_esfriar(rede):
    pedidos, respostas, frio = rede
    respostas += [(429, {}), (429, {}), (200, OK), (200, OK)]
    reserva = ("openrouter", "k2", "m2:free")
    pedir = lambda: asyncio.run(H.llm_request("groq", "k1", "m1", [{"role": "user", "content": None}], FERRAMENTA,  # noqa: E731
                                              max_tokens=4096, fallback=reserva, titulo="JFN SIAFE Agent"))
    assert pedir() == OK and frio == {"groq"}
    assert [r.url.host for r in pedidos] == ["api.groq.com", "api.groq.com", "openrouter.ai"]
    corpo = json.loads(pedidos[-1].content)
    assert pedidos[-1].headers["x-title"] == "JFN SIAFE Agent" and corpo["max_tokens"] == 4096
    assert corpo["messages"] == [{"role": "user", "content": ""}] and corpo["tools"] == FERRAMENTA
    assert pedir() == OK and pedidos[-1].url.host == "openrouter.ai" and len(pedidos) == 4   # frio: nem tenta o principal


def test_erro_que_nao_e_429_sobe(rede):
    _, respostas, _ = rede
    respostas.append((404, {"error": {"message": "model gone"}}))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(H.llm_request("groq", "k", "m", [{"role": "user", "content": "a"}], []))


def test_agente_do_siafe_diz_a_causa_do_erro_com_http_200(rede):
    """Antes: KeyError 'choices'."""
    import siafe_agent.agent as S
    _, respostas, _ = rede
    respostas.append((200, {"error": {"message": "limite do provedor", "code": 500}}))
    ag = object.__new__(S.SIAFEAgent)
    ag._provider, ag._api_key, ag._model, ag._fallback = "groq", "k", "m", (None, None, None)
    ag._conversation, ag._siafe_username, ag._siafe_exercicio = [], "u", None
    with pytest.raises(F.RespostaProvedorErro, match="limite do provedor"):
        asyncio.run(ag.chat("oi"))


def test_historico_curto_e_resultado_de_ferramenta_cortado():
    msgs = [{"role": "system", "content": "s"}] + [{"role": "tool", "content": "x" * 5000} for _ in range(20)]
    out = H._sanitize_messages(msgs)
    assert len(out) == 13 and out[0]["role"] == "system" and out[1]["content"].endswith("[truncado]") and len(out[1]["content"]) < 3100
