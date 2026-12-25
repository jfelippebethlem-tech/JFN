# -*- coding: utf-8 -*-
"""Cliente HTTP dos agentes de conversa com ferramentas (`compliance_agent.agent` e `siafe_agent.agent`).

Eram duas cópias que divergiram: em 25/12/2026 a do SIAFE ainda pedia ao Groq um modelo que saiu do ar (404) e aceitava
modelo pago do OpenRouter vindo do `.env`. O que muda de um agente para o outro entra por parâmetro: `titulo` e `max_tokens`."""
from __future__ import annotations

import asyncio
import json
import os

import httpx
from rich.console import Console

console = Console()

# ── Configuração de provedores ─────────────────────────────────────────────────

_GROQ_BASE       = "https://api.groq.com/openai/v1"
_OPENROUTER_BASE = "https://openrouter.ai/api/v1"
_ANTHROPIC_BASE  = "https://api.anthropic.com"

_GROQ_MODEL      = os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")  # 09/11/2026: Llama saiu do Groq (404)
_ANTHROPIC_MODEL = "claude-opus-4-8"


def _openrouter_model() -> str:
    # GUARD anti-cobrança (regra do dono: SEMPRE `:free`). Qualquer modelo é forçado p/ `:free`.
    # 'openrouter/free' (roteador gratuito que escolhe um free c/ tool calling) e qualquer ':free' passam.
    m = os.environ.get("OPENROUTER_SMART_MODEL", "openrouter/free").strip()
    if m == "openrouter/free" or m.endswith(":free"):
        return m
    return m.split(":", 1)[0] + ":free"


def detect_provider(chave_paga: str = "") -> tuple[str, str, str]:
    """
    Detecta qual provedor usar com base nas chaves do .env.
    Retorna (provider_name, api_key, model).

    Ordem padrão: groq → openrouter → anthropic (paga: só com a `chave_paga` que o agente entregar).
    Para usar Hermes (OpenRouter) como principal, defina no .env:
        FREE_LLM_PREFER=openrouter
    """
    groq_key       = os.environ.get("GROQ_API_KEY", "").strip()
    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    prefer         = os.environ.get("FREE_LLM_PREFER", "groq").lower()

    # Monta lista de preferência respeitando FREE_LLM_PREFER
    free_options = [
        ("groq",       groq_key,       _GROQ_MODEL),
        ("openrouter", openrouter_key, _openrouter_model()),
    ]
    if prefer == "openrouter":
        free_options = list(reversed(free_options))

    for name, key, model in free_options:
        if key:
            return name, key, model

    if chave_paga:
        return "anthropic", chave_paga, _ANTHROPIC_MODEL

    raise RuntimeError(
        "\n\n❌  Nenhuma chave de LLM configurada!\n\n"
        "Abra o arquivo .env e preencha pelo menos uma das opções GRATUITAS:\n\n"
        "  GROQ_API_KEY=sua_chave_aqui      ← grátis em console.groq.com\n"
        "  OPENROUTER_API_KEY=sua_chave     ← grátis em openrouter.ai (Hermes-3)\n\n"
        "Dica: para usar o Hermes como principal, adicione também:\n"
        "  FREE_LLM_PREFER=openrouter\n"
    )


# ── Chamada HTTP ao LLM (formato OpenAI / Groq) ───────────────────────────────

def detect_fallback() -> tuple[str, str, str] | tuple[None, None, None]:
    """Retorna o segundo provedor disponível para usar quando o principal retornar 429."""
    groq_key       = os.environ.get("GROQ_API_KEY", "").strip()
    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    prefer         = os.environ.get("FREE_LLM_PREFER", "groq").lower()

    if prefer == "openrouter":
        # principal é openrouter → fallback é groq
        return ("groq", groq_key, _GROQ_MODEL) if groq_key else (None, None, None)
    else:
        # principal é groq → fallback é openrouter
        return ("openrouter", openrouter_key, _openrouter_model()) if openrouter_key else (None, None, None)


_MAX_TOOL_CONTENT = 3000  # chars — Groq rejeita tool results muito grandes


def _sanitize_messages(messages: list[dict]) -> list[dict]:
    """
    Limpa o histórico antes de enviar ao LLM:
    - Substitui content=None por "" (Groq/OpenRouter rejeita null)
    - Trunca tool results muito longos
    - Mantém apenas system + últimas 12 mensagens
    """
    out = []
    for m in messages:
        m = dict(m)
        if m.get("content") is None:
            m["content"] = ""
        if m.get("role") == "tool" and isinstance(m.get("content"), str):
            if len(m["content"]) > _MAX_TOOL_CONTENT:
                m["content"] = m["content"][:_MAX_TOOL_CONTENT] + "\n... [truncado]"
        out.append(m)
    system_msgs = [m for m in out if m.get("role") == "system"]
    other_msgs  = [m for m in out if m.get("role") != "system"]
    if len(other_msgs) > 12:
        other_msgs = other_msgs[-12:]
    return system_msgs + other_msgs


