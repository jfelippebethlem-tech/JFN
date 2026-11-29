"""
Clientes para LLMs gratuitos compatíveis com a API OpenAI.

Provedores suportados:
  - Groq          : llama-3.1-8b-instant, llama-3.3-70b-versatile, mixtral-8x7b
                    Grátis com limite de taxa. Chave em: https://console.groq.com
  - OpenRouter    : acesso gratuito a Hermes-3, Gemma-2, Mistral e outros modelos
                    Grátis (modelos ":free"). Chave em: https://openrouter.ai

LLM LOCAL (Ollama/llama.cpp) REMOVIDO em 15/11/2026 por decisão do dono — autohospedar é
impraticável e os modelos locais eram ruins. A cascata é só de provedores remotos
(ordem real em `_get_provider_order`).

Configure as chaves no .env:
  GROQ_API_KEY=gsk_...
  OPENROUTER_API_KEY=sk-or-...
  FREE_LLM_PREFER=groq          # nome de um provedor de _get_provider_order (qual usar primeiro)
"""

import asyncio
import json
import os
import pathlib
import random
import re
import time

import httpx
import logging

logger = logging.getLogger(__name__)

# ── Configuração ──────────────────────────────────────────────────────────────

GROQ_API_KEY        = os.environ.get("GROQ_API_KEY", "")
OPENROUTER_API_KEY  = os.environ.get("OPENROUTER_API_KEY", "")
# Preferência explícita de provedor 1º da cascata (nome de _get_provider_order). O default
# antigo "qwen" não existia na lista → era config morta; vazio = ordem padrão (cerebras 1º).
FREE_LLM_PREFER = os.environ.get("FREE_LLM_PREFER", "").lower()

# Qwen via OpenRouter (fallbacks possíveis)
# Sem literal de modelo: o OpenRouter aposenta os `:free` o tempo todo e um id fixo apodrece
# calado (medido em 2026-07-28: 5 dos 6 ids do código estavam mortos). `modelo_or()` resolve
# pelo catálogo vivo, por perfil de capacidade. O env continua podendo fixar, para depuração.
def modelo_or(perfil: str) -> str:
    """Id `:free` vivo para o perfil, ou "" quando o catálogo não está disponível.

    O override por env é HONRADO MAS VERIFICADO. O `.env` desta VM apontava para
    `meta-llama/llama-3.3-70b-instruct:free`, aposentado pelo OpenRouter — um override que
    fixa modelo morto é pior que nenhum override, porque desliga justamente o mecanismo que
    existe para sobreviver à aposentadoria. Fora do catálogo, o env é ignorado com aviso.
    """
    try:
        from compliance_agent.llm.openrouter_catalogo import catalogo, escolher
    except Exception as e:  # noqa: BLE001 — catálogo é melhoria, não dependência dura
        logger.warning("catálogo OpenRouter indisponível (%s)", str(e)[:80])
        return os.environ.get(f"OPENROUTER_{perfil.upper()}_MODEL", "")

    fixo = os.environ.get(f"OPENROUTER_{perfil.upper()}_MODEL", "")
    if fixo:
        vivos = {m["id"] for m in catalogo()}
        if not vivos or fixo in vivos:
            return fixo          # catálogo vazio = não sei; respeito o que o operador fixou
        logger.warning("OPENROUTER_%s_MODEL=%s não está no catálogo :free — ignorando o "
                       "override e escolhendo pelo catálogo vivo", perfil.upper(), fixo)
    return escolher(perfil) or ""

def _forcar_free(model: str) -> str:
    """GUARD anti-cobrança (regra do dono: SEMPRE `:free`). Qualquer modelo OpenRouter é forçado p/ a
    variante `:free` — assim nunca chama a versão paga. Se a `:free` não existir, o OpenRouter dá 404
    (NÃO cobra); se existir, é grátis. O router 'openrouter/free' (já grátis) passa direto."""
    m = (model or "").strip()
    if m == "openrouter/free" or m.endswith(":free"):
        return m
    return m.split(":", 1)[0] + ":free"

# PROVEDORES DESLIGADOS (auditoria de 09/11/2026, medida): ficam FORA de toda cascata, com a chave
# preservada no .env (reversível: FREE_LLM_DESLIGADOS="" religa todos).
#   cerebras ....... 402 — era crédito único de US$5/30 dias, não free recorrente
#   github_models .. serviço encerrado em 30/07/2026
#   sambanova ...... 401 (chave inválida) · siliconflow: só crédito único de US$1
#   wisdomgate ..... domínio morto · mistral: 429 em tudo (a API exige billing)
_DESLIGADOS = {x.strip().lower() for x in os.environ.get(
    "FREE_LLM_DESLIGADOS", "cerebras,github_models,sambanova,siliconflow,wisdomgate,mistral").split(",") if x.strip()}


def desligado(provider: str) -> bool:
    return provider.lower() in _DESLIGADOS


# Modelos Groq (free tier) — usados em groq_chat_async e status_provedores.
# 09/11/2026: os Llama sumiram do Groq (404). qwen3.8-27b: 0,5 s, JSON e jurídico certos, tool-calling ok —
# MAS o free do Groq recusa pedido acima de ~8k tokens (413): serve para tarefa CURTA, nunca documento.
# Antes eram referenciados sem definição global (NameError). Configuráveis por env.
GROQ_MODEL_FAST  = os.environ.get("GROQ_MODEL_FAST",  "qwen/qwen3.8-27b")
GROQ_MODEL_SMART = os.environ.get("GROQ_MODEL_SMART", "qwen/qwen3.8-27b")


# ── Cliente genérico OpenAI-compatible ────────────────────────────────────────

def _sem_raciocinio(base_url: str, payload: dict) -> None:
    """Nemotron 3.x (OpenRouter e NVIDIA) é modelo de RACIOCÍNIO: com teto de 300–2000 tokens ele gasta tudo
    pensando e devolve `content` VAZIO com finish_reason 'length' (medido 09/11/2026 em foto do acervo).
    Desligado o raciocínio, responde em ~3 s. Os dois provedores usam chaves DIFERENTES para isso."""
    if "nemotron" not in str(payload.get("model", "")).lower():
        return
    if "openrouter.ai" in (base_url or ""):
        payload["reasoning"] = {"enabled": False}
    elif "nvidia.com" in (base_url or ""):
        payload["chat_template_kwargs"] = {"enable_thinking": False}


# ── LISTA BRANCA DE GRÁTIS NA PORTA COMUM (§4.1, dono 29/11/2026) ─────────────────────────────────────────────
# "Comentário 'free' não é prova": a prova é o catálogo do provedor (Kilo: `isFree: true` e preço 0 em
# GET {KILO_BASE}/models, lido com a nossa chave) ou a página oficial de preços (Z.AI: "GLM-4.7-Flash | Free" em
# https://docs.z.ai/guides/overview/pricing, 28/11/2026; `glm-5.3-flash`/`-flashx` são PAGOS). Falha FECHADA: sem
# catálogo vivo (≤ 48 h) a Kilo não é chamada.
KILO_BASE = os.environ.get("KILO_BASE_URL", "https://api.kilo.ai/api/gateway")
# fora mesmo grátis: o auto e o openrouter/free roteiam às cegas; o glyph "retains prompts" (levantamento 28/11)
KILO_FORA = frozenset({"kilo-auto/free", "openrouter/free", "stealth/glyph-cluster"})
KILO_CATALOGO = pathlib.Path(os.environ.get("JFN_KILO_CATALOGO") or
                             pathlib.Path(__file__).resolve().parents[2] / "data" / "kilo_catalogo_free.json")
KILO_VALIDADE_S = 48 * 3600
_ZAI_GRATIS = re.compile(r"^glm-4(\.\d+)?v?-flash$")      # glm-4.7-flash, glm-4.5-flash, glm-4.6v-flash
_ZAI_HOSTS = ("api.z.ai", "bigmodel.cn")


class ModeloNaoGratis(RuntimeError):
    """O modelo pedido não está na lista branca de grátis do provedor: a chamada NÃO sai (nunca cobra)."""


