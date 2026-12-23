# -*- coding: utf-8 -*-
"""claude_api — o SEGUNDO backend do motor Claude: a API da Anthropic, paga, com teto DURO em dólares.

Recurso liberado pelo dono em 13/11/2026: "pode usar até 100 USD de API pra acelerar isso" — e, no mesmo dia,
"use os modelos mais baratos na api [...] opus fica muito caro", "veja como fazer render os 100 dólares" e
"não pode ter margem pra erro em nada. esse é um projeto de governo". Daí as regras deste módulo:

  · a ASSINATURA (`claude_motor`, CLI) é a primeira opção; a API entra quando a assinatura está sem cota, quando
    a trava do único `claude` da VM está ocupada, ou para LOTE (Batch API, metade do preço — o padrão sempre
    que ninguém espera a resposta);
  · Haiku 5.5 é o modelo da API; Sonnet 5.5 só nas tarefas em que uma amostra provou erro do Haiku
    (`JFN_API_SONNET_TAREFAS`); Opus NUNCA pela API (fica na assinatura);
  · o modelo barato NUNCA decide sozinho: ele extrai, tria e SUGERE. O que vira fato no painel passa pela
    dupla leitura e pela verificação (ver `verificacao.py` e os consumidores);
  · parte fixa do prompt (instruções, exemplos) vai no `system` com `cache_control` (leitura a 0,1×); o item
    variável vai no fim. A leitura de cache é contada no livro-caixa para provar que o cache pega;
  · saída enxuta: JSON estruturado (`output_config.format`), `max_tokens` justo, `effort` baixo em
    classificação; resultado idêntico não se paga duas vezes (memória por hash da entrada).

A CHAVE: lida em tempo de execução de `~/.config/jfn/anthropic.env` (`ANTHROPIC_API_KEY_JFN`, arquivo 600,
FORA do repositório). Nunca vai para log, `.env` do JFN, commit, mensagem ou exceção (o motivo de falha leva só
o TIPO da exceção). Sem o arquivo, o backend some em silêncio — nunca quebra. Regra §4.1: API paga cobra.

O TETO (nunca reinicia sozinho): custo de CADA resposta = `usage` (entrada, saída, leitura e escrita de cache)
× preço, acumulado em `data/claude_api_gasto.json` sob trava de arquivo. Antes da chamada a entrada é CONTADA
(`count_tokens`) e a saída estimada pelo `max_tokens` inteiro; a estimativa fica RESERVADA enquanto a chamada
roda (paralelismo não fura teto). Recusa se passar do teto total − US$ 5 OU do teto do BALDE da tarefa
(orçamento do dono: triagem 10 · normalização de itens 10 · extração do SEI 35 · revisão cética 20 ·
calibração 10 · reserva 15, esta só com `JFN_API_RESERVA_LIBERADA=1`). Tarefa pausada por queda de
qualidade também é recusada até alguém despausar.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

from compliance_agent.llm import arquivo_estado as arq

logger = logging.getLogger(__name__)

# ids conferidos no binário instalado (Claude Code 2.1.323, 13/11/2026) sem gastar chamada — os MESMOS do motor
# pela assinatura (`claude_motor` importa daqui): um id só por modelo.
MODELO_JUIZO = "claude-opus-5-6"    # dono 21/12/2026: «opus 5.5 e 5.6 têm o mesmo preço? se tiver use o atual»
MODELO_VOLUME = "claude-sonnet-5-5"
MODELO_BARATO = "claude-haiku-5-5"
MODELO_API_PADRAO = MODELO_BARATO

# US$ por 1M tokens (entrada, saída) — tabela do dono de 13/11/2026 (= skill claude-api, cache 2026-11-03).
# Haiku: até 100K tokens de prompt; acima disso 0,50/2,50 — aplicado quando a entrada passa de 100K.
PRECOS = {
    MODELO_JUIZO: (4.00, 20.00),
    MODELO_VOLUME: (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),       # o anterior: laudos e registros antigos (mesmo preço, doc oficial 21/12)
    "claude-sonnet-5-6": (2.00, 10.00),     # perícia de processo simples (idem)
    MODELO_BARATO: (0.10, 0.50),
}
_HAIKU_LONGO = (0.50, 2.50)
_LEITURA_CACHE = 0.10       # × preço de entrada
_ESCRITA_CACHE = 1.25       # × preço de entrada (TTL 5 min)
_ESCRITA_CACHE_1H = 2.0     # × preço de entrada (TTL 1 h — o do lote, 17/12/2026)
TTL_LOTE = "1h"             # lote: pedidos processados fora de ordem e por horas; 5 min expirava entre eles (doc oficial)
DESCONTO_LOTE = 0.50
MARGEM_USD = 5.0
_BETA_FALLBACK = "server-side-fallback-2026-07-01"
_COM_FALLBACK = {MODELO_VOLUME}     # Opus não passa pela API; o Haiku não tem fallback do servidor

# Orçamento do dono por BALDE (US$). Tarefas de juízo que caem da assinatura para a API pagam da revisão.
BALDES_USD = {"triagem_alertas": 10.0, "normalizacao_itens": 10.0, "extracao_sei": 35.0,
              "revisao_cetica": 20.0, "calibracao": 10.0, "reserva": 15.0,
              # dono 17/12/2026: perícia e E8 pela API com autorização própria (AUT-20261217-01 / -02)
              "pericia_integral": 150.0, "leitura_integral": 40.0,
              # dono 17/12/2026: «essa semana vc gasta tudo que tiver de api ate 19/12» — leitura do recorte do E6
              "ocr_visao": 20.0}
_BALDES_COM_AUTORIZACAO = {"pericia_integral", "leitura_integral", "ocr_visao"}   # teto já dado pela autorização: fora da escala
BALDE_DA_TAREFA = {
    "triagem_alertas": "triagem_alertas",
    "normalizacao_itens": "normalizacao_itens",
    "extracao_sei": "extracao_sei",
    "leitura_integral": "leitura_integral",   # 17/12/2026: balde próprio (era extracao_sei, já acima do teto)
    "ocr_visao": "ocr_visao",                 # 17/12/2026: 3ª leitura do recorte (E6) pelo Haiku com visão
    "pericia_integral": "pericia_integral",   # 17/12/2026: perícia só pela API (antes caía na reserva fechada)
    "pericia_execucao": "revisao_cetica", "pericia_fornecedor": "revisao_cetica",
    "parecer_juridico": "revisao_cetica", "camada_subjetiva": "revisao_cetica",
    "investigacao_risco": "revisao_cetica", "revisao_cetica": "revisao_cetica",
    "calibracao": "calibracao", "fumaca": "calibracao",
}

# Saída máxima por tarefa (o padrão de 4.000 corta JSON longo). Medido 20/11/2026: `camada_subjetiva` (hipóteses do
# Governo Couto) caiu 5× em "resposta cortada no max_tokens" pela API — cada uma pagou a entrada e não rendeu nada.
MAX_TOKENS_TAREFA = {"camada_subjetiva": 16000}

ultimo_motivo: str = ""

# Marca de proveniência de toda resposta que saiu daqui: `<id>@api` (síncrona) ou `<id>@api-lote#<versão>` (Batch).
# Resposta com esta marca NÃO é da assinatura: vai à fila de conferência do Opus e nunca vira VERIFICADO sozinha.
SUFIXO_API = "@api"


def pela_api(modelo) -> bool:
    """A resposta veio do Claude barato pela API paga (não da assinatura)?"""
    return SUFIXO_API in str(modelo or "")


def balde(tarefa: str) -> str:
    return BALDE_DA_TAREFA.get(tarefa, "reserva")


def modelo_para(tarefa: str) -> str:
    """Haiku, ou Sonnet se a tarefa está em `JFN_API_SONNET_TAREFAS` (amostra provou erro do Haiku)."""
    sonnet = {t.strip() for t in os.environ.get("JFN_API_SONNET_TAREFAS", "").split(",") if t.strip()}
    return MODELO_VOLUME if tarefa in sonnet else MODELO_API_PADRAO


def opus_liberado() -> bool:
    return (os.environ.get("JFN_API_OPUS") or _ler_env().get("JFN_API_OPUS") or "0").strip() == "1"


def _sem_opus(modelo: str) -> str:
    # pela FAMÍLIA, não pelo id: um Opus de outra versão também não passa pela API (decisão do dono, 13/11/2026).
    # Com a liberação AVULSA (dono, 20/11/2026: "bora usar os créditos de api pra não terminar a cota"), o juízo que
    # pedia Opus cai no Sonnet — melhor que o Haiku; a resposta segue marcada @api e vai à conferência do Opus.
    # 17/12/2026 (dono: «pode usar opus na api também»): com JFN_API_OPUS=1 (ambiente ou anthropic.env) o Opus passa.
    if "opus" in (modelo or "").lower() and opus_liberado():
        return modelo
    if "opus" in (modelo or "").lower():
        destino = MODELO_VOLUME if _avulso_usd() > 0 else MODELO_API_PADRAO
        logger.info("claude_api: Opus pedido pela API — rebaixado para %s (decisão do dono)", destino)
        return destino
    return modelo


# ── chave e teto (lidos do arquivo a cada uso; nunca guardados em atributo que vá parar em repr/log) ──────
def _arquivo_env() -> Path:
    return Path(os.environ.get("JFN_ANTHROPIC_ENV") or (Path.home() / ".config" / "jfn" / "anthropic.env"))


def _ler_env() -> dict:
    try:
        linhas = _arquivo_env().read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    d = {}
    for ln in linhas:
        ln = ln.strip()
        if ln and not ln.startswith("#") and "=" in ln:
            k, v = ln.split("=", 1)
            d[k.strip().removeprefix("export ").strip()] = v.strip().strip('"').strip("'")
    return d


def _chave() -> str | None:
    return _ler_env().get("ANTHROPIC_API_KEY_JFN") or None


def teto_usd() -> float:
    bruto = os.environ.get("JFN_API_TETO_USD") or _ler_env().get("JFN_API_TETO_USD") or "100"
    try:
        return float(bruto)
    except ValueError:
        return 100.0


def _ciclo_cfg() -> tuple[int, float] | None:
    """Crédito de API do plano do dono (20/11/2026: "os créditos resetam dia 19/12, então faça uso proporcional por
    dia para que os 200 usd sejam gastos completamente mas nunca tão antes do tempo"). Configurado no .env da chave
    por `JFN_API_CICLO_DIA` (dia do mês em que o crédito renova) e `JFN_API_CICLO_USD` (crédito do ciclo).
    Sem os dois ⇒ None e vale só o teto fixo `JFN_API_TETO_USD`."""
    env = _ler_env()
    dia = os.environ.get("JFN_API_CICLO_DIA") or env.get("JFN_API_CICLO_DIA")
    usd = os.environ.get("JFN_API_CICLO_USD") or env.get("JFN_API_CICLO_USD")
    try:
        d, u = int(dia), float(usd)
    except (TypeError, ValueError):
        return None
    return (d, u) if 1 <= d <= 28 and u > 0 else None


def ciclo(agora: datetime | None = None) -> dict | None:
    """Ciclo corrente do crédito: início (último dia `CICLO_DIA` passado), fim (próximo) e quanto dele já pode ter
    sido gasto HOJE — linear por dia, contando o dia corrente inteiro (nunca adiantado: no 1º dia, 1/n do crédito)."""
    cfg = _ciclo_cfg()
    if cfg is None:
        return None
    dia, usd = cfg
    agora = agora or datetime.now()
    ini = agora.replace(day=dia, hour=0, minute=0, second=0, microsecond=0)
    if agora < ini:
        ini = (ini.replace(day=1) - timedelta(days=1)).replace(day=dia)
    fim = (ini.replace(day=1) + timedelta(days=32)).replace(day=dia)
    n_dias = (fim - ini).days
    dia_corrente = min(n_dias, (agora - ini).days + 1)
    return {"inicio": ini.date().isoformat(), "fim": fim.date().isoformat(), "usd": usd, "dias": n_dias,
            "dia": dia_corrente, "liberado_usd": round(usd * dia_corrente / n_dias, 2)}


def _base_ciclo(d: dict, c: dict) -> float:
    """Gasto acumulado no início do ciclo (gravado na 1ª reserva do ciclo — o livro-caixa é cumulativo)."""
    bases = d.setdefault("ciclos", {})
    if c["inicio"] not in bases:
        bases[c["inicio"]] = round(d["total_usd"] + d["reservado_usd"], 6)
    return float(bases[c["inicio"]])


def _avulso_usd() -> float:
    """Liberação AVULSA (fora do ritmo diário) do crédito do plano — `JFN_API_AVULSO_USD` no .env da chave.
    Dono, 20/11/2026: "pode usar 50 dólares dos créditos da claude ultra" para não esgotar a cota da assinatura."""
    bruto = os.environ.get("JFN_API_AVULSO_USD") or _ler_env().get("JFN_API_AVULSO_USD") or "0"
    try:
        return max(0.0, float(bruto))
    except ValueError:
        return 0.0


def limite_efetivo(d: dict | None = None) -> float:
    """Teto operante em US$ acumulados no livro-caixa. Com ciclo configurado: base do ciclo + o liberado até hoje
    (ritmo diário); sem ciclo: teto fixo − margem."""
    c = ciclo()
    if c is None:
        return max(0.0, teto_usd() - MARGEM_USD)
    d = d if d is not None else ler_gasto()
    base = float((d.get("ciclos") or {}).get(c["inicio"], d["total_usd"] + d["reservado_usd"]))
    return round(base + c["liberado_usd"] + _avulso_usd(), 6)


def _escala_baldes(d: dict) -> float:
    """Baldes foram calibrados para US$ 100 no total; com o crédito do ciclo, escalam na mesma proporção."""
    c = ciclo()
    if c is None:
        return 1.0
    calibrados = sum(v for k, v in BALDES_USD.items() if k not in _BALDES_COM_AUTORIZACAO)
    return max(1.0, (_base_ciclo(d, c) + c["usd"] + _avulso_usd()) / calibrados)


def disponivel() -> bool:
    if os.environ.get("JFN_CLAUDE_API", "1").strip().lower() in ("0", "false", "off", "no"):
        return False
    return _chave() is not None


# ── livro-caixa ───────────────────────────────────────────────────────────────────────────────────────
def _gasto_arq() -> Path:
    return arq.dados() / "claude_api_gasto.json"


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _vazio() -> dict:
    return {"total_usd": 0.0, "reservado_usd": 0.0, "chamadas": 0, "recusadas_teto": 0, "por_tarefa": {},
            "por_balde": {}, "por_modelo": {}, "lotes": {}, "pausadas": {}, "ultima": None, "ultimo_erro": None,
            "desde": _agora()}


def ler_gasto() -> dict:
    d = arq.ler_json(_gasto_arq())
    return {**_vazio(), **d} if d else _vazio()


def _mutar(fn):
    return arq.mutar_json(_gasto_arq(), fn, espera=15.0, ler=lambda _c: ler_gasto())


def _b(d: dict, nome: str) -> dict:
    return d["por_balde"].setdefault(nome, {"usd": 0.0, "reservado": 0.0, "itens": 0, "restantes": None})


def _precos(modelo: str, tokens_entrada: int = 0) -> tuple[float, float]:
    if modelo == MODELO_BARATO and tokens_entrada > 100_000:
        return _HAIKU_LONGO
    return PRECOS.get(modelo, max(PRECOS.values()))     # desconhecido = o mais caro: nunca subestimar


def _uso(usage, k: str) -> int:
    v = usage.get(k) if isinstance(usage, dict) else getattr(usage, k, None)
    return int(v or 0)


def custo(modelo: str, usage, *, lote: bool = False) -> float:
    """US$ de uma resposta, de `response.usage` (objeto do SDK ou dict)."""
    ent, sai = _uso(usage, "input_tokens"), _uso(usage, "output_tokens")
    lido, escrito = _uso(usage, "cache_read_input_tokens"), _uso(usage, "cache_creation_input_tokens")
    cc = usage.get("cache_creation") if isinstance(usage, dict) else getattr(usage, "cache_creation", None)
    escrito_1h = min(escrito, _uso(cc, "ephemeral_1h_input_tokens")) if cc is not None else 0
    pin, pout = _precos(modelo, ent + lido + escrito)
    usd = (ent * pin + sai * pout + lido * pin * _LEITURA_CACHE + (escrito - escrito_1h) * pin * _ESCRITA_CACHE
           + escrito_1h * pin * _ESCRITA_CACHE_1H) / 1e6
    return usd * (DESCONTO_LOTE if lote else 1.0)


def estimativa(modelo: str, tokens_entrada: int, max_tokens: int, *, lote: bool = False) -> float:
    pin, pout = _precos(modelo, tokens_entrada)
    # entrada estimada como escrita de cache (1,25×): o pior caso da primeira chamada. No lote só a parte fixa (sistema)
    # leva o cache de 1 h (2×) — pequena perto dos documentos; tudo a 1,25× já fica acima do real
    return (tokens_entrada * pin * _ESCRITA_CACHE + max_tokens * pout) / 1e6 * (DESCONTO_LOTE if lote else 1.0)


# ── Trava GLOBAL do crédito do mês (dono 17/12/2026: «nunca gasta mais que o disponivel mensalmente na assinatura
# claude»). O livro-caixa acima é POR NÓ e o teto de cada nó (ciclo + avulso) não enxerga os outros: em 17/12 a VM-2
# gastou US$ 188 e a soma do ciclo chegou a ~US$ 213 do crédito de US$ 200. Aqui cada nó publica no PG o seu gasto do
# ciclo (gasto + reservado) e nenhuma reserva passa se a SOMA de todos os nós + a estimativa passar do crédito.
# Soma ilegível (PG fora, sem DSN) ⇒ recusa: na dúvida, nada sai.
CREDITO_MENSAL_PADRAO = 200.0
DDL_CICLO_NOS = ("CREATE TABLE IF NOT EXISTS claude_api_ciclo_nos (no text NOT NULL, ciclo text NOT NULL, "
                 "usd double precision NOT NULL, em timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (no, ciclo))")


def credito_mensal_usd() -> float:
    """Crédito de API do mês na assinatura do dono (`JFN_API_CREDITO_MENSAL_USD`, padrão US$ 200).
    `valor@AAAA-MM-DD` vale só no ciclo que começa nessa data (calibração pelo saldo lido no Console); noutro ciclo,
    o padrão — a calibração expira sozinha na virada."""
    bruto = os.environ.get("JFN_API_CREDITO_MENSAL_USD") or _ler_env().get("JFN_API_CREDITO_MENSAL_USD") or ""
    bruto, _, so_no_ciclo = bruto.partition("@")
    if so_no_ciclo and so_no_ciclo.strip() != _chave_ciclo():
        return CREDITO_MENSAL_PADRAO
    try:
        return max(0.0, float(bruto)) if bruto else CREDITO_MENSAL_PADRAO
    except ValueError:
        return 0.0                                     # valor ilegível: nada sai


NO_DA_MAQUINA = {"jfn-core": "vm1", "JFN-Agent-2": "vm2", "jfn-vm3": "vm3", "Jorge": "itcampo"}


def _no() -> str:
    """Nome do nó no razão global. 18/12/2026: um shell sem `JFN_NO` na VM-1 gravou como `jfn-core` o MESMO razão que
    o supervisor grava como `vm1` — contado duas vezes, a soma passou do crédito e a trava recusou tudo."""
    import socket
    if os.environ.get("JFN_NO"):
        return os.environ["JFN_NO"]
    h = socket.gethostname()
    return NO_DA_MAQUINA.get(h, h)


def _chave_ciclo() -> str:
    c = ciclo()
    return c["inicio"] if c is not None else datetime.now().strftime("%Y-%m")


def _gasto_do_ciclo(d: dict) -> float:
    c = ciclo()
    base = _base_ciclo(d, c) if c is not None else 0.0
    return max(0.0, d["total_usd"] + d["reservado_usd"] - base)


def _erro_pg() -> type:
    try:
        import psycopg
        return psycopg.Error
    except ImportError:
        return OSError


def _soma_global(no: str, ciclo_id: str, meu_usd: float) -> float | None:
    """Publica o gasto deste nó no ciclo e devolve a soma de TODOS os nós. None = ilegível."""
    try:
        from compliance_agent.fluxo.fila import conectar
        con = conectar()
        try:
            con.execute(DDL_CICLO_NOS)
            con.execute("INSERT INTO claude_api_ciclo_nos(no, ciclo, usd) VALUES (%s, %s, %s) ON CONFLICT (no, ciclo) "
                        "DO UPDATE SET usd = EXCLUDED.usd, em = now()", (no, ciclo_id, round(meu_usd, 6)))
            r = con.execute("SELECT COALESCE(SUM(usd), 0) FROM claude_api_ciclo_nos WHERE ciclo = %s",
                            (ciclo_id,)).fetchone()
        finally:
            con.close()
        return float(r[0])
    except (OSError, RuntimeError, ValueError, TypeError, ImportError, _erro_pg()) as e:   # «não sei quanto já foi»: recusa
        logger.warning("claude_api: soma global do ciclo ilegível (%s)", type(e).__name__)
        return None


def publicar_ciclo() -> float | None:
    """Publica o gasto deste nó no ciclo (CLI `publicar`) — semeia a soma global sem gastar nada."""
    return _soma_global(_no(), _chave_ciclo(), _gasto_do_ciclo(ler_gasto()))


def _recusa_global(d: dict, est: float) -> str | None:
    soma = _soma_global(_no(), _chave_ciclo(), _gasto_do_ciclo(d))
    if soma is None:
        return "API: gasto do ciclo nos outros nós ilegível — sem a soma de todos, nada sai (dono 17/12)"
    credito = credito_mensal_usd()
    if soma + est > credito - MARGEM_USD:
        return (f"API: crédito do mês — US$ {soma:.2f} gastos/em curso somando todos os nós + US$ {est:.4f} passam de "
                f"US$ {credito:.2f} − margem US$ {MARGEM_USD:.2f} (dono 17/12: nunca gastar mais que o disponível)")
    return None


def _reservar(tarefa: str, est: float) -> str | None:
    """Reserva `est` no total e no balde, sob trava. Devolve o motivo da recusa, ou None se reservou."""
    nome = balde(tarefa)

    def f(d):
        b = _b(d, nome)
        if nome in d["pausadas"]:
            return f"API: tarefa {nome} PAUSADA ({d['pausadas'][nome].get('motivo', '?')})"
        if nome == "reserva" and os.environ.get("JFN_API_RESERVA_LIBERADA") != "1":
            return f"API: '{tarefa}' cairia na reserva, que só se usa com liberação (JFN_API_RESERVA_LIBERADA=1)"
        c = ciclo()
        if c is not None:
            _base_ciclo(d, c)
        lim = limite_efetivo(d)
        if (glob := _recusa_global(d, est)):
            d["recusadas_teto"] += 1
            return glob
        if d["total_usd"] + d["reservado_usd"] + est > lim:
            d["recusadas_teto"] += 1
            if c is not None:
                return (f"API: ritmo do crédito — dia {c['dia']}/{c['dias']} do ciclo {c['inicio']}→{c['fim']} libera "
                        f"US$ {c['liberado_usd']:.2f} de US$ {c['usd']:.2f}; gasto no ciclo "
                        f"US$ {d['total_usd'] + d['reservado_usd'] - _base_ciclo(d, c):.2f}")
            return (f"API: teto total — US$ {d['total_usd']:.2f} gastos + US$ {d['reservado_usd']:.2f} em curso + "
                    f"US$ {est:.4f} passam de US$ {lim:.2f} (teto {teto_usd():.0f} − margem)")
        teto_b = BALDES_USD.get(nome, 0.0) * _escala_baldes(d)
        if b["usd"] + b["reservado"] + est > teto_b:
            d["recusadas_teto"] += 1
            return f"API: teto do balde {nome} (US$ {teto_b:.2f}) — gasto US$ {b['usd']:.2f}"
        d["reservado_usd"] = round(d["reservado_usd"] + est, 6)
        b["reservado"] = round(b["reservado"] + est, 6)
        return None
    return _mutar(f)


def _liquidar(tarefa: str, modelo: str, est: float, usd: float, usage=None, *, erro: str = "", itens: int = 0) -> None:
    nome = balde(tarefa)

    def f(d):
        b = _b(d, nome)
        d["reservado_usd"] = round(max(0.0, d["reservado_usd"] - est), 6)
        b["reservado"] = round(max(0.0, b["reservado"] - est), 6)
        d["total_usd"] = round(d["total_usd"] + usd, 6)
        b["usd"] = round(b["usd"] + usd, 6)
        b["itens"] += itens
        t = d["por_tarefa"].setdefault(tarefa, {"usd": 0.0, "chamadas": 0, "erros": 0})
        m = d["por_modelo"].setdefault(modelo, {"usd": 0.0, "chamadas": 0, "entrada": 0, "saida": 0, "cache_lido": 0})
        t["usd"] = round(t["usd"] + usd, 6)
        m["usd"] = round(m["usd"] + usd, 6)
        if erro:
            t["erros"] += 1
            d["ultimo_erro"] = {"em": _agora(), "tarefa": tarefa, "motivo": erro[:200]}
            return
        d["chamadas"] += 1
        t["chamadas"] += 1
        m["chamadas"] += 1
        if usage is not None:
            m["entrada"] += _uso(usage, "input_tokens") + _uso(usage, "cache_creation_input_tokens")
            m["cache_lido"] += _uso(usage, "cache_read_input_tokens")
            m["saida"] += _uso(usage, "output_tokens")
        d["ultima"] = {"em": _agora(), "tarefa": tarefa, "modelo": modelo, "usd": round(usd, 6)}
    d = _mutar(f)
    if isinstance(d, dict):
        _soma_global(_no(), _chave_ciclo(), _gasto_do_ciclo(d))     # o custo real entra na soma de todos já


def pausar(tarefa: str, motivo: str) -> None:
    _mutar(lambda d: d["pausadas"].__setitem__(balde(tarefa), {"em": _agora(), "motivo": motivo[:200]}))


def despausar(tarefa: str) -> None:
    _mutar(lambda d: d["pausadas"].pop(balde(tarefa), None))


def registrar_restantes(tarefa: str, restantes: int) -> None:
    """Itens que faltam na tarefa — alimenta a PROJEÇÃO do painel (custo real por item × restantes)."""
    _mutar(lambda d: _b(d, balde(tarefa)).__setitem__("restantes", int(restantes)))


# ── memória: mesma entrada não se paga duas vezes ──────────────────────────────────────────────────────
def _memo_con() -> sqlite3.Connection:
    con = sqlite3.connect(arq.dados() / "claude_api_memo.db", timeout=15)
    con.execute("CREATE TABLE IF NOT EXISTS memo(chave TEXT PRIMARY KEY, modelo TEXT, texto TEXT, em TEXT)")
    return con


def chave_memo(modelo: str, sistema: str, prompt: str, formato=None) -> str:
    bruto = json.dumps([modelo, sistema, prompt, formato], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def _memo_ler(chave: str) -> str | None:
    try:
        con = _memo_con()
        try:
            r = con.execute("SELECT texto FROM memo WHERE chave=?", (chave,)).fetchone()
        finally:
            con.close()
        return r[0] if r else None
    except sqlite3.Error:
        return None


def _memo_gravar(chave: str, modelo: str, texto: str) -> None:
    try:
        con = _memo_con()
        try:
            con.execute("INSERT OR REPLACE INTO memo VALUES(?,?,?,?)", (chave, modelo, texto, _agora()))
            con.commit()
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.debug("claude_api: memória não gravada (%s)", type(e).__name__)


# ── cliente e parâmetros ──────────────────────────────────────────────────────────────────────────────
def _cliente(timeout: float):
    import anthropic
    return anthropic.Anthropic(api_key=_chave(), max_retries=2, timeout=timeout)


def _texto(resp) -> str:
    return "".join(getattr(b, "text", "") or "" for b in (resp.content or []) if getattr(b, "type", "") == "text")


def parametros(modelo: str, sistema: str, prompt: str, max_tokens: int, effort: str, formato: dict | None = None,
               ttl: str | None = None) -> dict:
    """Parte FIXA (sistema) com marca de cache; item variável no fim; JSON estruturado quando há `formato`."""
    oc = {"effort": effort}
    if formato:
        oc["format"] = {"type": "json_schema", "schema": formato}
    p = {"model": modelo, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}],
         "output_config": oc}
    if sistema:
        cc = {"type": "ephemeral", **({"ttl": ttl} if ttl else {})}
        p["system"] = [{"type": "text", "text": sistema, "cache_control": cc}]
    return p


def _falhas():
    try:
        import anthropic
        return (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, anthropic.APIError)
    except ImportError:
        return (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError)


def _sem_autorizacao(tarefa: str) -> str | None:
    """Regra do dono (24/11/2026): crédito pago só com autorização explícita dele (`llm/autorizacao_paga`, id em
    `JFN_LLM_AUTORIZACAO_PAGA`). O caminho do gateway chega aqui com `cliente` (o gateway já conferiu)."""
    from compliance_agent.llm import autorizacao_paga as AP
    return AP.motivo_recusa(AP.id_do_ambiente(), tarefa=tarefa, provedor="api_anthropic")


SO_LOTE_MOTIVO = "API: só pela Batch API (dono 18/12/2026: «use somente batch na api») — chamada síncrona recusada"


def so_lote() -> bool:
    """Regra do dono (18/12/2026): a API paga só pela Batch API (metade do preço). Ligada por padrão; `JFN_API_SO_LOTE=0`
    (interruptor `api_so_lote`) devolve as chamadas síncronas — só com nova ordem dele."""
    v = os.environ.get("JFN_API_SO_LOTE") or _ler_env().get("JFN_API_SO_LOTE") or "1"
    return v.strip() != "0"


def pensar_api(tarefa: str, prompt: str, *, sistema: str = "", modelo: str | None = None, max_tokens: int | None = None,
               effort: str = "medium", formato: dict | None = None, timeout: float = 180.0, cliente=None):
    """Chamada SÍNCRONA (alguém espera a resposta), dentro do teto. `(texto, modelo, usd)` ou `None` com motivo
    em `ultimo_motivo`. Nunca levanta. Para volume, use `enviar_lote`."""
    global ultimo_motivo
    ultimo_motivo = ""
    modelo = _sem_opus(modelo or modelo_para(tarefa))
    max_tokens = max_tokens or MAX_TOKENS_TAREFA.get(tarefa, 4000)
    if cliente is None and arq.sob_pytest():
        ultimo_motivo = "API: sob pytest sem cliente dublê"
        return None
    if cliente is None and not disponivel():
        ultimo_motivo = "API: sem chave (ou JFN_CLAUDE_API=0)"
        return None
    if cliente is None and (recusa := _sem_autorizacao(tarefa)):
        ultimo_motivo = recusa
        return None
    memo = chave_memo(modelo, sistema, prompt, formato)
    if (ja := _memo_ler(memo)) is not None:
        return ja, modelo, 0.0
    if so_lote():
        ultimo_motivo = SO_LOTE_MOTIVO
        return None
    falhas = _falhas()
    est, reservou = 0.0, False
    try:
        cli = cliente or _cliente(timeout)
        params = parametros(modelo, sistema, prompt, max_tokens, effort, formato)
        contagem = cli.messages.count_tokens(**{k: v for k, v in params.items() if k != "max_tokens"})
        est = estimativa(modelo, int(contagem.input_tokens), max_tokens)
        recusa = _reservar(tarefa, est)
        if recusa:
            ultimo_motivo = recusa
            return None
        reservou = True
        if modelo in _COM_FALLBACK:
            resp = cli.beta.messages.create(**params, betas=[_BETA_FALLBACK], fallbacks="default")
        else:
            resp = cli.messages.create(**params)
        quem = getattr(resp, "model", None) or modelo
        usd = max(custo(modelo, resp.usage), custo(quem, resp.usage))  # fallback do servidor: o mais caro
        if resp.stop_reason == "refusal":
            cat = getattr(getattr(resp, "stop_details", None), "category", None)
            _liquidar(tarefa, modelo, est, usd, erro=f"recusa ({cat or 'sem categoria'})")
            ultimo_motivo = f"API: recusa do modelo ({cat or 'sem categoria'})"
            return None
        texto = _texto(resp)
        if resp.stop_reason == "max_tokens" or not texto.strip():
            _liquidar(tarefa, modelo, est, usd, erro=f"resposta inválida ({resp.stop_reason})")
            ultimo_motivo = f"API: resposta {'cortada no max_tokens' if resp.stop_reason == 'max_tokens' else 'vazia'}"
            return None
        _liquidar(tarefa, quem, est, usd, resp.usage, itens=1)
        _memo_gravar(memo, quem, texto)
        return texto, quem, usd
    except falhas as e:
        if reservou:
            _liquidar(tarefa, modelo, est, 0.0, erro=type(e).__name__)
        ultimo_motivo = f"API: falhou ({type(e).__name__})"     # nunca a mensagem: pode ecoar cabeçalho/chave
        logger.warning("claude_api: %s", ultimo_motivo)
        return None


def ler_imagem(tarefa: str, img: bytes, prompt: str, *, max_tokens: int = 200, modelo: str = MODELO_BARATO,
               timeout: float = 60.0, cliente=None):
    """Leitura SÍNCRONA de uma imagem pequena (recorte de linha do E6) pelo Haiku com visão. `(texto, modelo, usd)`
    ou `None` com motivo em `ultimo_motivo`; nunca levanta. Mesmo teto, balde e autorização de `pensar_api`.
    17/12/2026: sem o Surya na GPU, a 3ª leitura ia aos provedores grátis de visão e o E6 passou de ~1,5 min a
    20–38 min por documento; o recorte é ~200 tokens de imagem (US$ 0,00003 no Haiku)."""
    global ultimo_motivo
    import base64
    ultimo_motivo = ""
    if cliente is None and arq.sob_pytest():
        ultimo_motivo = "API: sob pytest sem cliente dublê"
        return None
    if cliente is None and not disponivel():
        ultimo_motivo = "API: sem chave (ou JFN_CLAUDE_API=0)"
        return None
    if cliente is None and (recusa := _sem_autorizacao(tarefa)):
        ultimo_motivo = recusa
        return None
    if so_lote():
        ultimo_motivo = SO_LOTE_MOTIVO
        return None
    mime = "image/png" if img[:4] == b"\x89PNG" else "image/jpeg"
    est = estimativa(modelo, 1600, max_tokens)           # teto de uma imagem de até ~1,1 Mpx + o pedido
    recusa = _reservar(tarefa, est)
    if recusa:
        ultimo_motivo = recusa
        return None
    try:
        cli = cliente or _cliente(timeout)
        conteudo = [{"type": "image", "source": {"type": "base64", "media_type": mime,
                                                  "data": base64.b64encode(img).decode()}},
                    {"type": "text", "text": prompt}]
        resp = cli.messages.create(model=modelo, max_tokens=max_tokens, output_config={"effort": "low"},
                                   messages=[{"role": "user", "content": conteudo}])
        usd = custo(modelo, resp.usage)
        texto = _texto(resp)
        if resp.stop_reason in ("refusal", "max_tokens") or not texto.strip():
            _liquidar(tarefa, modelo, est, usd, erro=f"resposta inválida ({resp.stop_reason})")
            ultimo_motivo = f"API: resposta inválida ({resp.stop_reason})"
            return None
        _liquidar(tarefa, modelo, est, usd, resp.usage, itens=1)
        return texto, getattr(resp, "model", None) or modelo, usd
    except _falhas() as e:
        _liquidar(tarefa, modelo, est, 0.0, erro=type(e).__name__)
        ultimo_motivo = f"API: falhou ({type(e).__name__})"
        return None


# ── Batch API (50%) — o padrão para volume ───────────────────────────────────────────────────────────
def _tokens_aprox(texto: str) -> int:
    # CONSERVADOR sem gastar count_tokens por item: ~2,5 caracteres/token (português fica perto de 3,5–4)
    return math.ceil(len(texto or "") / 2.5) + 50


def enviar_lote(tarefa: str, itens: list[tuple[str, str]], *, sistema: str = "", modelo: str | None = None,
                max_tokens: int = 2000, effort: str = "low", formato: dict | None = None, n_decisoes: int | None = None,
                cliente=None) -> str | None:
    """Envia `itens` [(custom_id, prompt)] como UM lote (cada prompt pode carregar várias decisões; informe o
    total em `n_decisoes` para a projeção). Reserva o custo estimado do lote todo. Devolve o id ou None."""
    global ultimo_motivo
    ultimo_motivo = ""
    modelo = _sem_opus(modelo or modelo_para(tarefa))
    if not itens:
        return None
    if cliente is None and (arq.sob_pytest() or not disponivel()):
        ultimo_motivo = "API: indisponível para lote"
        return None
    if cliente is None and (recusa := _sem_autorizacao(tarefa)):
        ultimo_motivo = recusa
        return None
    est = sum(estimativa(modelo, _tokens_aprox(sistema) + _tokens_aprox(p), max_tokens, lote=True) for _, p in itens)
    recusa = _reservar(tarefa, est)
    if recusa:
        ultimo_motivo = recusa
        return None
    try:
        cli = cliente or _cliente(300.0)
        lote = cli.messages.batches.create(requests=[
            {"custom_id": cid, "params": parametros(modelo, sistema, p, max_tokens, effort, formato, ttl=TTL_LOTE)}
            for cid, p in itens])
    except _falhas() as e:
        _liquidar(tarefa, modelo, est, 0.0, erro=f"lote não enviado ({type(e).__name__})")
        ultimo_motivo = f"API: lote não enviado ({type(e).__name__})"
        return None
    _mutar(lambda d: d["lotes"].__setitem__(lote.id, {
        "tarefa": tarefa, "modelo": modelo, "reservado": est, "n": len(itens),
        "decisoes": n_decisoes or len(itens), "em": _agora()}))
    return lote.id


def colher_lote(lote_id: str, *, cliente=None) -> dict | None:
    """Lote terminado: {custom_id: texto|None} (recusa, corte e erro = None), custo real lançado, reserva
    liberada. Em curso ou desconhecido: None.

    IDEMPOTENTE: o resultado é guardado em `data/claude_api_lotes/<id>.json` ANTES de liquidar; colher de
    novo um lote já liquidado devolve o guardado sem cobrar outra vez (a colheita do chamador pode morrer no
    meio — o cron a mata em 900 s — e precisa retomar os grupos que faltaram)."""
    guardado = arq.dados() / "claude_api_lotes" / f"{lote_id}.json"
    info = ler_gasto()["lotes"].get(lote_id)
    if not info:
        return json.loads(guardado.read_text(encoding="utf-8")) if guardado.is_file() else None
    cli = cliente or _cliente(300.0)
    if cli.messages.batches.retrieve(lote_id).processing_status != "ended":
        return None
    saida, usd = {}, 0.0
    soma = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    for r in cli.messages.batches.results(lote_id):
        if r.result.type != "succeeded":
            saida[r.custom_id] = None
            continue
        msg = r.result.message
        usd += custo(info["modelo"], msg.usage, lote=True)
        for k in soma:
            soma[k] += _uso(msg.usage, k)
        texto = _texto(msg)
        saida[r.custom_id] = texto if (msg.stop_reason not in ("refusal", "max_tokens") and texto.strip()) else None
    guardado.parent.mkdir(parents=True, exist_ok=True)
    guardado.write_text(json.dumps(saida, ensure_ascii=False), encoding="utf-8")
    _liquidar(info["tarefa"], info["modelo"], info["reservado"], usd, soma, itens=int(info.get("decisoes") or 0))
    _mutar(lambda d: d["lotes"].pop(lote_id, None))
    return saida


def lotes_em_curso() -> dict:
    return dict(ler_gasto()["lotes"])


# ── painel ────────────────────────────────────────────────────────────────────────────────────────────
def painel() -> dict:
    """Gasto acumulado, o que resta, por balde com projeção (custo real por item × itens restantes)."""
    d = ler_gasto()
    baldes = {}
    for nome, teto in BALDES_USD.items():
        b = d["por_balde"].get(nome) or {"usd": 0.0, "reservado": 0.0, "itens": 0, "restantes": None}
        por_item = (b["usd"] / b["itens"]) if b.get("itens") else None
        proj = round(b["usd"] + por_item * b["restantes"], 2) if (por_item is not None and b.get("restantes") is not None) else None
        baldes[nome] = {"teto_usd": teto, "gasto_usd": round(b["usd"], 6), "reservado_usd": round(b["reservado"], 6),
                        "itens": b.get("itens", 0), "usd_por_item": round(por_item, 6) if por_item is not None else None,
                        "restantes": b.get("restantes"), "projecao_total_usd": proj,
                        "projecao_cabe": (proj <= teto) if proj is not None else None,
                        "pausada": d["pausadas"].get(nome)}
    cache = {m: {"cache_lido": v.get("cache_lido", 0), "entrada": v.get("entrada", 0)} for m, v in d["por_modelo"].items()}
    return {"disponivel": disponivel(), "teto_usd": teto_usd(), "limite_efetivo_usd": limite_efetivo(d),
            "ciclo": ciclo(),
            "gasto_usd": round(d["total_usd"], 6), "reservado_usd": round(d["reservado_usd"], 6),
            "resta_usd": round(max(0.0, limite_efetivo(d) - d["total_usd"] - d["reservado_usd"]), 6),
            "chamadas": d["chamadas"], "recusadas_teto": d["recusadas_teto"], "baldes": baldes,
            "por_tarefa": d["por_tarefa"], "por_modelo": d["por_modelo"], "cache": cache,
            "lotes_em_curso": len(d["lotes"]), "ultima": d["ultima"], "ultimo_erro": d["ultimo_erro"],
            "desde": d.get("desde"), "atualizado": time.strftime("%Y-%m-%dT%H:%M:%S")}