async def _call_one(
    provider: str, api_key: str, model: str,
    messages: list[dict], tools: list[dict], max_tokens: int, titulo: str,
) -> dict:
    """Faz uma única chamada HTTP ao LLM. Levanta httpx.HTTPStatusError em caso de erro."""
    if provider == "anthropic":
        return await _anthropic_request(api_key, model, messages, tools, max_tokens)

    base = _GROQ_BASE if provider == "groq" else _OPENROUTER_BASE
    url  = f"{base}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if provider == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/jfn/compliance-agent"
        headers["X-Title"] = titulo

    clean = _sanitize_messages(messages)
    payload: dict = {"model": model, "messages": clean, "max_tokens": max_tokens, "temperature": 0.1}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(url, json=payload, headers=headers)
        if not resp.is_success:
            try:
                err_body = resp.json()
                console.print(f"[red]Erro {resp.status_code} de {provider}: {err_body}[/red]")
            except ValueError:
                console.print(f"[red]Erro {resp.status_code} de {provider}: {resp.text[:300]}[/red]")
        resp.raise_for_status()
        return resp.json()


async def llm_request(
    provider: str,
    api_key: str,
    model: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int = 8192,
    fallback: tuple | None = None,
    titulo: str = "JFN Compliance Agent",
) -> dict:
    """
    Envia requisição com retry automático e fallback.
    Se receber 429 (rate limit), espera 3s e tenta de novo.
    Se ainda 429, usa o provedor fallback (ex: OpenRouter quando Groq está lotado).
    """
    # cooldown (reuso do free_llm): se o primário falhou há pouco e há fallback, vai direto pro fallback
    from compliance_agent.llm.free_llm import _em_cooldown, _marcar_cooldown, _limpar_cooldown
    if _em_cooldown(provider) and fallback and fallback[0]:
        fb_provider, fb_key, fb_model = fallback
        console.print(f"[yellow]↩ {provider} em cooldown — fallback direto: {fb_provider} ({fb_model})[/yellow]")
        return await _call_one(fb_provider, fb_key, fb_model, messages, tools, max_tokens, titulo)
    for attempt in range(2):
        try:
            r = await _call_one(provider, api_key, model, messages, tools, max_tokens, titulo)
            _limpar_cooldown(provider)
            return r
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                if attempt == 0:
                    console.print(f"[yellow]⏳ {provider} está no limite de taxa — aguardando 10s...[/yellow]")
                    await asyncio.sleep(10)
                    continue
                _marcar_cooldown(provider, e)   # 429 persistente → cooldown (não re-bater)
                # Depois de 2 tentativas, tenta fallback
                if fallback and fallback[0]:
                    fb_provider, fb_key, fb_model = fallback
                    console.print(f"[yellow]↩ Usando fallback: {fb_provider} ({fb_model})[/yellow]")
                    return await _call_one(fb_provider, fb_key, fb_model, messages, tools, max_tokens, titulo)
                raise RuntimeError(
                    f"❌ {provider} está com limite de taxa esgotado (429).\n"
                    "Aguarde 1 minuto e tente novamente, ou configure um segundo LLM gratuito:\n"
                    "  Se usa Groq → adicione OPENROUTER_API_KEY no .env\n"
                    "  Se usa OpenRouter → adicione GROQ_API_KEY no .env"
                ) from e
            _marcar_cooldown(provider, e)
            raise


async def _anthropic_request(
    api_key: str,
    model: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
) -> dict:
    """
    Chama a API Anthropic e converte a resposta para formato OpenAI
    para que o loop do agente seja idêntico.
    """
    # Converte tools de OpenAI → Anthropic
    anthropic_tools = [
        {
            "name": t["function"]["name"],
            "description": t["function"].get("description", ""),
            "input_schema": t["function"].get("parameters", {"type": "object", "properties": {}}),
        }
        for t in tools
    ]

    # Separa system do histórico (Anthropic quer system separado)
    system_msg = ""
    history = []
    for m in messages:
        if m["role"] == "system":
            system_msg = m["content"]
        else:
            history.append(m)

    payload: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_msg,
        "messages": history,
    }
    if anthropic_tools:
        payload["tools"] = anthropic_tools

    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{_ANTHROPIC_BASE}/v1/messages",
            json=payload,
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()

    # Converte resposta Anthropic → formato OpenAI
    content_blocks = data.get("content", [])
    text_parts = [b["text"] for b in content_blocks if b.get("type") == "text"]
    tool_calls_raw = [b for b in content_blocks if b.get("type") == "tool_use"]

    message: dict = {"role": "assistant", "content": " ".join(text_parts) or None}
    if tool_calls_raw:
        message["tool_calls"] = [
            {
                "id": b["id"],
                "type": "function",
                "function": {
                    "name": b["name"],
                    "arguments": json.dumps(b.get("input", {}), ensure_ascii=False),
                },
            }
            for b in tool_calls_raw
        ]

    finish_reason = "tool_calls" if tool_calls_raw else "stop"

    return {
        "choices": [{"message": message, "finish_reason": finish_reason}]
    }