def kilo_ids_free(agora: float | None = None) -> frozenset:
    """Ids grátis vivos da Kilo (catálogo diário). Catálogo ausente/velho ⇒ vazio (falha fechada)."""
    try:
        d = json.loads(KILO_CATALOGO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    if (agora or time.time()) - float(d.get("em_epoch") or 0) > KILO_VALIDADE_S:
        return frozenset()
    return frozenset(x for x in d.get("ids") or [] if x not in KILO_FORA)


def kilo_free_do_catalogo(modelos: list[dict]) -> list[str]:
    """Do /models da Kilo: só `isFree: true` COM todos os preços zerados (as duas provas juntas)."""
    out = []
    for m in modelos or []:
        pr = m.get("pricing") or {}
        try:
            zerado = bool(pr) and all(float(v or 0) == 0.0 for v in pr.values())
        except (TypeError, ValueError):
            zerado = False
        if m.get("isFree") is True and zerado and m.get("id") and m["id"] not in KILO_FORA:
            out.append(m["id"])
    return sorted(out)


def atualizar_catalogo_kilo(cliente=None) -> dict:
    """Catálogo VIVO: regrava os ids grátis a partir do /models (o que sumiu sai — `qwen4-max:free` e
    `longcat-2.5:free` sumiram sem aviso em 28/11). Rodar 1×/dia: `python -m compliance_agent.llm.free_llm kilo`."""
    k = os.environ.get("KILO_API_KEY", "")
    if not k:
        return {"ok": False, "motivo": "KILO_API_KEY ausente"}
    cli = cliente or httpx.Client(timeout=30)
    r = cli.get(f"{KILO_BASE}/models", headers={"Authorization": f"Bearer {k}"})
    r.raise_for_status()
    corpo = r.json()
    ids = kilo_free_do_catalogo(corpo.get("data", corpo) if isinstance(corpo, dict) else corpo)
    antes = set()
    try:
        antes = set(json.loads(KILO_CATALOGO.read_text(encoding="utf-8")).get("ids") or [])
    except (OSError, ValueError):
        pass
    d = {"em_epoch": time.time(), "em": time.strftime("%Y-%m-%dT%H:%M:%S"), "ids": ids,
         "sumiram": sorted(antes - set(ids)), "fonte": f"{KILO_BASE}/models (isFree e preço 0)"}
    KILO_CATALOGO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, **d}


KILO_RENOVAR_S = 24 * 3600
_kilo_tentou_em = 0.0


def _kilo_renovar_se_velho() -> None:
    """Catálogo diário SEM cron: o 1º uso depois de 24 h renova (1 GET /models, grátis), no máximo 1×/h por processo.
    Falhou a renovação: vale o catálogo até 48 h; depois, falha fechada."""
    global _kilo_tentou_em
    try:
        idade = time.time() - float(json.loads(KILO_CATALOGO.read_text(encoding="utf-8")).get("em_epoch") or 0)
    except (OSError, ValueError):
        idade = float("inf")
    if idade < KILO_RENOVAR_S or time.time() - _kilo_tentou_em < 3600:
        return
    _kilo_tentou_em = time.time()
    try:
        atualizar_catalogo_kilo()
    except (httpx.HTTPError, OSError, ValueError) as e:
        logger.warning("kilo: catálogo não renovado (%s) — vale o anterior até 48 h", type(e).__name__)


def guarda_gratis(base_url: str, model: str) -> None:
    """Porta comum: recusa (ModeloNaoGratis) o que não está provado grátis na Kilo e na Z.AI."""
    b = base_url or ""
    if "kilo.ai" in b:
        _kilo_renovar_se_velho()
    if "kilo.ai" in b and model not in kilo_ids_free():
        raise ModeloNaoGratis(f"kilo: {model!r} fora da lista branca grátis viva ({KILO_CATALOGO.name})")
    if any(h in b for h in _ZAI_HOSTS) and not _ZAI_GRATIS.match(str(model or "")):
        raise ModeloNaoGratis(f"z.ai: só glm-4.x-flash é grátis (doc oficial); {model!r} recusado")


def _requisicao(base_url: str, api_key: str, model: str, messages: list[dict], max_tokens: int,
                extra_headers: dict | None) -> tuple[dict, dict]:
    """(cabeçalhos, payload) de toda chamada OpenAI-compatível — a ÚNICA porta, com e sem retry."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)

    # GUARD ESTRUTURAL: no OpenRouter, SEMPRE `:free` — regra absoluta do dono. O guard ficava só nos
    # wrappers (openrouter_chat etc.), e quem chamasse esta função direto passava por fora:
    # `verificacao_endereco` mandava a visão para `google/gemini-2.5-flash-lite` (PAGO — não tem variante
    # `:free`) em toda análise de fachada. Aqui não há como contornar. Não vale para os demais provedores:
    # `:free` é sufixo do OpenRouter.
    if OPENROUTER_BASE in (base_url or ""):
        model = _forcar_free(model)
    guarda_gratis(base_url, model)

    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.1,
    }
    _sem_raciocinio(base_url, payload)
    return headers, payload


def _openai_compat_chat_sync(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    max_tokens: int = 1024,
    extra_headers: dict | None = None,
) -> str:
    headers, payload = _requisicao(base_url, api_key, model, messages, max_tokens, extra_headers)

    with httpx.Client(timeout=30) as client:
        resp = client.post(
            f"{base_url}/chat/completions",
            json=payload,
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        return conteudo_da_resposta(data)


# ── Retry helpers para OpenRouter (trata 429 e erros transitórios) ───────────

class RespostaProvedorErro(RuntimeError):
    """Provedor devolveu HTTP 200 com corpo de ERRO em vez de resposta.

    Medido em 2026-07-28: o OpenRouter responde 200 com
    `{"error": {"message": "Upstream error from Nvidia: ResourceExhausted...", "code": 502}}`
    quando o provedor de trás falha. Como o status é 200, `raise_for_status()` passa e o
    `data["choices"]` estourava `KeyError` — que NÃO é HTTPError nem RuntimeError e por isso
    escapava do laço de retry sem uma única retentativa, derrubando o degrau inteiro em
    cooldown por causa de um soluço de capacidade que se resolveria repetindo.

    Herda de RuntimeError de propósito: é o que os laços de retry já capturam.
    """

    # Erro embutido que NÃO melhora esperando — o MESMO conjunto do status HTTP (_PERMANENTE_STATUS).
    _PERMANENTES = frozenset({400, 401, 402, 403, 404})

    def __init__(self, mensagem: str, codigo: int | None = None):
        super().__init__(mensagem)
        self.codigo = codigo
        self.retentavel = codigo not in self._PERMANENTES


def garantir_sem_erro(data) -> None:
    """Levanta se o corpo carrega erro embutido. Para quem precisa do dict inteiro.

    `conteudo_da_resposta` devolve só o texto; quem usa `finish_reason`, `tool_calls` ou
    `reasoning_content` precisa do dict — mas precisa igualmente da guarda, senão repete o
    defeito de tratar corpo de erro como resposta.
    """
    if not isinstance(data, dict):
        raise RespostaProvedorErro(f"corpo inesperado do provedor: {type(data).__name__}")
    erro = data.get("error")
    if erro:
        if isinstance(erro, dict):
            raise RespostaProvedorErro(str(erro.get("message") or erro),
                                       _codigo_int(erro.get("code")))
        raise RespostaProvedorErro(str(erro))
    if not data.get("choices"):
        raise RespostaProvedorErro("resposta sem 'choices' e sem 'error'")


# Duas grafias medidas em 2026-07-28, no MESMO agregador e endpoints diferentes:
#   "...maximum context length is 1000000 tokens. However, your messages resulted in 1040739..."
#   "...maximum context length is 256000 tokens. However, you requested about 260344 tokens..."
# Reconhecer só a primeira fazia o lote ser descartado em vez de subdividido.
_RE_ESTOURO = re.compile(
    r"maximum context length is\s*(\d+)\s*tokens"
    r".{0,120}?(?:resulted in|requested(?:\s+about)?)\s*(\d+)\s*tokens",
    re.IGNORECASE | re.DOTALL)


def estouro_de_contexto(mensagem) -> tuple[int, int] | None:
    """`(limite, usado)` quando o erro é de janela de contexto; `None` caso contrário.

    POR QUE ISTO EXISTE. Estimar tokens a partir de caracteres não funciona: medido em
    2026-07-28, um processo de faturas de energia tinha razão de **1,50 char/token** onde a
    constante do projeto assumia 3,5 — subestimativa de 2,3×, e o lote estourava a janela de
    1.000.000. Amostrando 36 processos, a razão varia de 2,4 a 3,8; não há constante que sirva
    para todo tipo de documento.

    Mas o provedor informa a contagem VERDADEIRA na mensagem de erro. Ler esse número é melhor
    que qualquer heurística, porque vem do tokenizador que de fato será usado.
    """
    if not mensagem:
        return None
    m = _RE_ESTOURO.search(str(mensagem))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def conteudo_da_resposta(data) -> str:
    """Texto da resposta OpenAI-compatible, ou exceção CLASSIFICÁVEL.

    Ponto único de leitura: o mesmo parse cru estava repetido em sete lugares do projeto, e
    todos compartilhavam o mesmo defeito.
    """
    if not isinstance(data, dict):
        raise RespostaProvedorErro(f"corpo inesperado do provedor: {type(data).__name__}")
    garantir_sem_erro(data)
    escolhas = data["choices"]
    try:
        # `content: null` acontece; virar a string "None" contaminaria o entregável.
        return (escolhas[0].get("message", {}).get("content") or "")
    except (AttributeError, IndexError, TypeError) as e:
        raise RespostaProvedorErro(f"'choices' em formato inesperado: {e}") from e


def _codigo_int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# 4xx que NÃO melhoram com espera: modelo aposentado (404), payload ruim (400), chave inválida
# ou sem permissão (401/403), pagamento exigido (402 — o cerebras de 09/11/2026). Retentar isso é só
# queimar relógio — ver _erro_permanente. Um conjunto só para o status HTTP e para o erro embutido em 200.
_PERMANENTE_STATUS = RespostaProvedorErro._PERMANENTES


def _erro_permanente(exc: Exception) -> bool:
    """Erro que não adianta retentar. 404 de modelo morto marca o id no catálogo."""
    if isinstance(exc, RespostaProvedorErro):
        return not exc.retentavel
    resp = getattr(exc, "response", None)
    codigo = getattr(resp, "status_code", None)
    if codigo not in _PERMANENTE_STATUS:
        return False
    if codigo == 404:
        try:
            corpo = getattr(resp, "request", None)
            modelo = ""
            if corpo is not None and getattr(corpo, "content", None):
                import json as _json
                modelo = (_json.loads(corpo.content) or {}).get("model", "")
            if modelo and "openrouter" in str(getattr(corpo, "url", "")):
                from compliance_agent.llm.openrouter_catalogo import marcar_morto
                marcar_morto(modelo, motivo="404 no uso real")
        except Exception:  # noqa: BLE001 — anotar o óbito nunca pode derrubar a chamada
            logger.debug("não consegui registrar o modelo morto")
    return True


def _espera_backoff(attempt: int, base: float = 2.0, cap: float = 120.0) -> float:
    return min(cap, base * (2 ** attempt)) + random.uniform(0, 1)


def _sleep_backoff(attempt: int, base: float = 2.0, cap: float = 120.0) -> None:
    time.sleep(_espera_backoff(attempt, base, cap))


def _trocar_chave_or(base_url: str, headers: dict, resp) -> bool:
    """429 de cota DIÁRIA no OpenRouter: marca a chave e põe a próxima viva nos cabeçalhos. True = repetir já."""
    if base_url != OPENROUTER_BASE or resp.status_code != 429:
        return False
    atual = headers.get("Authorization", "").split()[-1]
    if not notar_openrouter(atual, 429, resp.text):
        return False
    prox = _openrouter_key()
    if not prox or prox == atual:
        return False
    headers["Authorization"] = f"Bearer {prox}"
    return True


def _openai_compat_chat_sync_retry(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    max_tokens: int = 1024,
    extra_headers: dict | None = None,
    max_retries: int = 4,
) -> str:
    headers, payload = _requisicao(base_url, api_key, model, messages, max_tokens, extra_headers)

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            with httpx.Client(timeout=60) as client:
                resp = client.post(
                    f"{base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                if _trocar_chave_or(base_url, headers, resp):
                    continue                     # chave estourou a cota DIÁRIA: a próxima do pool, sem esperar
                if resp.status_code in _RETRYABLE_STATUS:
                    last_exc = RuntimeError(
                        f"Retryable status {resp.status_code} from {base_url}"
                    )
                    _sleep_backoff(attempt)
                    continue
                resp.raise_for_status()
                data = resp.json()
                return conteudo_da_resposta(data)
        except (httpx.HTTPError, RuntimeError) as e:
            last_exc = e
            if _erro_permanente(e):
                # 404/400/401/403 não melhoram esperando. Medido em 2026-07-28: o modelo
                # `:free` fixado no código havia sido aposentado, e cada chamada gastava
                # 33 s em backoff para reencontrar o mesmo 404. Falha rápido e sobe — a
                # cadeia tem outros degraus e o cooldown por provedor cuida do resto.
                raise
            if attempt < max_retries:
                _sleep_backoff(attempt)
            else:
                raise last_exc
    raise last_exc  # type: ignore[misc]


async def _openai_compat_chat_retry(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    max_tokens: int = 1024,
    extra_headers: dict | None = None,
    max_retries: int = 4,
) -> str:
    headers, payload = _requisicao(base_url, api_key, model, messages, max_tokens, extra_headers)

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                if _trocar_chave_or(base_url, headers, resp):
                    continue                     # chave estourou a cota DIÁRIA: a próxima do pool, sem esperar
                if resp.status_code in _RETRYABLE_STATUS:
                    last_exc = RuntimeError(
                        f"Retryable status {resp.status_code} from {base_url}"
                    )
                    await asyncio.sleep(_espera_backoff(attempt))
                    continue
                resp.raise_for_status()
                data = resp.json()
                return conteudo_da_resposta(data)
        except (httpx.HTTPError, RuntimeError) as e:
            last_exc = e
            if _erro_permanente(e):
                raise            # 404/400/401/403 não melhoram esperando — ver _erro_permanente
            if attempt < max_retries:
                await asyncio.sleep(_espera_backoff(attempt))
            else:
                raise last_exc
    raise last_exc  # type: ignore[misc]


# ── Groq ──────────────────────────────────────────────────────────────────────

GROQ_BASE = "https://api.groq.com/openai/v1"


def _groq_key() -> str:
    # Resolve em tempo de execução: cobre .env carregado após o import deste módulo.
    return os.environ.get("GROQ_API_KEY", GROQ_API_KEY)


def groq_available() -> bool:
    return bool(_groq_key())


def groq_chat(prompt: str, system: str = "", smart: bool = False,
              max_tokens: int = 1024) -> str:
    """Envia prompt para Groq (síncrono). Usa llama-3.1-8b por padrão. Com retry."""
    key = _groq_key()
    if not key:
        raise RuntimeError("GROQ_API_KEY não configurada. Obtenha gratuitamente em console.groq.com")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    model = GROQ_MODEL_SMART if smart else GROQ_MODEL_FAST
    # Groq no plano gratuito retorna 429 com frequência — retry/backoff é essencial.
    return _openai_compat_chat_sync_retry(GROQ_BASE, key, model, messages,
                                          max_tokens=max_tokens)


async def groq_chat_async(prompt: str, system: str = "", smart: bool = False,
                          max_tokens: int = 1024) -> str:
    key = _groq_key()
    if not key:
        raise RuntimeError("GROQ_API_KEY não configurada.")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    model = GROQ_MODEL_SMART if smart else GROQ_MODEL_FAST
    return await _openai_compat_chat_retry(GROQ_BASE, key, model, messages,
                                           max_tokens=max_tokens)


# ── OpenRouter (Hermes e outros modelos gratuitos) ────────────────────────────

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://github.com/jfn/compliance-agent",
    "X-Title": "JFN Compliance Agent",
}


# RODÍZIO DE CHAVES (dono 22/11/2026: "em cada e-mail do OpenRouter uma chave diferente, cada um uma cota separada
# gratuita"). Pool = OPENROUTER_API_KEY, OPENROUTER_API_KEY_RESERVA, OPENROUTER_API_KEY_<n> (nessa ordem, sem
# repetir). A chave que estoura o limite DIÁRIO dos `:free` (429 "free-models-per-day") sai até a virada UTC e a
# próxima assume; 429 passageiro (fila do provedor) não esgota ninguém. O estado guarda só o sha1[:8] da chave.
# A chave PAGA (OPENROUTER_PAGO_API_KEY) NUNCA entra aqui — este pool é só do caminho `:free`.
_OR_ESGOTADAS = pathlib.Path(os.environ.get("JFN_DATA_DIR") or pathlib.Path(__file__).resolve().parents[2] / "data") \
    / "openrouter_chaves_esgotadas.json"
_OR_DIARIO = re.compile(r"per-day|daily limit|free-models-per-day", re.I)


def _dia_utc() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _h_chave(k: str) -> str:
    import hashlib
    return hashlib.sha1(k.encode()).hexdigest()[:8]


def _openrouter_chaves() -> list[str]:
    nomes = ["OPENROUTER_API_KEY", "OPENROUTER_API_KEY_RESERVA"] + sorted(
        (n for n in os.environ if re.fullmatch(r"OPENROUTER_API_KEY_\d+", n)), key=lambda n: int(n.rsplit("_", 1)[1]))
    out: list[str] = []
    for n in nomes:
        v = (os.environ.get(n) or (OPENROUTER_API_KEY if n == "OPENROUTER_API_KEY" else "")).strip()
        if v and v not in out:
            out.append(v)
    return out


def _or_esgotadas() -> dict:
    try:
        d = json.loads(_OR_ESGOTADAS.read_text())
    except (OSError, ValueError):
        return {}
    hoje = _dia_utc()
    return {h: dia for h, dia in d.items() if dia == hoje}


def notar_openrouter(chave: str, status: int, corpo: str) -> bool:
    """Anota a resposta do OpenRouter; True = a chave estourou o limite diário e saiu do rodízio até a virada UTC."""
    if status != 429 or not _OR_DIARIO.search(corpo or ""):
        return False
    d = _or_esgotadas()
    d[_h_chave(chave)] = _dia_utc()
    try:
        _OR_ESGOTADAS.parent.mkdir(parents=True, exist_ok=True)
        _OR_ESGOTADAS.write_text(json.dumps(d))
    except OSError:
        logger.debug("não consegui gravar a chave esgotada do OpenRouter")
    return True


def _openrouter_key() -> str:
    """A 1ª chave do pool que não estourou o limite diário hoje (todas esgotadas → a 1ª; o 429 segue honesto)."""
    ks = _openrouter_chaves()
    if not ks:
        return ""
    esg = _or_esgotadas()
    return next((k for k in ks if _h_chave(k) not in esg), ks[0])


def openrouter_available() -> bool:
    return bool(_openrouter_key())


def openrouter_chat(prompt: str, system: str = "", smart: bool = False,
                    max_tokens: int = 1024) -> str:
    """
    Envia prompt para OpenRouter usando modelos gratuitos.
    smart=True usa Hermes-3 405B; False usa Gemma-2 9B.
    """
    key = _openrouter_key()
    if not key:
        raise RuntimeError(
            "OPENROUTER_API_KEY não configurada. "
            "Obtenha gratuitamente em openrouter.ai"
        )
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    model = _forcar_free(modelo_or("smart" if smart else "fast"))
    return _openai_compat_chat_sync_retry(
        OPENROUTER_BASE,
        key,
        model,
        messages,
        max_tokens=max_tokens,
        extra_headers=OPENROUTER_HEADERS,
    )


async def openrouter_chat_async(prompt: str, system: str = "", smart: bool = False,
                                max_tokens: int = 1024) -> str:
    key = _openrouter_key()
    if not key:
        raise RuntimeError(
            "OPENROUTER_API_KEY não configurada. "
            "Obtenha gratuitamente em openrouter.ai"
        )
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    model = _forcar_free(modelo_or("smart" if smart else "fast"))
    return await _openai_compat_chat_retry(
        OPENROUTER_BASE,
        key,
        model,
        messages,
        max_tokens=max_tokens,
        extra_headers=OPENROUTER_HEADERS,
    )


# ── Cerebras (gpt-oss-120b / zai-glm-4.7) — OpenAI-compat, inferência ULTRARRÁPIDA (~0,04s) ──
# Modelo de RACIOCÍNIO: precisa max_tokens ALTO (o raciocínio consome tokens; com pouco, content vem vazio).
CEREBRAS_BASE = os.environ.get("CEREBRAS_BASE_URL", "https://api.cerebras.ai/v1")
CEREBRAS_MODEL_FAST = os.environ.get("CEREBRAS_MODEL_FAST", "gpt-oss-120b")
CEREBRAS_MODEL_SMART = os.environ.get("CEREBRAS_MODEL_SMART", "gpt-oss-120b")


def _cerebras_key() -> str:
    return os.environ.get("CEREBRAS_API_KEY", "")


def cerebras_available() -> bool:
    return bool(_cerebras_key()) and not desligado("cerebras")


def _cerebras_msgs(prompt: str, system: str) -> list:
    m = []
    if system:
        m.append({"role": "system", "content": system})
    m.append({"role": "user", "content": prompt})
    return m


def cerebras_chat(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    key = _cerebras_key()
    if not key:
        raise RuntimeError("CEREBRAS_API_KEY não configurada (Cerebras).")
    model = CEREBRAS_MODEL_SMART if smart else CEREBRAS_MODEL_FAST
    return _openai_compat_chat_sync_retry(
        CEREBRAS_BASE, key, model, _cerebras_msgs(prompt, system), max_tokens=max(max_tokens, 2048))


async def cerebras_chat_async(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    key = _cerebras_key()
    if not key:
        raise RuntimeError("CEREBRAS_API_KEY não configurada (Cerebras).")
    model = CEREBRAS_MODEL_SMART if smart else CEREBRAS_MODEL_FAST
    return await _openai_compat_chat_retry(
        CEREBRAS_BASE, key, model, _cerebras_msgs(prompt, system), max_tokens=max(max_tokens, 2048))


# ── Cloudflare Workers AI (OpenAI-compat) — ÚLTIMO recurso no pool ─────────────
# Free: 10k Neurons/dia (reseta 00:00 UTC). Acima disso SÓ cobra no plano Workers Paid;
# no plano Free, trava (não cobra). 70B gasta rápido → rede de segurança, NÃO p/ volume.
CLOUDFLARE_MODEL = os.environ.get("CLOUDFLARE_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")

def _cloudflare_creds() -> tuple[str, str]:
    return os.environ.get("CLOUDFLARE_API_KEY", ""), os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")

def cloudflare_available() -> bool:
    k, a = _cloudflare_creds()
    return bool(k and a and _cap_ok("cloudflare"))

def _cloudflare_base() -> str:
    _, acc = _cloudflare_creds()
    return f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/v1"

def _cf_msgs(prompt: str, system: str) -> list:
    m = [{"role": "system", "content": system}] if system else []
    m.append({"role": "user", "content": prompt})
    return m

def cloudflare_chat(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    key, acc = _cloudflare_creds()
    if not (key and acc):
        raise RuntimeError("CLOUDFLARE_API_KEY/ACCOUNT_ID não configurados.")
    r = _openai_compat_chat_sync_retry(_cloudflare_base(), key, CLOUDFLARE_MODEL, _cf_msgs(prompt, system), max_tokens=max_tokens)
    _cap_inc("cloudflare")
    return r

async def cloudflare_chat_async(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    key, acc = _cloudflare_creds()
    if not (key and acc):
        raise RuntimeError("CLOUDFLARE_API_KEY/ACCOUNT_ID não configurados.")
    r = await _openai_compat_chat_retry(_cloudflare_base(), key, CLOUDFLARE_MODEL, _cf_msgs(prompt, system), max_tokens=max_tokens)
    _cap_inc("cloudflare")
    return r


# ── GitHub Models (OpenAI-compat) — ÚLTIMO recurso (free, rate-limit baixo) ────
# PAT com permissão "Models". Llama 70B no pool; DeepSeek-R1 (deepseek/deepseek-r1) disponível
# p/ raciocínio sob demanda via GITHUB_MODELS_MODEL. Free → rede de segurança, não p/ volume.
GITHUB_MODELS_BASE = "https://models.github.ai/inference"
GITHUB_MODELS_MODEL = os.environ.get("GITHUB_MODELS_MODEL", "meta/llama-3.3-70b-instruct")

def _github_models_key() -> str:
    return os.environ.get("GITHUB_MODELS_TOKEN", "")

def github_models_available() -> bool:
    return bool(_github_models_key() and _cap_ok("github_models")) and not desligado("github_models")

def github_models_chat(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    key = _github_models_key()
    if not key:
        raise RuntimeError("GITHUB_MODELS_TOKEN não configurado.")
    r = _openai_compat_chat_sync_retry(GITHUB_MODELS_BASE, key, GITHUB_MODELS_MODEL, _cf_msgs(prompt, system), max_tokens=max_tokens)
    _cap_inc("github_models")
    return r

async def github_models_chat_async(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    key = _github_models_key()
    if not key:
        raise RuntimeError("GITHUB_MODELS_TOKEN não configurado.")
    r = await _openai_compat_chat_retry(GITHUB_MODELS_BASE, key, GITHUB_MODELS_MODEL, _cf_msgs(prompt, system), max_tokens=max_tokens)
    _cap_inc("github_models")
    return r


# ── Provedores diretos extras (free permanente) — ÚLTIMO recurso, data-driven ──
# OpenAI-compat. Ativam SÓ quando a chave existe no .env (senão são pulados). Override de modelo por *_MODEL.
# (base_url, modelo_default, [envs_da_chave], env_do_modelo)
_EXTRA = {
    "sambanova":   ("https://api.sambanova.ai/v1",          "Meta-Llama-3.3-70B-Instruct", ["SAMBANOVA_API_KEY"],            "SAMBANOVA_MODEL"),
    "nvidia":      ("https://integrate.api.nvidia.com/v1",  "nvidia/nemotron-3.5-super-vl-120b-a12b", ["NVIDIA_API_KEY", "NVIDIA_NIM_API_KEY"], "NVIDIA_MODEL"),
    "zai":         (os.environ.get("ZAI_BASE_URL", "https://api.z.ai/api/paas/v4"), "glm-4.7-flash", ["ZAI_API_KEY", "ZHIPU_API_KEY"], "ZAI_MODEL"),
    "siliconflow": ("https://api.siliconflow.com/v1",       "Qwen/Qwen3-8B",               ["SILICONFLOW_API_KEY"],          "SILICONFLOW_MODEL"),
    "cohere":      ("https://api.cohere.ai/compatibility/v1", "command-a-plus-05-2026",    ["COHERE_API_KEY"],               "COHERE_MODEL"),
    # BazaarLink: gateway com modelos PAGOS no catálogo → fixar 'auto:free' (só roteia grátis). NUNCA outro modelo.
    "bazaarlink":  ("https://bazaarlink.ai/api/v1",           "auto:free",                  ["BAZAARLINK_API_KEY"],           "BAZAARLINK_MODEL"),
    # Wisdom Gate: sandbox grátis (one-api) — SEM cartão do dono (billing é da conta deles). DeepSeek-R1 default.
    "wisdomgate":  ("https://wisdom-gate.juheapi.com/v1",     "deepseek-r1",                ["WISDOMGATE_API_KEY"],           "WISDOMGATE_MODEL"),
    # OfoxAI: OpenRouter-style com modelos PAGOS no catálogo → fixar ':free' (guard força :free). Nunca pago.
    "ofox":        ("https://api.ofox.ai/v1",                 "z-ai/glm-4.7-flash:free",    ["OFOX_API_KEY"],                 "OFOX_MODEL"),
    # Routeway: OpenRouter-style; catálogo tem pagos → guard força ':free' (llama-3.3-70b-instruct:free).
    "routeway":    ("https://api.routeway.ai/v1",             "llama-3.3-70b-instruct:free", ["ROUTEWAY_API_KEY"],            "ROUTEWAY_MODEL"),
    # Kilo (gateway OpenAI-compat): SÓ ids da lista branca viva (`guarda_gratis`); saldo zero (`isDepleted`) faz o
    # pago dar 402. Fora do pool geral (não está em `_get_provider_order`): só quem pede pelo nome (E8, leitura dupla).
    "kilo":        (KILO_BASE,                                 "particle-ai/particle-1:free", ["KILO_API_KEY"],             "KILO_MODEL"),
    # 29/11/2026 (dono: «tudo gratuito pode usar»). Fora de `_get_provider_order`: só quem pede pelo nome, depois da
    # bancada de coleta (≥ Sonnet, zero erro). Guarda anti-cobrança em `_extra_cfg` e cap mensal em `_MONTH_CAP`.
    # Runcrate: cota SEMANAL grátis em 5 modelos (login GitHub, saldo US$ 0, sem cartão) — só a lista branca.
    "runcrate":    ("https://api.runcrate.ai/v1",             "deepseek-ai/DeepSeek-V4.1-Flash", ["RUNCRATE_API_KEY"],      "RUNCRATE_MODEL"),
    # AxForge (UE): 3 mi tokens/30 dias grátis após "card check" — CARTÃO CADASTRADO: cap baixo (abaixo do grátis).
    "axforge":     ("https://api.axforge.ai/v1",              "qwen3.8-27b",                ["AXFORGE_API_KEY"],              "AXFORGE_MODEL"),
    # AionLabs: 20 mil tokens/dia grátis compartilhados (doc oficial de rate limits); cartão verificado, não cobra.
    "aion":        ("https://api.aionlabs.ai/v1",             "aion-labs/aion-3.5-mini",    ["AION_API_KEY"],                 "AION_MODEL"),
    # Scaleway Generative APIs: 1 mi tokens grátis por conta, SEM renovação (sem cartão; respondeu 200 em 29/11).
    "scaleway":    ("https://api.scaleway.ai/v1",             "qwen3-235b-a22b-instruct-2507", ["SCALEWAY_API_KEY"],          "SCALEWAY_MODEL"),
    # Gonka Broker: 100 mil tokens iniciais grátis (SMS +55 recusado) — gasta e acaba; sem cartão.
    "gonka":       ("https://proxy.gonkabroker.com/v1",       "zai-org/GLM-5.3-Flash",      ["GONKA_API_KEY"],                "GONKA_MODEL"),
    # Mistral (tier Experiment ~1B tok/mês): small default; Codestral (coding) via MISTRAL_MODEL=codestral-latest.
    "mistral":     ("https://api.mistral.ai/v1",              "mistral-small-latest",       ["MISTRAL_API_KEY"],              "MISTRAL_MODEL"),
}

# Guard-rail de CUSTO (§4.1): provedores que COBRAM acima do free → cap mensal de requisições
# server-side (conservador, bem abaixo do teto free). Ao atingir, o provedor é PULADO no mês.
# Persistido em data/.llm_month_cap.json (reset automático por mês).
# Cap mensal por provedor (req/mês), tunado ao free de cada um — guarda zero-cobrança + respeita o limite free.
# Override por env CAP_<PROVEDOR> (ex.: CAP_COHERE=2000). 0/negativo = sem cap.
_MONTH_CAP = {
    "sambanova":     600,    # ~20 req/dia
    "nvidia":        1500,   # créditos free + cota diária
    "zai":           5000,   # GLM-Flash generoso
    "siliconflow":   5000,   # modelos free sem limite rígido
    "cohere":        1000,   # trial free rate-limited
    "cloudflare":    1500,   # 10k neurons/dia (≈ conservador p/ 70B)
    "github_models": 3000,   # rate-limit baixo
    "bazaarlink":    3000,   # 150 req/dia free (auto:free)
    "wisdomgate":    3000,   # sandbox grátis (cap conservador)
    "ofox":          3000,   # gateway :free
    "routeway":      3000,   # gateway :free
    "mistral":       8000,   # tier Experiment ~1B tok/mes
    "kilo":          4000,   # 200/h por IP (doc); cap conservador — a lista branca é quem impede cobrança
    "runcrate":      2000,   # cota semanal grátis em 5 modelos; saldo 0 sem cartão (o pago dá erro, não cobra)
    "axforge":       250,    # 3 mi tok/30 d grátis; cartão cadastrado → 250 req × ≤ 10 mil tok fica abaixo do grátis
    "gonka":         20,     # 100 mil tokens iniciais, uma vez só
    "aion":          400,    # 20 mil tok/dia grátis: ~13 req/dia de ≤ 1,5 mil tokens
    "scaleway":      150,    # 1 mi tokens por conta, sem renovação: 150 req × ≤ 6 mil tokens
}
_MONTH_CAP = {k: int(os.environ.get(f"CAP_{k.upper()}", v)) for k, v in _MONTH_CAP.items()}
_MONTH_CAP = {k: v for k, v in _MONTH_CAP.items() if v > 0}
_CAP_FILE = pathlib.Path("/home/ubuntu/JFN/data/.llm_month_cap.json")

def _mes_atual() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y%m")

def _cap_load() -> dict:
    try:
        return json.loads(_CAP_FILE.read_text())
    except Exception:
        return {}

def _cap_count(name: str) -> int:
    return int((_cap_load().get(_mes_atual()) or {}).get(name, 0))

def _cap_inc(name: str) -> None:
    if name not in _MONTH_CAP:
        return
    d = _cap_load(); m = _mes_atual()
    d = {m: d.get(m, {})}  # só o mês corrente (limpa meses velhos)
    d[m][name] = d[m].get(name, 0) + 1
    try:
        _CAP_FILE.write_text(json.dumps(d))
    except (OSError, TypeError) as exc:
        logger.debug("gravação do cap mensal falhou: %s", exc)

def _cap_ok(name: str) -> bool:
    cap = _MONTH_CAP.get(name)
    return cap is None or _cap_count(name) < cap

def _envk(*names: str) -> str:
    for n in names:
        v = os.environ.get(n, "")
        if v:
            return v
    return ""

def extra_available(name: str) -> bool:
    spec = _EXTRA.get(name)
    return bool(spec and _envk(*spec[2]) and _cap_ok(name)) and not desligado(name)  # cap mensal (§4.1) impede cobrança

# Runcrate: SÓ os modelos que a documentação OFICIAL mostra na cota semanal grátis (llms-full.txt, 29/11/2026:
# "deepseek-ai/DeepSeek-V4.1-Flash (free tier)", "openai/gpt-oss-120b (free tier)"). O painel diz "5 open models",
# mas os outros 3 (GLM-5.3, GLM-5.3-Flash, Qwen3.8-Flash) vêm de lista de terceiros, sem prova — ficam fora até prova.
# Provedores de crédito novo (29/11/2026) de cota RENOVÁVEL que só entram em produção DEPOIS da bancada de leitura
# (≥ Sonnet, zero erro grave): fora de `_get_provider_order` e da reserva do `direcionamento_cerebro._gerar_default`.
# Crédito ÚNICO (Gonka 100 mil tokens, Scaleway 1 mi) fica FORA desta lista — dono 29/11: «se testar pela bancada vão
# acabar»: entram direto na reserva da cascata e o que produzem vai à fila de conferência do Opus (PENDENTE até lá).
SO_BANCADA = frozenset({"runcrate", "axforge", "aion"})
RUNCRATE_GRATIS = frozenset({"deepseek-ai/DeepSeek-V4.1-Flash", "openai/gpt-oss-120b"})


def _extra_cfg(name: str):
    base, dmodel, keys, menv = _EXTRA[name]
    model = os.environ.get(menv, dmodel)
    if name == "bazaarlink" and not model.endswith(":free") and model != "auto:free":
        model = "auto:free"  # guard anti-cobrança: catálogo tem modelos PAGOS; só roteia grátis
    if name == "ofox" and not model.endswith(":free"):
        model = "z-ai/glm-4.7-flash:free"  # guard anti-cobrança: só modelos :free
    if name == "routeway" and not model.endswith(":free"):
        model = "llama-3.3-70b-instruct:free"  # guard anti-cobrança: só :free
    if name == "runcrate" and model not in RUNCRATE_GRATIS:
        raise ModeloNaoGratis(f"runcrate: {model!r} fora dos 5 modelos grátis da cota semanal")
    return base, _envk(*keys), model

def extra_chat(name: str, prompt: str, system: str = "", max_tokens: int = 1024) -> str:
    base, key, model = _extra_cfg(name)
    if not key:
        raise RuntimeError(f"{name}: chave ausente")
    r = _openai_compat_chat_sync_retry(base, key, model, _cf_msgs(prompt, system), max_tokens=max_tokens)
    _cap_inc(name)  # conta p/ o cap mensal (provedores que cobram acima do free)
    return r

async def extra_chat_async(name: str, prompt: str, system: str = "", max_tokens: int = 1024) -> str:
    base, key, model = _extra_cfg(name)
    if not key:
        raise RuntimeError(f"{name}: chave ausente")
    r = await _openai_compat_chat_retry(base, key, model, _cf_msgs(prompt, system), max_tokens=max_tokens)
    _cap_inc(name)
    return r


# ── Gemini no pool (rotação do pool de chaves do JFN via direcionamento_cerebro) ──
# Qualidade alta: entra no pool free_llm para REDUNDÂNCIA (todas as IAs têm gemini também).
# Import local p/ evitar import circular.
def gemini_available() -> bool:
    try:
        from compliance_agent.direcionamento_cerebro import _gemini_keys
        return bool(_gemini_keys())
    except Exception:  # noqa: BLE001
        return False


def _gemini_msgs(prompt: str, system: str) -> list:
    return ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]


async def gemini_chat_async(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    from compliance_agent.direcionamento_cerebro import gerar_gemini
    # max_tokens propagado (antes era descartado: Hermes pedia 8000 e o default 4096 truncava o
    # raciocínio longo quando a cascata caía no Gemini). `smart` segue sem efeito aqui (modelo é
    # escolhido pela cascata interna do gerar_gemini).
    return await gerar_gemini(_gemini_msgs(prompt, system), max_tokens=max(max_tokens, 1024))


def gemini_chat(prompt: str, system: str = "", smart: bool = False, max_tokens: int = 1024) -> str:
    import asyncio
    try:
        return asyncio.run(gemini_chat_async(prompt, system=system, smart=smart, max_tokens=max_tokens))
    except RuntimeError:  # já há event loop rodando → roda em thread isolada
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            return ex.submit(lambda: asyncio.run(gemini_chat_async(prompt, system=system))).result()


async def qwen_chat_async(prompt: str, system: str = "", smart: bool = False,
                          max_tokens: int = 1024) -> str:
    """Qwen como provedor PRIMÁRIO (via OpenRouter, evitando o 429 recorrente do Groq).

    Antes era importado em hermes_agent.py mas não existia (ImportError a cada chamada,
    mascarado pelo fallback). Aqui roteia para o modelo Qwen do OpenRouter; se OpenRouter/Qwen
    falhar, cai para o melhor provedor livre disponível (cascata de `_get_provider_order`).
    """
    try:
        if openrouter_available():
            return await openrouter_chat_async(prompt, system=system, smart=smart, max_tokens=max_tokens)
    except Exception as exc:  # noqa: BLE001 — fallback total p/ pool free
        logger.debug("openrouter indisponível, caindo p/ pool free: %s", exc)
    return await best_free_chat_async(prompt, system=system, smart=smart)


# ── Interface unificada (escolhe o melhor disponível) ─────────────────────────

# ── Cooldown + classificação de erro (aprendido do LiteLLM router) ────────────
# Tira do pool, por N s, o provedor que acabou de falhar — evita gastar o 1º slot
# num provedor morto/limitado (429) a cada request. Memória EM PROCESSO (vale dentro
# de um lote do sweep; reinício zera). Curto p/ transitório, longo p/ chave ruim.
_COOLDOWN: dict[str, float] = {}      # provider -> deadline (monotonic)

def _classificar_erro(exc: Exception) -> tuple[str, float]:
    """(motivo, segundos_de_cooldown) por TIPO de erro — em vez de tratar tudo igual."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    # Erro embutido em HTTP 200 carrega o código real no próprio objeto — sem isto, um 502
    # do upstream caía no genérico de 15 s em vez do cooldown de servidor.
    if status is None:
        status = getattr(exc, "codigo", None)
    s = (str(exc) or "").lower()
    if (status == 429 or "429" in s) and ("perday" in s or "per day" in s or "daily" in s):
        return ("cota-diaria", 1800.0)   # 29/11/2026: 1.161 recusas/dia ao Gemini com 45 s; 30 min (há 11 chaves)
    if status == 429 or "429" in s or "rate limit" in s or "quota" in s or "too many requests" in s:
        return ("rate-limit", 45.0)
    if status in (401, 403) or "unauthor" in s or "invalid api key" in s or "invalid_api_key" in s \
            or "forbidden" in s or "permission" in s:
        return ("auth", 1800.0)          # chave ruim/sem permissão → pula 30min (retry é inútil)
    if "timeout" in s or "timed out" in s or "connect" in s or "connection" in s:
        return ("timeout", 20.0)
    if status in (500, 502, 503, 504) or "server error" in s or "overload" in s or "503" in s:
        return ("server", 30.0)
    return ("erro", 15.0)

# Cooldown COMPARTILHADO entre processos (29/11/2026): na esteira cada job é um processo novo, e o dicionário em
# memória morria com ele — o job seguinte batia de novo no provedor recusado (1.161 recusas de cota diária do Gemini
# em 24 h, 660 só na perícia integral). Arquivo pequeno, prazo em relógio de parede; best-effort (falha de I/O cai
# no comportamento antigo, só em memória). `JFN_LLM_COOLDOWN` desvia o arquivo (teste não suja o real).
_COOLDOWN_MIN_COMPARTILHAR = 60.0     # pausas curtas (timeout 20 s, erro 15 s) não valem o I/O


def _cooldown_arquivo() -> pathlib.Path:
    import os
    return pathlib.Path(os.environ.get("JFN_LLM_COOLDOWN") or (pathlib.Path(__file__).resolve().parents[2]
                                                               / "data" / "llm_cooldown.json"))


def _cooldown_ler() -> dict:
    try:
        return json.loads(_cooldown_arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _cooldown_gravar(d: dict) -> None:
    import os
    arq = _cooldown_arquivo()
    agora = time.time()
    try:
        tmp = arq.with_name(f".{arq.name}.{os.getpid()}")
        tmp.write_text(json.dumps({k: v for k, v in d.items() if v > agora}), encoding="utf-8")
        os.replace(tmp, arq)
    except OSError as e:                      # best-effort: o cooldown em memória continua valendo
        logger.debug("cooldown compartilhado não gravado (%s)", type(e).__name__)


def _em_cooldown(provider: str) -> bool:
    if _COOLDOWN.get(provider, 0.0) > time.monotonic():
        return True
    return float(_cooldown_ler().get(provider) or 0.0) > time.time()


def _marcar_cooldown(provider: str, exc: Exception) -> tuple[str, float]:
    motivo, dur = _classificar_erro(exc)
    _COOLDOWN[provider] = time.monotonic() + dur
    if dur >= _COOLDOWN_MIN_COMPARTILHAR:
        d = _cooldown_ler()
        d[provider] = max(float(d.get(provider) or 0.0), time.time() + dur)
        _cooldown_gravar(d)
    return motivo, dur


def _limpar_cooldown(provider: str) -> None:
    _COOLDOWN.pop(provider, None)
    d = _cooldown_ler()
    if provider in d:
        d.pop(provider)
        _cooldown_gravar(d)

_TRACE_DB = pathlib.Path(__file__).resolve().parents[2] / "data" / "llm_trace.db"


def _trace(provider: str, ok: bool, ms: int, erro: str = "", modelo: str = "",
           tokens_in: int | None = None, tokens_out: int | None = None, usd: float | None = None,
           chars_in: int | None = None, chars_out: int | None = None) -> None:
    """Telemetria LOCAL mínima da cadeia (só metadados — nunca prompt/resposta; sigilo por design).

    Veredito Langfuse 2026-07-07: self-host (Postgres+ClickHouse+Redis+S3) inviável na VM 2vCPU;
    cloud grátis mandaria conteúdo de investigação p/ terceiro → cherry-pick do conceito, local.
    Consulta: sqlite3 data/llm_trace.db 'SELECT provedor, ok, COUNT(*), AVG(ms) FROM llm_trace GROUP BY 1,2'.
    11/11/2026: + `modelo`, `tokens_in`, `tokens_out` (o caminho do Gemini das perícias ficou sem trace de
    14/08 a 11/11 — volume desconhecido). `JFN_LLM_TRACE_DB` desvia o arquivo (teste não suja a medição real).
    22/11/2026: + `usd` (custo REAL devolvido pelo provedor pago — `llm/openrouter_pago`); grátis fica NULL.
    23/11/2026: + `tarefa` (estágio: `JFN_LLM_TAREFA` ou o nome do script em execução) — linha de base de tokens
    por estágio da reescrita (docs/PLANO-PLATAFORMA-EVIDENCIAS.md, Fase 0d). + `chars_in`/`chars_out`: caracteres
    EXATOS enviados/recebidos na cadeia grátis, cujos provedores não devolvem a contagem de tokens (não é estimativa).
    """
    import os
    import sqlite3
    import sys
    try:
        con = sqlite3.connect(os.environ.get("JFN_LLM_TRACE_DB") or _TRACE_DB, timeout=2)
        con.execute("CREATE TABLE IF NOT EXISTS llm_trace("
                    "ts TEXT DEFAULT (datetime('now')), provedor TEXT, ok INT, ms INT, erro TEXT)")
        cols = {r[1] for r in con.execute("PRAGMA table_info(llm_trace)")}
        for c, t in (("modelo", "TEXT"), ("tokens_in", "INT"), ("tokens_out", "INT"), ("usd", "REAL"),
                     ("tarefa", "TEXT"), ("chars_in", "INT"), ("chars_out", "INT")):
            if c not in cols:   # base antiga (só ts..erro): migra no lugar, sem perder linha
                con.execute(f"ALTER TABLE llm_trace ADD COLUMN {c} {t}")
        tarefa = os.environ.get("JFN_LLM_TAREFA") or (pathlib.Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else None)
        con.execute("INSERT INTO llm_trace(provedor, ok, ms, erro, modelo, tokens_in, tokens_out, usd, tarefa, "
                    "chars_in, chars_out) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (provider, int(ok), ms, (erro or "")[:200], modelo or None, tokens_in, tokens_out, usd,
                     (tarefa or None) and tarefa[:60], chars_in, chars_out))
        con.commit()
        con.close()
    except (sqlite3.Error, OSError):
        logger.debug("telemetria não gravada (nunca derruba a cadeia)")


def best_free_chat(
    prompt: str,
    system: str = "",
    smart: bool = False,
    fallback: str = "",
) -> str:
    """
    Tenta provedores gratuitos em ordem de preferência.
    Ordem padrão: a de `_get_provider_order` (gemini → groq → openrouter → …).
    Configura com FREE_LLM_PREFER=<provedor> ou FREE_LLM_ONLY=<lista>.

    Se nenhum disponível e fallback fornecido, retorna fallback.
    Raises RuntimeError se tudo falhar e sem fallback.
    """
    order = _get_provider_order()

    last_error: Exception | None = None
    for provider in order:
        if _em_cooldown(provider):      # provedor que falhou há pouco → pula (não gasta slot)
            continue
        _ini = time.monotonic()
        try:
            resp = None
            if provider == "cerebras" and cerebras_available():
                resp = cerebras_chat(prompt, system=system, smart=smart)
            elif provider == "gemini" and gemini_available():
                resp = gemini_chat(prompt, system=system, smart=smart)
            elif provider == "groq" and groq_available():
                resp = groq_chat(prompt, system=system, smart=smart)
            elif provider == "openrouter" and openrouter_available():
                resp = openrouter_chat(prompt, system=system, smart=smart)
            elif provider == "cloudflare" and cloudflare_available():
                resp = cloudflare_chat(prompt, system=system, smart=smart)
            elif provider == "github_models" and github_models_available():
                resp = github_models_chat(prompt, system=system, smart=smart)
            elif provider in _EXTRA and extra_available(provider):
                resp = extra_chat(provider, prompt, system=system)
            if resp is not None and str(resp).strip():
                _limpar_cooldown(provider)   # voltou a responder → reabilita
                _trace(provider, True, int((time.monotonic() - _ini) * 1000),
                       chars_in=len(prompt) + len(system or ""), chars_out=len(str(resp)))
                return resp
            if resp is not None:  # "" = resposta vazia — NÃO é resposta; segue a cadeia
                _trace(provider, False, int((time.monotonic() - _ini) * 1000), "resposta vazia")
        except Exception as e:
            last_error = e
            _trace(provider, False, int((time.monotonic() - _ini) * 1000), f"{type(e).__name__}: {e}")
            _marcar_cooldown(provider, e)     # cooldown por TIPO de erro
            continue

    if fallback:
        return fallback
    raise RuntimeError(
        f"Nenhum LLM gratuito disponível. Último erro: {last_error}. "
        "Configure GROQ_API_KEY ou OPENROUTER_API_KEY no .env."
    )


async def best_free_chat_async(
    prompt: str,
    system: str = "",
    smart: bool = False,
    fallback: str = "",
) -> str:
    order = _get_provider_order()

    last_error: Exception | None = None
    for provider in order:
        if _em_cooldown(provider):      # provedor que falhou há pouco → pula
            continue
        _ini = time.monotonic()
        try:
            resp = None
            if provider == "cerebras" and cerebras_available():
                resp = await cerebras_chat_async(prompt, system=system, smart=smart)
            elif provider == "gemini" and gemini_available():
                resp = await gemini_chat_async(prompt, system=system, smart=smart)
            elif provider == "groq" and groq_available():
                resp = await groq_chat_async(prompt, system=system, smart=smart)
            elif provider == "openrouter" and openrouter_available():
                resp = await openrouter_chat_async(prompt, system=system, smart=smart)
            elif provider == "cloudflare" and cloudflare_available():
                resp = await cloudflare_chat_async(prompt, system=system, smart=smart)
            elif provider == "github_models" and github_models_available():
                resp = await github_models_chat_async(prompt, system=system, smart=smart)
            elif provider in _EXTRA and extra_available(provider):
                resp = await extra_chat_async(provider, prompt, system=system)
            if resp is not None and str(resp).strip():
                _limpar_cooldown(provider)
                _trace(provider, True, int((time.monotonic() - _ini) * 1000),
                       chars_in=len(prompt) + len(system or ""), chars_out=len(str(resp)))
                return resp
            if resp is not None:  # "" = resposta vazia — NÃO é resposta; segue a cadeia
                _trace(provider, False, int((time.monotonic() - _ini) * 1000), "resposta vazia")
        except Exception as e:
            last_error = e
            _trace(provider, False, int((time.monotonic() - _ini) * 1000), f"{type(e).__name__}: {e}")
            _marcar_cooldown(provider, e)
            continue

    if fallback:
        return fallback
    raise RuntimeError(f"Nenhum LLM gratuito disponível. Último erro: {last_error}.")


def _get_provider_order() -> list[str]:
    """Returns provider priority list based on FREE_LLM_PREFER."""
    # Cerebras 1º (ultrarrápido/grátis, ideal p/ volume do sweep); GEMINI no pool p/ redundância+qualidade
    # (fallback forte); depois groq/openrouter. (ollama/local removido em 15/11/2026.)
    # cloudflare/github_models/extras por ÚLTIMO: free com cap/rate-limit baixo → rede de segurança, não p/ volume
    # 09/11/2026 (bench medido, ver docs): gemini 1º (pool de 8 chaves × cascata de modelos); groq qwen3.8
    # (curto e rápido; 413 acima de ~8k tokens falha em 1 s); openrouter :free; nvidia (termos: prototipagem
    # — reserva, nunca 1º); cloudflare (10k neurons/dia); cohere (1k/mês); zai glm-4.7-flash; resto no fim.
    # Os de _DESLIGADOS continuam na lista só para nome conhecido, mas são filtrados abaixo.
    all_providers = ["gemini", "groq", "openrouter", "nvidia", "cloudflare", "cohere", "zai",
                     "bazaarlink", "ofox", "routeway",
                     "cerebras", "github_models", "sambanova", "siliconflow", "wisdomgate", "mistral"]
    # CADEIA CURTA PARA VOLUME (`FREE_LLM_ONLY`). Medido em 2026-08-13 no sweep do SEI: com o
    # cerebras em 429 (cota do dia estourada, 50 vezes), CADA leitura passava a percorrer os doze
    # provedores em sequência, somando o timeout de todos — 437 chamadas em 4 h para 54 sucessos
    # (12%) e 7,5 horas de espera acumulada. Não é o modelo que era lento: era a cascata.
    #
    # Quem faz VOLUME declara a lista curta e falha rápido, para tentar de novo mais tarde, em vez
    # de gastar minutos por leitura provando que todo mundo está fora. Nome desconhecido é ignorado
    # com aviso — silêncio aqui foi exatamente o que fez `FREE_LLM_PREFER=nous` (provedor que não
    # existe) parecer configurado por semanas.
    somente = [x.strip().lower() for x in os.environ.get("FREE_LLM_ONLY", "").split(",") if x.strip()]
    if somente:
        curta = [p for p in somente if p in all_providers and not desligado(p)]
        if len(curta) != len(somente):
            logger.warning("FREE_LLM_ONLY tem nome(s) que não existem: %s",
                           [p for p in somente if p not in all_providers])
        if curta:
            return curta
    all_providers = [p for p in all_providers if not desligado(p)]
    prefer = FREE_LLM_PREFER.strip().lower()
    if prefer in all_providers:
        return [prefer] + [p for p in all_providers if p != prefer]
    return all_providers


# ── Helpers de alto nível (sem async — para uso no motor de regras) ───────────

def extrair_entidades_texto(texto: str) -> dict:
    """Extrai entidades nomeadas. Sem custo Claude."""
    prompt = (
        "Extraia do texto:\n"
        "- nomes de pessoas\n- empresas/órgãos\n- valores monetários\n"
        "- CPFs (formato 000.000.000-00)\n- CNPJs\n"
        "Responda em JSON com chaves: pessoas, empresas, valores, cpfs, cnpjs\n\n"
        f"Texto: {texto[:1500]}\n\nJSON:"
    )
    try:
        resultado = best_free_chat(prompt, fallback="{}")
        match = re.search(r"\{.*\}", resultado, re.DOTALL)
        if match:
            return json.loads(match.group())
    except ValueError as exc:
        logger.debug("JSON do LLM ilegível: %s", exc)
    return {"pessoas": [], "empresas": [], "valores": [], "cpfs": [], "cnpjs": []}


def status_provedores() -> dict:
    """Retorna status de todos os provedores de LLM gratuito."""
    return {
        "groq": {
            "disponivel": groq_available(),
            "modelo_fast": GROQ_MODEL_FAST,
            "modelo_smart": GROQ_MODEL_SMART,
            "custo": "gratuito (com limites de taxa)",
            "obter_chave": "https://console.groq.com",
        },
        "openrouter": {
            "disponivel": openrouter_available(),
            "modelo_fast": modelo_or("fast"),
            "modelo_smart": modelo_or("smart"),
            "destaque": "Hermes-3 405B disponível gratuitamente",
            "custo": "gratuito (modelos :free)",
            "obter_chave": "https://openrouter.ai",
        },
        "preferencia": FREE_LLM_PREFER,
        "ordem_fallback": _get_provider_order(),
    }


if __name__ == "__main__":                       # python -m compliance_agent.llm.free_llm kilo
    import sys as _sys
    if _sys.argv[1:2] == ["kilo"]:
        from dotenv import load_dotenv
        load_dotenv(pathlib.Path(__file__).resolve().parents[2] / ".env")
        _r = atualizar_catalogo_kilo()
        print(json.dumps({k: v for k, v in _r.items() if k != "em_epoch"}, ensure_ascii=False))
        raise SystemExit(0 if _r.get("ok") else 1)
