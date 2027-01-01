# -*- coding: utf-8 -*-
"""E8 `fatos` — fatos do processo com CITAÇÃO LITERAL CONFERIDA (plano mestre v2 §3.2 E8, §6 "E8 destravado"; O6.3).

Entrada: o texto do processo mudou (`fatos:<processo>`). Saída e efeito: fatos com citação literal conferida —
documento, versão (sha256 do texto), página, offset — e a COBERTURA do processo, com `pecas_nao_lidas[]` e o motivo de
cada peça. Absorve `leitura_integral` (reaproveitado, não reescrito) e, depois, `sei_ficha`.

O que vem do `leitura_integral` (sem mudar nada lá):
  · a PORTA (`portao`: captura declarada completa, sem documento faltando, OCR confirmado) e o FATIADOR (`fatiar`: 100%
    do texto na ordem da árvore, documento grande dividido por parágrafo com sobreposição, tabela lida por CÓDIGO,
    OCR pendente e documento já lido FORA — tudo declarado na cobertura);
  · o prompt `SISTEMA` e a sua versão (`VERSAO_PROMPT` = li-2): mesmo prompt ⇒ documento que o piloto já leu com o
    mesmo modelo NÃO é relido (`docs_lidos`, pelo sha do documento);
  · a conferência do VALOR dentro da citação (`verificar`, inclusive data por extenso).

O que o E8 acrescenta:
  1. FATIAS de 8–16k tokens: `ALVO_CHARS` = 26.000 caracteres. A estimativa da casa é 2,5 car./token (`claude_api.
     _tokens_aprox` ⇒ ~10,4k) e o real medido ficou até 1,5× acima (`leitura_integral.FATOR_REAL` ⇒ ~15,6k): as duas
     pontas dentro da faixa — abaixo de ~32k o recall não despenca (NoLiMa/ICML 2025);
  2. MÁSCARA antes do envio (`dominio/mascara`, modo estrito do gateway) e recusa se sobrar CPF com DV válido;
  3. ÂNCORA: a citação do modelo é procurada no texto ORIGINAL do documento citado (espaços flexíveis, nada mais) e
     o que se grava é `texto[inicio:fim]` — substring exata por construção, com `doc_sha`, `pagina` (1 + quebras de
     página `\\f` antes do início; documento sem `\\f` é uma página só) e `inicio`/`fim`. Citação que não ancora, que
     cita documento fora da fatia ou cujo valor não está nela ⇒ `INDETERMINADO_FALHA_CITACAO` (gravada com o motivo,
     nunca vira número);
  4. `_MIN_CITACAO` do E8 (medido em 24/11/2026 sobre os 124.381 fatos aceitos do piloto, relatório
     ~/vault/refatoracao/o63-e8.md §3): citação aceita só com ≥ 25 caracteres (normalizados) OU com um número exato
     (≥ 2 dígitos); a curta com número grava também ±40 caracteres de contexto do documento. A régua global
     `llm/verificacao._MIN_CITACAO = 8` NÃO muda (tem outros consumidores, não medidos);
  5. IDEMPOTÊNCIA pela chave (processo, sha do texto, prompt_version, modelo): fatia = sha256(processo|sha da fatia
     mascarada|prompt|modelo) — reexecução apaga e regrava só aquela chave; processo = sha256(processo|sha do texto
     elegível|prompt|modelo) — mesma chave já concluída ⇒ nada é lido de novo. "Texto elegível" exclui as peças que
     esperam (OCR não confirmado, tabela sem leitor): quando uma delas fica pronta a chave muda e SÓ ela é lida;
  6. ORDEM ÚNICA (`ordem`): OB PAGA (régua canônica `dominio.pagamento.ob_paga_sql` = `_ob_paga`) maior antes e cota
     Couto de 50% (OB paga emitida a partir de `governo_couto.INICIO`) por `fluxo.prioridade.ordenar` — nunca a posição
     na árvore (lição "quais 40").

Onde grava (ADR-001 D3): PostgreSQL `jfn_evidencias`, nas tabelas que o piloto já criou (`fatos`, `leituras`,
`docs_lidos`, `tabelas_lidas` — esquema `public`, 133.750 fatos em 24/11/2026), EVOLUÍDAS por
`deploy/vm2/postgres/fatos_001.sql` (só colunas novas; nada renomeado). Nunca escreve no `compliance.db`; a ordem lê a
coleta (SIAFE) em modo só-leitura imutável (snapshot da parada de obras).

LLM: o leitor é injetável. Padrão = ASSINATURA pelo gateway (`adaptadores/llm/gateway.chamar`, camada 2 só, com trace)
e só se o ritmo deixar: `fluxo.ritmo.motivo` (medição no PG, porta fechada sem ela) e `contingencia.motivo_bloqueio`;
ritmo "contido" ⇒ não chama (`SemCota`, o job volta com backoff; as fatias feitas ficam). O BATCH Haiku (`lote
enviar|colher`) imprime a estimativa ANTES (preço oficial de `config/llm_precos.yaml`), recusa acima do teto pedido,
confere o teto mensal do gateway (US$ 100, corte a 85%) e passa pelo livro-caixa do `claude_api` (baldes, teto do ciclo).

Efeito conferido (`efeito`, outro processo): a leitura do processo está no PG com a chave declarada, os fatos das
fatias declaradas foram recontados = declarados, e uma amostra de até 20 fatos VERIFICADOS foi reaberta no ACERVO:
sha256 do documento = `doc_sha` e `texto[inicio:fim]` = `citacao`.

CLI:
    python -m compliance_agent.aplicacao.estagios.fatos schema aplicar|verificar
    python -m compliance_agent.aplicacao.estagios.fatos ordem [--limite N] [--fonte <compliance.db só-leitura>]
    python -m compliance_agent.aplicacao.estagios.fatos projetar [--fonte …] [--saida arq.json]    # não gasta
    python -m compliance_agent.aplicacao.estagios.fatos ler --processo 020001/000354/2025           # assinatura
    python -m compliance_agent.aplicacao.estagios.fatos lote enviar --processos arq.txt --teto-usd 2 [--enviar]
    python -m compliance_agent.aplicacao.estagios.fatos lote colher
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import unicodedata
from collections import Counter
from collections.abc import Set
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable

from compliance_agent import evidencias as EV
from compliance_agent import leitura_integral as LI
from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente, Estagio
from compliance_agent.dominio import mascara as M
from compliance_agent.fluxo.fila import Adiado, Resultado
from compliance_agent.llm.verificacao import _normal
from compliance_agent.fluxo import fonte_coleta
from compliance_agent.sei import numero_coberto as NC

VERSAO = "e8-1"                                  # lógica do estágio (âncora, régua da citação, chaves)
PROMPT_VERSION = LI.VERSAO_PROMPT                # li-2: o MESMO prompt do piloto (`LI.SISTEMA`)
SISTEMA = LI.SISTEMA
# 13/12/2026: saída COMPACTA (interruptor `e8_formato_compacto`) — só a instrução de formato muda: fatos agrupados por
# documento, cada um em lista de 4. Bancada Haiku 10 fatias × 2 tiragens: resposta −18,6% (111,8k × 137,2k car.),
# verificados 780 × 571; o que um formato achou e o outro não ficou dentro do ruído entre duas tiragens do mesmo.
ENV_FORMATO_COMPACTO = "JFN_E8_FORMATO_COMPACTO"
SISTEMA_COMPACTO = SISTEMA[:SISTEMA.index("Responda SÓ com JSON")] + """Responda SÓ com JSON, agrupado por documento; \
cada fato é uma lista de 4 posições, nesta ordem:
{"<doc_id>": [["tipo", "valor", "descricao até 20 palavras", "citacao"], ...], "<outro doc_id>": [...]}
Tipos: valor, cnpj, data, ne, ob, nf, contrato, aditivo, quantidade, objeto,
ato, decisao, justificativa, parecer, condicao, ressalva, assinatura."""
MODELO = "claude-haiku-5-5"                      # = claude_api.MODELO_BARATO (conferido no teste)
TAREFA = LI.TAREFA                               # "leitura_integral": política do gateway e balde do claude_api
ESTAGIO_NOME = "fatos"
ALVO_CHARS = 26_000
SOBREPOSICAO = LI.SOBREPOSICAO
MAX_TOKENS_SAIDA = 8000                          # 4000 cortou 11% no piloto li-1
MIN_CITACAO = 25
CONTEXTO_NUMERO = 40
AMOSTRA_EFEITO = 20
VERIFICADO = "VERIFICADO"
FALHA_CITACAO = "INDETERMINADO_FALHA_CITACAO"
FORA_DA_PORTA = "fora_da_porta"
SEM_ACERVO = "sem acervo capturado"         # nem saída do E2–E5 no PG nem manifesto legado (o E11 pede o E2 — 4/12)
SO_RESTRITOS = "sem documento obtenível: todos restritos no SEI"
PARCIAL = "árvore parcial: só os documentos de que temos o código de conferência; o SEI não mostra os outros"
SEM_CAPTURA = "captura não declarada completa"   # árvore no PG, sem aquisição do E3 (o E11 pede o E3 — 4/12)
MOTIVO_JSON_INVALIDO = "resposta do modelo inválida (JSON)"   # peça não lida: a fatia dela é relida na reexecução
ESQUEMA_PADRAO = "public"                        # onde as tabelas do piloto moram (medido 24/11/2026)
ENV_ESQUEMA = "JFN_FATOS_ESQUEMA"
RAIZ = Path(__file__).resolve().parents[3]
SQL_SCHEMA = RAIZ / "deploy" / "vm2" / "postgres" / "fatos_001.sql"
DIR_LOTES = RAIZ / "data" / "leitura_integral" / "e8"      # mapa da máscara: SÓ local (pasta no .gitignore)
FONTE_PARADA = Path.home() / "snapshot-20261124" / "compliance.db"
ENV_FONTE = "JFN_FATOS_FONTE"
_RX_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_RX_NUMERO = re.compile(r"\d(?:[\d.,/\-]*\d)?")


def versao_chave(prompt_version: str = PROMPT_VERSION, modelo: str = MODELO) -> str:
    """`leituras.versao`/`docs_lidos.versao` do E8 = prompt + modelo (a PK antiga é (sha, versao): o modelo entra no
    texto da versão, sem trocar a chave primária)."""
    return f"{prompt_version}|{modelo}"


def versoes_lidas(prompt_version: str = PROMPT_VERSION, modelo: str = MODELO) -> list[str]:
    """Versões de `docs_lidos` que valem como "este documento já foi lido com este prompt e este modelo". O piloto
    gravou 'li-2' sem o modelo; medido em 24/11/2026: os 133.750 fatos do piloto têm `motor = claude-haiku-5-5` (todos
    os lotes colhidos) — então 'li-2' ≡ 'li-2|claude-haiku-5-5'."""
    v = [versao_chave(prompt_version, modelo)]
    if prompt_version == "li-2" and modelo == "claude-haiku-5-5":
        v.append("li-2")
    return v


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def chave_fatia(processo: str, texto_mascarado: str, prompt_version: str = PROMPT_VERSION,
                modelo: str = MODELO) -> str:
    return _sha(f"{processo}|{_sha(texto_mascarado)}|{prompt_version}|{modelo}")


def chave_processo(processo: str, texto_sha: str, prompt_version: str = PROMPT_VERSION, modelo: str = MODELO) -> str:
    return _sha(f"{processo}|{texto_sha}|{prompt_version}|{modelo}")


class SemCota(Adiado):         # espera conhecida: volta sem gastar tentativa (fila.adiar)
    """O leitor não pôde ler agora (ritmo/teto/assinatura): o job tenta de novo com backoff; nada foi marcado como lido."""


# ══ 1. citação: régua, âncora e conferência ════════════════════════════════════════════════════════════════════
def citacao_suficiente(trecho: str) -> bool:
    """A régua do E8: ≥ `MIN_CITACAO` caracteres normalizados OU um número exato (token com ≥ 2 dígitos)."""
    c = _normal(trecho)
    if len(c) >= MIN_CITACAO:
        return True
    return any(len(re.sub(r"\D", "", m[0])) >= 2 for m in _RX_NUMERO.finditer(c))


def localizar(citacao: str, texto: str) -> tuple[int, int] | None:
    """(inicio, fim) da 1ª ocorrência da citação no texto, tolerando SÓ a diferença de espaços (quebra de linha,
    tabulação, espaço duplo). Nenhuma outra normalização: caixa, acento e pontuação têm de bater."""
    partes = (citacao or "").split()
    if not partes:
        return None
    m = re.search(r"\s+".join(re.escape(p) for p in partes), texto or "")
    return (m.start(), m.end()) if m else None


def texto_citavel(d: dict) -> str:
    """O texto em que a citação é procurada: o do documento e, no fim, a planilha remontada (as posições do original não
    mudam). O sha do documento segue sendo o do original."""
    return f"{d['texto']}\n{d['planilha']}" if d.get("planilha") else d["texto"]


def pagina_de(texto: str, inicio: int) -> int:
    from compliance_agent.sei.planilha_linhas import pagina_em
    if (p := pagina_em(texto, inicio)) is not None:
        return p
    return texto.count("\f", 0, inicio) + 1


# ── reparo por código do fato certo que a régua recusava (26/12/2026, 20 processos conferidos contra a peça) ──
# O que se grava continua sendo pedaço LITERAL do documento, com o valor dentro: o reparo só acha o lugar.
@lru_cache(maxsize=8)
def _plano(texto: str) -> tuple[str, list[int]]:
    """(só letras sem acento e algarismos, em minúsculas; posição de cada um no texto)."""
    letras, onde = [], []
    for i, c in enumerate(texto):
        for x in (c if c.isascii() else unicodedata.normalize("NFKD", c)).lower():
            if x.isascii() and x.isalnum():
                letras.append(x)
                onde.append(i)
    return "".join(letras), onde


def localizar_tolerante(citacao: str, texto: str) -> tuple[int, int] | None:
    """O modelo tira o acento ou a pontuação ao copiar. Mesmas letras e algarismos, na mesma ordem e num lugar só."""
    alvo = _plano(citacao)[0]
    if len(alvo) < 12:
        return None
    plano, onde = _plano(texto)
    i = plano.find(alvo)
    return None if i < 0 or plano.find(alvo, i + 1) >= 0 else (onde[i], onde[i + len(alvo) - 1] + 1)


_RX_REAIS = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}(?!\d|\s*%)")
_RX_DIA = re.compile(r"(?<![\d/])\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})(?![\d/])")
_RX_SIAFE = re.compile(r"(?<![A-Z\d])20\d{2}(NE|OB|NL|PD|NR|RE)\d{5}(?!\d)")
_RX_CNPJ = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}(?!\d)")
_NUMERO_DO_TIPO = {"valor": _RX_REAIS, "data": _RX_DIA, "ne": _RX_SIAFE, "ob": _RX_SIAFE, "cnpj": _RX_CNPJ}
JANELA_VALOR = 120


def _confere_por_outra_grafia(tipo: str, valor: str, trecho: str) -> bool:
    """O valor está na citação escrito de outro jeito: ano com 2 algarismos (telas do SIAFE) ou por extenso."""
    if tipo == "data" and (m := re.fullmatch(r"\s*(\d{2}/\d{2}/)20(\d{2})\s*", valor)):
        return re.search(rf"(?<![\d/]){m[1]}{m[2]}(?![\d/])", trecho) is not None
    if tipo == "valor" and re.search(r"\b(reais|real|centavos?)\b", trecho, re.I) and (n := _RX_REAIS.search(valor)):
        from compliance_agent.padroes._aditivos_comum import extenso_para_numero
        lido = extenso_para_numero(re.sub(r"^\s*hum\b", "um", trecho.strip(" .()"), flags=re.I))
        return lido is not None and lido == round(float(n[0].replace(".", "").replace(",", ".")), 2)
    return False


def _alargar_ate_o_valor(tipo: str, valor: str, texto: str, ini: int, fim: int) -> tuple[int, int] | None:
    """A citação é o rótulo e o valor está ao lado: o trecho cresce até ele. Só se a citação não traz outro número da
    mesma espécie (seria trocar o que o modelo citou) e o valor aparece uma vez só na vizinhança."""
    rx = _NUMERO_DO_TIPO.get(tipo)
    m = rx.search(valor) if rx else None
    if m is None or rx.search(texto[ini:fim]):
        return None
    a = max(0, ini - JANELA_VALOR)
    vizinhos = list(rx.finditer(texto, a, min(len(texto), fim + JANELA_VALOR)))
    achados = [x for x in vizinhos if x[0] == m[0]]
    if len(achados) != 1:
        return None
    a, b = min(ini, achados[0].start()), max(fim, achados[0].end())
    # outro número da espécie no caminho = coluna de tabela: não há como saber a qual rótulo o valor pertence
    return None if any(a <= x.start() < b and x is not achados[0] for x in vizinhos) else (a, b)


def _completar(tipo: str | None, valor: str, trecho: str) -> tuple[str | None, str]:
    """Valor vazio com UM só número da espécie na citação ganha esse número; e o tipo de número do SIAFE segue o próprio
    número (o prompt só tem `ne` e `ob`: a NL, a PD e a NR vinham como empenho ou como pagamento)."""
    if not valor.strip() and (rx := _NUMERO_DO_TIPO.get(tipo)):
        unicos = {m[0] for m in rx.finditer(trecho)}
        if len(unicos) == 1 and not (tipo == "data" and re.search(r"\d\s*[AP]M\b", trecho)):   # tela em inglês: mês antes do dia
            valor = unicos.pop()
    if tipo in ("ne", "ob") and (m := _RX_SIAFE.fullmatch(valor.strip())):
        tipo = m[1].lower()
    return tipo, valor


def ancorar(fato: dict, docs: dict[str, dict], mapa: dict) -> dict:
    """Fato do modelo → linha de `fatos`. `docs` = {doc_id: documento ORIGINAL (texto, sha)} da fatia; `mapa` = mapa
    da máscara da fatia (a citação volta desmascarada antes de ser procurada no original)."""
    doc_id = str(fato.get("doc_id") or "")
    valor = M.desmascarar(str(fato.get("valor") or ""), mapa)
    citado = M.desmascarar(str(fato.get("citacao") or ""), mapa)
    base = {"doc_id": doc_id or "?", "tipo": fato.get("tipo"), "valor": valor,
            "descricao": M.desmascarar(str(fato.get("descricao") or ""), mapa)[:500], "citacao": citado[:1000],
            "doc_sha": None, "pagina": None, "inicio": None, "fim": None, "contexto": None}

    def falha(motivo: str) -> dict:
        return {**base, "estado": FALHA_CITACAO, "motivo": motivo}

    if not citado.strip():
        return falha("sem citação")
    d = docs.get(doc_id)
    if d is None:                                # PDF com vários arquivos: o modelo dá o nome do arquivo de dentro
        donos = [x for x, y in docs.items() if not doc_id.startswith("sei:") and len(_normal(citado)) >= MIN_CITACAO
                 and localizar(citado, y["texto"])]
        if len(donos) != 1:
            return falha(f"documento {doc_id!r} não está na fatia")
        d = docs[donos[0]]
        base["doc_id"] = donos[0]
    span = localizar(citado, d["texto"]) or localizar_tolerante(citado, d["texto"])
    if span is None:
        return falha("citação não existe no documento")
    ini, fim = span
    trecho = d["texto"][ini:fim]
    if not citacao_suficiente(trecho):
        return falha(f"citação curta (< {MIN_CITACAO} caracteres) sem número exato")
    conf = LI.verificar({"citacao": trecho, "doc_id": "d", "valor": valor, "tipo": fato.get("tipo")}, {"d": trecho})
    if conf["estado"] != VERIFICADO and not _confere_por_outra_grafia(fato.get("tipo"), valor, trecho):
        largo = _alargar_ate_o_valor(fato.get("tipo"), valor, d["texto"], ini, fim)
        if largo is None:
            return falha(conf["motivo"] or "valor não conferido")
        ini, fim = largo
        trecho = d["texto"][ini:fim]
    base["tipo"], base["valor"] = _completar(fato.get("tipo"), valor, trecho)
    if NC.MARCA in str(base["valor"] or ""):
        return falha("valor coberto: número não confirmado no OCR")
    curta = len(_normal(trecho)) < MIN_CITACAO
    return {**base, "citacao": trecho, "doc_sha": d["sha"], "pagina": pagina_de(d["texto"], ini), "inicio": ini,
            "fim": fim, "estado": VERIFICADO, "motivo": None,
            "contexto": d["texto"][max(0, ini - CONTEXTO_NUMERO): fim + CONTEXTO_NUMERO] if curta else None}


def sistema() -> str:
    """O prompt do E8 neste processo: o do piloto, ou o de saída compacta com o interruptor ligado."""
    return SISTEMA_COMPACTO if os.environ.get(ENV_FORMATO_COMPACTO, "0").strip() == "1" else SISTEMA


def _de_compacto(dados: dict) -> dict | None:
    """{"<doc_id>": [[tipo, valor, descricao, citacao], ...]} → {"fatos": [...]}; item fora das 4 posições é
    descartado como no padrão (fato que não é objeto). Valor que não é lista ⇒ None (nenhum dos dois formatos)."""
    if not all(isinstance(v, list) for v in dados.values()):
        return None
    return {"fatos": [{"tipo": it[0], "valor": it[1], "descricao": it[2], "citacao": it[3], "doc_id": doc}
                      for doc, itens in dados.items() for it in itens if isinstance(it, list) and len(it) == 4]}


def interpretar(resposta: str | None, docs: dict[str, dict], mapa: dict) -> list[dict] | None:
    """Resposta do modelo → fatos ancorados (formato padrão ou compacto). JSON inválido ⇒ None (falha de leitura,
    NÃO "sem fatos")."""
    m = re.search(r"\{.*\}", resposta or "", re.S)
    try:
        dados = json.loads(m[0]) if m else None
    except ValueError:
        dados = None
    if isinstance(dados, dict) and "fatos" not in dados:
        dados = _de_compacto(dados)
    if not isinstance(dados, dict) or not isinstance(dados.get("fatos"), list):
        return None
    return [ancorar(f, docs, mapa) for f in dados["fatos"] if isinstance(f, dict)]


# ══ 2. preparo do processo (porta, fatias, máscara, chaves, cobertura) ═════════════════════════════════════════
@dataclass
class Fatia:
    idx: int
    texto: str                      # MASCARADO — é o que sai da VM
    mapa: dict
    chave: str
    docs: dict[str, dict]           # doc_id → documento original completo (para a âncora)
    shas: list[tuple[str, str]]     # (sha, doc_id) dos documentos desta fatia (vão a docs_lidos)


@dataclass
class Preparo:
    processo: str
    pasta: Path
    fora_da_porta: str | None = None
    texto_sha: str = ""
    chave: str = ""
    fatias: list[Fatia] = field(default_factory=list)
    cobertura: dict = field(default_factory=dict)
    pecas_nao_lidas: list[dict] = field(default_factory=list)
    fonte_texto: str = ""
    reusos: list[dict] = field(default_factory=list)      # documentos cujo texto não foi lido aqui (fatos copiados)
    telas: list[dict] = field(default_factory=list)       # telas do SIAFE lidas por código: {doc_id, sha, chave, fatos, so_telas}
    meta: dict = field(default_factory=dict)              # sha → (texto_sha, cabeça, corte, chars) do que foi lido


def pasta_do(processo: str) -> Path:
    return EV.ARQUIVO / processo.replace("SEI-", "").replace("/", "_")


# ── 2a. a FONTE do texto e a PORTA: a saída do E4/E5 e a confirmação do E6 (O8.5, frente B1) ─────────────────────
# O ensaio O8.5 (25/11/2026) mediu duas quebras: a porta lia a confirmação de OCR do LEGADO (`sei/ocr_confirmacao`,
# `data/sei_ocr_confirmacao.jsonl`) e barrou 7 dos 9 processos que o E6 tinha conferido; e o texto vinha de
# `data/sei_arquivo` (legado), não do E4/E5. Agora, quando o PG da captura tem o processo (documentos do E2/E3), o
# texto é o que o E4 (nativo) e o E5 (OCR) GRAVARAM — `transformacao` + lateral conferido pelo sha256 — e o OCR só
# entra com `ocr_conferencia.estado = 'confirmado'` do E6 para o MESMO texto (processo, doc_id, sha256 da saída do
# E5) — ou, com `JFN_E8_A_CONFERIR_COBERTO`, `a_conferir` com o número duvidoso coberto. Sem conferência, conferência de outra versão do texto ou página escaneada sem saída do E5: a
# porta barra o processo e declara cada documento. O legado só entra quando o estágio não tem saída para o processo
# (declarado em `fonte_texto`, e contado no efeito).
FONTE_ESTAGIO = "estagio"
FONTE_LEGADO = "legado"


@dataclass
class Acervo:
    fonte: str                                   # FONTE_ESTAGIO | "legado: <por quê>"
    fora_da_porta: str | None
    docs: list[dict] = field(default_factory=list)          # formato de `LI._docs` (+ `ocr_confirmado` no estágio)
    pendencias: list[dict] = field(default_factory=list)    # [{doc_id, motivo}] do que barrou a porta
    inobteniveis: list[dict] = field(default_factory=list)  # [{doc_id, titulo, motivo}] restrito no SEI: não barra
    lacunas: list[dict] = field(default_factory=list)       # [{doc_id, titulo, motivo}] peça lida com número coberto


ENV_A_CONFERIR = "JFN_E8_A_CONFERIR_COBERTO"
PORTA_OCR = "documento de OCR ainda não confirmado"
SEM_COBERTURA = "OCR ainda não confirmado pelo E6: número duvidoso sem lugar certo no texto para cobrir"


def numeros_a_cobrir(con_cap, processo: str, doc_id: str, texto_sha: str) -> list[tuple]:
    """Os números deste texto se o documento «a_conferir» pode seguir coberto; [] = continua preso: interruptor desligado, números
    gravados que não batem com a decisão do E6, ou conferência que ainda não se esgotou (decidida por regra antiga ou sem a 4ª
    leitura: `reabrir_ocr_a_conferir` lhe dá nova chance, e ler antes dela seria pagar a leitura duas vezes)."""
    from compliance_agent.aplicacao.estagios.confirmar_ocr import REGRA
    if os.environ.get(ENV_A_CONFERIR, "0").strip() != "1":
        return []
    ns = con_cap.execute("SELECT n.tipo, n.norma, n.literal, n.estado, c.numeros, c.a_conferir FROM ocr_conferencia c JOIN ocr_numero n "
                         "USING (processo, doc_id, texto_sha) WHERE c.processo = %s AND c.doc_id = %s AND c.texto_sha = %s "
                         "AND c.estado = 'a_conferir' AND c.fontes->>'regra' = %s ORDER BY n.tipo, n.norma",
                         (processo, doc_id, texto_sha, REGRA)).fetchall()
    duvidosos = sum(r[3] != NC.CONFIRMADO for r in ns)
    return [r[:4] for r in ns] if ns and duvidosos and (len(ns), duvidosos) == tuple(ns[0][4:]) else []


def sem_fatos_duvidosos(con_cap, processo: str, fatos: list[dict]) -> list[dict]:
    """Os fatos lidos antes da cobertura que se apoiam num número hoje coberto não vão à perícia."""
    from compliance_agent.aplicacao.estagios import texto as T
    if con_cap is None or not fatos or os.environ.get(ENV_A_CONFERIR, "0").strip() != "1":
        return fatos
    fora: set[int] = set()
    for (doc_id, titulo) in con_cap.execute("SELECT DISTINCT d.doc_id, d.titulo FROM documentos d JOIN ocr_conferencia c USING (processo, doc_id) "
                                            "WHERE d.processo = %s AND c.estado = 'a_conferir'", (processo,)).fetchall():
        dele = [f for f in fatos if f.get("doc_id") == doc_id]
        b = con_cap.execute("SELECT sha256 FROM versoes WHERE processo = %s AND doc_id = %s AND hash_de = 'binario' "
                            "ORDER BY vista_em DESC, sha256 LIMIT 1", (processo, doc_id)).fetchone() if dele else None
        e5 = T.transformacao_de(con_cap, processo, doc_id, "ocr", b[0]) if b else None
        ns = numeros_a_cobrir(con_cap, processo, doc_id, e5["saida_sha"]) if e5 else []
        if not ns:
            continue
        texto = _texto_gravado(e5, "E5", ns)[0]
        texto = normalizar_texto(texto, titulo)[0] if texto else ""
        fora |= {id(f) for f in dele if NC.usa_duvidoso(f, ns, texto)}
    return [f for f in fatos if id(f) not in fora]


def texto_coberto_dos_laterais(processo: str, doc_id: str, titulo: str, sha_lido: str) -> str | None:
    """O texto coberto que a perícia leu, refeito dos laterais do E5/E6 (o dossiê não tem o PG à mão); só o que dá ESTE sha."""
    from compliance_agent.aplicacao.estagios import confirmar_ocr as E6
    from compliance_agent.aplicacao.estagios import texto as T
    modelo = T.caminho_lateral(processo, doc_id, "0" * 64, "e6")
    for p6 in sorted(modelo.parent.glob(modelo.name.replace("0" * 16, "*"))):
        e6, e5 = T.ler_lateral(p6), T.ler_lateral(p6.with_name(p6.name.removesuffix(".e6.json") + ".e5.json"))
        if not e6 or not e5 or e6[0].get("texto_sha") != e5[0].get("texto_sha"):
            continue
        literais = {f"{x['tipo']}|{x['norma']}": x["literal"] for x in E6.numeros_do_ocr(e5[0])}
        cobertas = NC.cobrir(e5[0], [(*k.split("|", 1), literais.get(k), NC.CONFIRMADO if fontes else "a_conferir")
                                     for k, fontes in (e6[0].get("concordantes") or {}).items()])
        if cobertas and _sha(t := normalizar_texto(T.QUEBRA.join(cobertas), titulo)[0]) == sha_lido:
            return t
    return None


def _texto_gravado(tr: dict, etapa: str, cobrir: list[tuple] = ()) -> tuple[str | None, str]:
    """(texto, '') do lateral que o estágio GRAVOU na `transformacao`, conferido: sha256 do arquivo = o gravado e
    sha256 do texto composto = `saida_sha`. Senão (None, motivo) — nunca outro texto no lugar."""
    from compliance_agent.aplicacao.estagios import texto as T
    par = tr.get("parametros") or {}
    p = T.lateral_local(par.get("lateral"))
    lat = T.ler_lateral(p) if p else None
    if lat is None:
        return None, f"lateral do {etapa} ausente ou ilegível"
    if lat[1] != par.get("lateral_sha"):
        lat = T.renovar_lateral(p, par.get("lateral_sha"))
    if lat is None:
        return None, f"lateral do {etapa} não confere com o sha256 gravado no PG"
    if etapa == "E5":
        if lat[0].get("compostas") is None:
            return None, "lateral do E5 sem as páginas compostas"
        texto = T.QUEBRA.join(lat[0]["compostas"])
    else:
        texto = T.texto_composto(lat[0])
    if T.sha256_texto(texto) != tr.get("saida_sha"):
        return None, f"texto do {etapa} não confere com a saída gravada no PG"
    if cobrir:
        cobertas = NC.cobrir(lat[0], cobrir)
        if cobertas is None:
            return None, SEM_COBERTURA
        texto = T.QUEBRA.join(cobertas)
    from compliance_agent.fluxo import leituras
    leituras.anotar("texto", _sha(texto.strip()), documento=str(p.name))
    return texto, ""


CABECA = 2048                                    # início do texto guardado em docs_lidos (decide o rótulo sem reler)


def normalizar_texto(bruto: str, titulo: str) -> tuple[str, str, int]:
    """O texto como o leitor do piloto o lê (`acervo_texto.ler`): fim de linha universal (o `read_text` do legado
    troca \r e \r\n por \n) e `sem_etiqueta` (o PDF do SEI abre com o rótulo "[<título>]"). Medido no O8.5 (rb1):
    sem isso 121 de 338 textos do E4 diferiam do que o leitor antigo leria (105 pelo rótulo, 16 pelo \r).
    Devolve (texto, cabeça, corte): `cabeça` = o início do texto de fim de linha universal e `corte` = quantos
    caracteres do início a normalização tirou — o rótulo depende do TÍTULO, e é por eles que outro documento com o
    MESMO texto de saída prova ter o mesmo texto normalizado sem abrir o arquivo (`corte_de`)."""
    from compliance_agent.sei.acervo_texto import sem_etiqueta
    # 27/11/2026: byte NUL (0x00, lixo de extração) não é texto e o PostgreSQL o recusa em campo text — 2 jobs do E8
    # quebravam ao gravar `docs_lidos.cabeca` (e a citação o levaria aos `fatos`). Sai aqui: leitura e conferência
    # normalizam igual, então os offsets das citações seguem coerentes.
    u = bruto.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    sem = sem_etiqueta(u, str(titulo or ""))
    return sem.strip(), u[:CABECA], len(u) - len(sem.lstrip())


def corte_de(cabeca: str, titulo: str) -> int | None:
    """O `corte` que `normalizar_texto` daria ao texto que começa com `cabeca`, sob este título — ou None quando a
    cabeça não basta para decidir (texto maior que ela sem 3 linhas completas não vazias: o rótulo ocupa no máximo
    as 2 primeiras linhas e a 3ª prova onde o conteúdo começa)."""
    from compliance_agent.sei.acervo_texto import sem_etiqueta
    if len(cabeca) >= CABECA and sum(1 for ln in cabeca.split("\n")[:-1] if ln.strip()) < 3:
        return None
    return len(cabeca) - len(sem_etiqueta(cabeca, str(titulo or "")).lstrip())


VAZIO_CONFERIDO = ("sem texto legível: página em branco ou só com imagem (conferido na página renderizada ou por dois "
                   "leitores de OCR) — o conteúdo visual NÃO foi lido")


def vazio_conferido(e4: dict | None, e5: dict | None, ocr_confirmado: bool) -> bool:
    """O documento não tem texto e isso foi PROVADO: o OCR passou e o E6 o confirmou, ou o E4 olhou a página renderizada
    e não achou tinta. 23/12/2026: uma folha em branco barrava o processo para sempre (85 processos); antes do e4-3 a
    «branca» não prova nada (145 de 160 tinham conteúdo)."""
    from compliance_agent.aplicacao.estagios import texto as T
    if e5 is not None:
        return ocr_confirmado
    par = (e4 or {}).get("parametros") or {}
    return par.get("perfil") == T.BRANCA and par.get("versao") not in ("e4-1", "e4-2", None)


def texto_do_documento(con_cap, processo: str, doc_id: str) -> str | None:
    """O texto que o E4/E5 gravou de UM documento, ou None (sem captura, sem texto ou fora deste nó)."""
    from compliance_agent.aplicacao.estagios import texto as T
    b = None if con_cap is None else con_cap.execute(
        "SELECT sha256 FROM versoes WHERE processo = %s AND doc_id = %s AND hash_de = 'binario' ORDER BY vista_em DESC, sha256 LIMIT 1",
        (processo, doc_id)).fetchone()
    for tipo, etapa in (("ocr", "E5"), (T.TIPO_TRANSFORMACAO, "E4")) if b else ():
        if (tr := T.transformacao_de(con_cap, processo, doc_id, tipo, b[0])) is not None:
            return _texto_gravado(tr, etapa)[0]
    return None


def acervo_do_estagio(con_cap, processo: str, textos_lidos: dict | None = None) -> Acervo | None:
    """O processo pela saída do E3/E4/E5/E6 no PG da captura. None = o estágio não tem o processo (volta ao legado).
    A decisão da porta usa SÓ o PG; os laterais (o texto) só são lidos quando a porta abre.
    LEITURA ÚNICA por texto (regra do dono: cada sha256 lido no máximo 1× por estágio × prompt_version): o mesmo
    texto de saída do E4/E5 (`saida_sha`) em dois documentos do processo é aberto UMA vez; e, com `textos_lidos`
    (`textos_ja_lidos`: saida_sha → linha de `docs_lidos`), o texto que o modelo JÁ leu nesta versão do prompt nem é
    aberto — o documento entra sem `texto`, com o sha e o tamanho gravados e `reuso` = de onde vêm os fatos."""
    from compliance_agent.aplicacao.estagios import texto as T
    todos = con_cap.execute("SELECT doc_id, posicao, titulo, restrito, coalesce(id_documento, '') LIKE 'pSEI-%%' FROM documentos WHERE processo = %s ORDER BY "
                            "posicao, doc_id", (processo,)).fetchall()
    if not todos:
        return None
    from compliance_agent.aplicacao.estagios.arvore import via_vigente
    from compliance_agent.sei.pesquisa_publica import VIA_CONFERENCIA
    if via_vigente(con_cap, processo) == VIA_CONFERENCIA:
        return Acervo(FONTE_ESTAGIO, PARCIAL, pendencias=[{"doc_id": "*", "motivo": PARCIAL}])
    # 29/11/2026, dono: «completo = todas as nossas capacidades de conseguir os documentos esgotadas; doc restrito pelo
    # SEI que não conseguimos pegar ainda é completo». `restrito` só nasce na pesquisa PÚBLICA (sem link e sem CRC —
    # medido: 498 de 498): não barra; vai declarado ao laudo como INDISPONÍVEL (nunca lido como ausência).
    # 26/12/2026: 1.382 processos ANEXADOS iam ao laudo como «restrito no SEI»; a linha tem link para a árvore própria deles
    inob = [{"doc_id": d, "titulo": t, "motivo": "processo anexado a estes autos: tem árvore própria e não foi lido aqui — "
             "INDISPONÍVEL nesta leitura; não é peça restrita" if anexo else
             "restrito no SEI: pesquisa pública e conferência de autenticidade sem acesso — INDISPONÍVEL, não ausência"}
            for d, _p, t, r, anexo in todos if r]
    docs = [(d, p, t) for d, p, t, r, _a in todos if not r]
    if not docs:
        return Acervo(FONTE_ESTAGIO, SO_RESTRITOS, inobteniveis=inob)
    e3 = con_cap.execute("SELECT detalhe->'omitidos' FROM aquisicao WHERE fonte = 'sei:e3' AND detalhe->>'processo' "
                         "= %s ORDER BY concluida_em DESC NULLS LAST, criada_em DESC LIMIT 1", (processo,)).fetchone()
    if e3 is None:
        return Acervo(FONTE_ESTAGIO, SEM_CAPTURA, pendencias=[
            {"doc_id": "*", "motivo": "sem aquisição do E3 para o processo"}])
    # A mesma regra do dono (29/11) para o que o SEI não tem como entregar: anexo que o órgão nunca subiu e documento que
    # falhou em 3 tentativas. Até 24/12/2026 um só deles segurava o processo inteiro fora da perícia, para sempre.
    from compliance_agent.aplicacao.estagios.capturar import CORTADO, SEM_ANEXO, motivos_irrecuperaveis
    com_binario = {r[0] for r in con_cap.execute(
        "SELECT DISTINCT doc_id FROM versoes WHERE processo = %s AND hash_de = 'binario'", (processo,))}
    nunca = motivos_irrecuperaveis(con_cap, processo, {d for d, _p, _t in docs} - com_binario)
    # 24/12/2026: binário nunca lido de documento sem anexo (era outra coisa, e se perdeu): só o «sem anexo» do SEI conta
    # aqui; as 3 tentativas não, porque o binário que existe ainda pode ser lido.
    lidos = {r[0] for r in con_cap.execute(
        "SELECT DISTINCT doc_id FROM transformacao WHERE processo = %s AND tipo IN (%s, 'ocr') "
        "AND coalesce(parametros->>'perfil', '') <> %s", (processo, T.TIPO_TRANSFORMACAO, T.INVALIDA))}
    nunca |= {d: m for d, m in motivos_irrecuperaveis(con_cap, processo, com_binario - lidos).items()
              if m == SEM_ANEXO or m.startswith(CORTADO)}
    inob += [{"doc_id": d, "titulo": t, "motivo": f"{nunca[d]} — INDISPONÍVEL, não ausência do ato"}
             for d, _p, t in docs if d in nunca]
    docs = [x for x in docs if x[0] not in nunca]
    if not docs:
        return Acervo(FONTE_ESTAGIO, "sem documento obtenível: nenhum tem arquivo no SEI", inobteniveis=inob)
    pend: list[dict] = [{"doc_id": str(o.get("doc_id") or o.get("i")), "motivo": "omitido na captura do E3"}
                        for o in (e3[0] or []) if isinstance(o, dict) and o.get("doc_id") not in nunca]
    alvos = []                                   # (doc_id, posicao, titulo, e4, e5, ocr, confirmado, números a cobrir)
    for doc_id, pos, titulo in docs:
        b = con_cap.execute("SELECT sha256 FROM versoes WHERE processo = %s AND doc_id = %s AND hash_de = 'binario' "
                            "ORDER BY vista_em DESC, sha256 LIMIT 1", (processo, doc_id)).fetchone()
        if b is None:
            pend.append({"doc_id": doc_id, "motivo": "sem versão binária do E3"})
            continue
        e4 = T.transformacao_de(con_cap, processo, doc_id, T.TIPO_TRANSFORMACAO, b[0])
        e5 = T.transformacao_de(con_cap, processo, doc_id, "ocr", b[0])
        par4 = (e4 or {}).get("parametros") or {}
        escaneada = any(len(x) > 1 and x[1] == T.ESCANEADA for x in par4.get("paginas") or [])
        ocr, conf, cobrir = e5 is not None or escaneada, False, []
        if e5 is not None:
            r = con_cap.execute("SELECT estado FROM ocr_conferencia WHERE processo = %s AND doc_id = %s AND "
                                "texto_sha = %s", (processo, doc_id, e5["saida_sha"])).fetchone()
            conf = r is not None and r[0] == "confirmado"
            # 29/11/2026, dono: «primeiro confere o OCR todo» — qualquer OCR não confirmado (inclusive «a_conferir», a
            # decisão do E6 de número sem nível A) BARRA o processo até ser conferido. (27/11 o «a_conferir» seguia
            # sem travar: o processo era periciado sem a peça e periciado de novo quando ela entrasse.)
            # 26/12/2026, dono: «o processo anda e o número sai marcado "a conferir", nunca como certo» — só este motivo passa.
            if not conf and r is not None:
                cobrir = numeros_a_cobrir(con_cap, processo, doc_id, e5["saida_sha"])
            if not conf and not cobrir:
                pend.append({"doc_id": doc_id, "motivo": "OCR ainda não confirmado pelo E6: " + (
                    f"conferência '{r[0]}'" if r else "sem conferência do E6 para este texto")})
        elif escaneada:
            pend.append({"doc_id": doc_id, "motivo": "OCR ainda não confirmado: página escaneada sem saída do E5"})
        elif e4 is None:
            pend.append({"doc_id": doc_id, "motivo": "sem texto do E4"})
        elif par4.get("perfil") == T.INVALIDA:
            pend.append({"doc_id": doc_id, "motivo": "texto inválido no E4 (pede recaptura)"})
        alvos.append((doc_id, pos, titulo, e4, e5, ocr, conf, cobrir))
    if any(m["motivo"].startswith(("omitido", "sem versão binária")) for m in pend):
        return Acervo(FONTE_ESTAGIO, "documentos faltando na captura", pendencias=pend, inobteniveis=inob)
    if any(m["motivo"].startswith("OCR") for m in pend):
        return Acervo(FONTE_ESTAGIO, PORTA_OCR, pendencias=pend, inobteniveis=inob)
    if pend:
        return Acervo(FONTE_ESTAGIO, "documento sem texto", pendencias=pend, inobteniveis=inob)
    out, quebra, memoria, lacunas = [], [], {}, []
    for doc_id, pos, titulo, e4, e5, ocr, conf, cobrir in alvos:
        tr = e5 if e5 is not None else e4
        base = {"doc_id": doc_id, "titulo": str(titulo or "").strip(), "ocr": ocr, "ocr_confirmado": conf,
                "i": str(pos), "texto_sha": tr["saida_sha"]}
        if cobrir:        # sem reuso nem `cabeca`: o texto coberto nunca passa pelo inteiro (nem o inteiro, lido antes, por ele)
            texto, motivo = _texto_gravado(e5, "E5", cobrir)
            if texto is None:
                quebra.append({"doc_id": doc_id, "motivo": motivo})
                continue
            texto = normalizar_texto(texto, titulo)[0]
            out.append({**base, "texto": texto, "sha": _sha(texto), "coberto": True})
            lacunas.append({"doc_id": doc_id, "titulo": base["titulo"], "motivo": NC.lacuna(cobrir)})
            continue
        lin = (textos_lidos or {}).get(tr["saida_sha"])
        if lin is not None and lin["cabeca"] is not None and corte_de(lin["cabeca"], titulo) == lin["corte"]:
            out.append({**base, "sha": lin["sha"], "chars": lin["chars"],
                        "reuso": {"processo": lin["processo"], "doc_id": lin["doc_id"]}})
            continue
        if tr["saida_sha"] in memoria:
            texto, motivo = memoria[tr["saida_sha"]], ""
        else:
            texto, motivo = _texto_gravado(e5, "E5") if e5 is not None else _texto_gravado(e4, "E4")
            if texto is not None:
                memoria[tr["saida_sha"]] = texto
        if texto is None:
            quebra.append({"doc_id": doc_id, "motivo": motivo})
            continue
        texto, cabeca, corte = normalizar_texto(texto, titulo)
        if not texto and vazio_conferido(e4, e5, conf):
            inob.append({"doc_id": doc_id, "titulo": titulo, "motivo": VAZIO_CONFERIDO})
            continue
        if not texto:
            pend.append({"doc_id": doc_id, "motivo": "documento sem texto (E4: " + str(
                ((e4 or {}).get("parametros") or {}).get("perfil") or "?") + ")"})
            continue
        out.append({**base, "texto": texto, "sha": _sha(texto), "cabeca": cabeca, "corte": corte}
                   | ({"planilha": t} if (t := T.planilha_de(e4, len(texto))) else {}))
    if quebra and all(m["motivo"] == SEM_COBERTURA for m in quebra):
        return Acervo(FONTE_ESTAGIO, PORTA_OCR, pendencias=quebra, inobteniveis=inob)
    if quebra:
        return Acervo(FONTE_ESTAGIO, "texto do estágio não confere com o PG", out, quebra, inobteniveis=inob)
    if pend or not out:
        return Acervo(FONTE_ESTAGIO, "documento sem texto", out, pend, inobteniveis=inob)
    return Acervo(FONTE_ESTAGIO, None, out, inobteniveis=inob, lacunas=lacunas)


def acervo(processo: str, con_cap=None, textos_lidos: dict | None = None) -> Acervo:
    """A fonte única do texto do E8: o estágio (E4/E5 + E6) quando o PG da captura tem o processo; senão o legado
    (`data/sei_arquivo` + `LI.portao`), DECLARADO em `fonte`."""
    if con_cap is not None:
        a = acervo_do_estagio(con_cap, processo, textos_lidos)
        if a is not None:
            return a
        por_que = "sem saída do E2–E5 no PG para o processo"
    else:
        por_que = "sem conexão com o PG da captura"
    fonte = f"{FONTE_LEGADO}: {por_que}"
    pasta = pasta_do(processo)
    if not (pasta / "manifest.json").exists():
        return Acervo(fonte, SEM_ACERVO)
    ok, motivo = LI.portao(pasta)
    return Acervo(fonte, None, LI._docs(pasta)) if ok else Acervo(fonte, motivo)


ENV_PLANILHA_INICIO = "JFN_E8_PLANILHA_INICIO"
SO_O_INICIO = ":inicio"             # sufixo do sha em `docs_lidos` do documento de que só o começo foi lido


def _sha_do_original(sha: str) -> str:
    return sha.removesuffix(SO_O_INICIO).removesuffix(REMONTADA)


ENV_PLANILHA_REMONTADA = "JFN_E8_PLANILHA_REMONTADA"
REMONTADA = ":remontada"            # sufixo do sha em `docs_lidos` do documento lido pela planilha remontada por código


def trocar_planilhas(docs: list[dict], ja_lidos: set[str]) -> list[dict]:
    """25/12/2026: no lugar da planilha crua INTEIRA (células soltas, preço longe do item) vai ela remontada linha a linha
    (`sei/planilha_linhas.py`): ~42% do tamanho, com todo valor de item; o catálogo de preços que sai é declarado no texto. A
    citação é procurada no original e na remontada (`texto_citavel`). Já lido, tabela e o que ainda não foi remontado: como estão."""
    if os.environ.get(ENV_PLANILHA_REMONTADA, "0").strip() != "1":
        return docs
    return [{**d, "texto": t, "sha": d["sha"] + REMONTADA, "citavel": texto_citavel(d)}
            if (t := d.get("planilha")) and "texto" in d and d["sha"] not in ja_lidos and len(t) < len(d["texto"])
            and not LI.eh_tabela(d["texto"]) and not LI.eh_tabela(t) else d for d in docs]


def aparar_planilhas(docs: list[dict], ja_lidos: set[str], alvo: int = ALVO_CHARS) -> tuple[list[dict], dict]:
    """(documentos, {doc_id: (enviados, total)}). 24/12/2026 medido (fatos de 23–24/12): 140 pesquisas de preço, planilhas e
    folhas acima de 100 mil caracteres eram ~36% do custo da leitura, copiadas célula a célula. Com o interruptor
    `e8_planilha_inicio` vai só o começo (a régua da perícia). O sha do cortado ganha «:inicio»: em `docs_lidos` ele nunca
    passa por lido inteiro. Já lido inteiro, tabela (lida por código) e pacote ZIP ficam como estão."""
    if os.environ.get(ENV_PLANILHA_INICIO, "0").strip() != "1":
        return docs, {}
    from compliance_agent.aplicacao.estagios.periciar import corte_da_planilha
    from compliance_agent.sei import pacote as PC
    out, cortados = [], {}
    for d in docs:
        n = corte_da_planilha(str(d.get("titulo") or ""), d["texto"], alvo) if "texto" in d and d["sha"] not in ja_lidos else None
        if n is None or LI.eh_tabela(d["texto"]) or PC.pecas(d["texto"]):
            out.append(d)
            continue
        cortados[d["doc_id"]] = (n, len(d["texto"]))
        out.append({**d, "texto": d["texto"][:n], "sha": d["sha"] + SO_O_INICIO})
    return out, cortados


ENV_TELAS = "JFN_E8_TELAS_CODIGO"


def telas_por_codigo(processo: str, lidos: list[dict], ja_lidos: set[str], prompt_version: str = PROMPT_VERSION) -> list[dict]:
    """Telas do SIAFE (OB, NL, PD, NE, NR, GD) lidas pelos rótulos, sem IA (26/12/2026, ordem do dono). O documento feito só
    de telas completas não vai ao modelo; nos outros os fatos das telas somam-se aos dele. OCR fica de fora: o dígito
    trocado não se percebe. Interruptor desligado por padrão."""
    if os.environ.get(ENV_TELAS, "0").strip() != "1":
        return []
    from compliance_agent import telas_siafe as TS
    out = []
    for d in lidos:
        if "texto" not in d or d["ocr"] or d["sha"] in ja_lidos or d["sha"] != _sha_do_original(d["sha"]):
            continue
        ts = TS.telas(d["texto"])
        fs = TS.fatos(d["texto"], ts)
        if fs:
            out.append({"doc_id": d["doc_id"], "sha": d["sha"], "so_telas": TS.so_telas(d["texto"], ts), "motor": TS.MOTOR,
                        "chave": _sha(f"telas|{processo}|{d['doc_id']}|{d['sha']}|{prompt_version}|{TS.MOTOR}"),
                        "fatos": [{**f, "pagina": pagina_de(d["texto"], f["inicio"]), "contexto":
                                   d["texto"][max(0, f["inicio"] - CONTEXTO_NUMERO): f["fim"] + CONTEXTO_NUMERO]
                                   if len(_normal(f["citacao"])) < MIN_CITACAO else None} for f in fs]})
    return out


def gravar_telas(con, p: "Preparo") -> int:
    agora = EV._agora()
    for t in p.telas:
        con.execute("DELETE FROM fatos WHERE chave = %s", (t["chave"],))
        con.cursor().executemany(_INS_FATO, [
            (p.processo, t["doc_id"], f["tipo"], f["valor"], f["descricao"], f["citacao"], VERIFICADO, None, t["motor"],
             PROMPT_VERSION, t["sha"], agora, t["sha"], f["pagina"], f["inicio"], f["fim"], f["contexto"], t["chave"], VERSAO)
            for f in t["fatos"]])
    return sum(len(t["fatos"]) for t in p.telas)


def preparar(processo: str, ja_lidos: set[str], tabelas_lidas: set[str], *, alvo: int = ALVO_CHARS,
             prompt_version: str = PROMPT_VERSION, modelo: str = MODELO, con_cap=None,
             textos_lidos: dict | None = None, crua: bool = False, por_codigo: bool = True) -> Preparo:
    """Tudo o que se sabe ANTES de chamar o modelo. Determinístico: mesmo acervo ⇒ mesmas fatias e mesmas chaves.
    `crua`: a planilha vai como antes de ser remontada. `por_codigo`: ver `telas_por_codigo`. `con_cap`: o PG da captura (texto do E4/E5 e porta pelo E6); sem ele, o legado (declarado em `fonte_texto`)."""
    pasta = pasta_do(processo)
    p = Preparo(processo=processo, pasta=pasta)
    ac = acervo(processo, con_cap, textos_lidos)
    p.fora_da_porta, p.fonte_texto = ac.fora_da_porta, ac.fonte
    if p.fora_da_porta:
        p.texto_sha = _sha(f"{FORA_DA_PORTA}:{p.fora_da_porta}")
        p.chave = chave_processo(processo, p.texto_sha, prompt_version, modelo)
        p.pecas_nao_lidas = (ac.pendencias + ac.inobteniveis) or [{"doc_id": "*", "motivo": p.fora_da_porta}]
        p.cobertura = {"chars_existentes": None, "chars_enviados": 0, "fracao": 0.0, "leitura": FORA_DA_PORTA}
        return p
    if isinstance(ja_lidos, LidosDoBanco):
        ja_lidos.perguntar(d["sha"] + x for d in ac.docs for x in ("", REMONTADA, SO_O_INICIO, REMONTADA + SO_O_INICIO))
    # O8.5: lidos UMA vez; o fatiador recebe a mesma lista
    lidos, cortados = aparar_planilhas(ac.docs if crua else trocar_planilhas(ac.docs, ja_lidos), ja_lidos, alvo)
    originais = {d["doc_id"]: d for d in lidos}
    p.telas = telas_por_codigo(processo, lidos, ja_lidos, prompt_version) if por_codigo else []
    dispensados = {t["doc_id"] for t in p.telas if t["so_telas"]}
    brutas, cob = LI.fatiar(pasta, alvo=alvo, sobreposicao=SOBREPOSICAO,
                            ja_lidos={d["sha"] for d in lidos if d["doc_id"] in dispensados or d["sha"] in ja_lidos},
                            tabelas_lidas=tabelas_lidas, docs=lidos)
    espera = ([{"doc_id": x, "motivo": "OCR ainda não confirmado"} for x in cob["docs_ocr_pendente"]]
              + [{"doc_id": x, "motivo": "tabela aguardando o leitor por código"} for x in cob["docs_tabela"]])
    fora = {x["doc_id"] for x in espera}
    if cortados:
        lido = cob["fracao"] * cob["chars_existentes"]
        cob["chars_existentes"] += sum(total - n for n, total in cortados.values())
        cob["fracao"], cob["leitura"] = round(lido / cob["chars_existentes"], 4), "parcial"
        espera += [{"doc_id": x, "motivo": f"lido só o começo ({n} de {total} caracteres): planilha, pesquisa de preço ou "
                    "folha muito grande — o resto NÃO foi lido"} for x, (n, total) in cortados.items() if x not in fora]
    p.texto_sha = _sha("\n".join(f"{i}:{d['sha']}" for i, d in originais.items() if i not in fora))
    p.chave = chave_processo(processo, p.texto_sha, prompt_version, modelo)
    for f in brutas:
        texto, mapa = M.mascarar(f["texto"], estrito=True)
        if M.cpfs_expostos(texto):
            raise ErroPermanente(f"{processo}: CPF com DV válido sobrou depois da máscara — nada é enviado")
        lidas = [originais[x] for x in dict.fromkeys(d["doc_id"] for d in f["docs"])]
        docs = {d["doc_id"]: {**d, "texto": d.get("citavel", d["texto"]), "sha": _sha_do_original(d["sha"])}
                for d in lidas}                                                # a âncora vale no documento inteiro
        p.fatias.append(Fatia(idx=f["id"], texto=texto, mapa=mapa, chave=chave_fatia(processo, texto, prompt_version,
                                                                                     modelo),
                              docs=docs, shas=[(d["sha"], d["doc_id"]) for d in lidas]))
    p.pecas_nao_lidas = ac.lacunas + espera + ac.inobteniveis     # restrito no SEI: declarado ao laudo, não barra
    p.cobertura = {k: cob[k] for k in ("chars_existentes", "chars_enviados", "fracao", "leitura")}
    # leitura única por texto: o documento que não foi às fatias por ter o MESMO texto já lido (neste processo ou
    # antes, nesta versão do prompt) recebe os fatos ancorados daquela leitura — citação, página e offset valem
    # porque o texto normalizado é o mesmo (mesmo sha); só muda o documento/processo
    enviados = {sha: doc_id for f in p.fatias for sha, doc_id in f.shas}
    for doc_id in cob["docs_duplicados"]:
        if doc_id in dispensados:
            continue
        d = originais[doc_id]
        src = d.get("reuso") or ({"processo": processo, "doc_id": enviados[d["sha"]]} if d["sha"] in enviados
                                 else None)
        p.reusos.append({"doc_id": doc_id, "sha": d["sha"], "src": src,
                         "chave": _sha(f"reuso|{processo}|{doc_id}|{d['sha']}|{prompt_version}|{modelo}")})
    p.meta = {d["sha"]: (d["texto_sha"], d["cabeca"], d["corte"], len(d["texto"])) for d in lidos
              if "cabeca" in d and d["doc_id"] not in cortados and "citavel" not in d}     # senão passaria por lido inteiro cru
    return p


# ══ 3. PostgreSQL ══════════════════════════════════════════════════════════════════════════════════════════════
def esquema_vigente() -> str:
    e = os.environ.get(ENV_ESQUEMA) or ESQUEMA_PADRAO
    if not _RX_IDENT.match(e):
        raise ValueError(f"nome de esquema inválido: {e!r}")
    return e


def conectar(dsn: str | None = None, esquema: str | None = None):
    import psycopg
    dsn = dsn or EV.dsn_vigente()
    if not dsn:
        raise RuntimeError("sem DSN do PostgreSQL (JFN_EVIDENCIAS_DSN)")
    esquema = esquema or esquema_vigente()
    if not _RX_IDENT.match(esquema):
        raise ValueError(f"nome de esquema inválido: {esquema!r}")
    con = psycopg.connect(dsn, autocommit=True)
    con.execute(f'SET search_path TO "{esquema}"')
    return con


def aplicar_schema(con, esquema: str | None = None) -> None:
    esquema = esquema or esquema_vigente()
    if not _RX_IDENT.match(esquema):
        raise ValueError(f"nome de esquema inválido: {esquema!r}")
    con.execute(SQL_SCHEMA.read_text(encoding="utf-8").replace(':"esquema"', f'"{esquema}"'))
    con.execute(f'SET search_path TO "{esquema}"')
    con.execute(DDL_TEXTO_LIDO)


# O8.5 B1 (leitura única por TEXTO): `docs_lidos` ganha o sha256 do texto de SAÍDA do E4/E5 (`texto_sha`), a cabeça e o
# corte da normalização e o tamanho — o que deixa o E8 saber, sem abrir o arquivo, que outro documento com o mesmo
# texto já foi lido nesta versão do prompt. Só acrescenta (PK (sha, versao) intocada); linhas do piloto ficam NULL até
# o E8 abrir aquele texto uma vez (`registrar_textos`).
DDL_TEXTO_LIDO = ("ALTER TABLE docs_lidos ADD COLUMN IF NOT EXISTS texto_sha TEXT; "
                  "ALTER TABLE docs_lidos ADD COLUMN IF NOT EXISTS cabeca TEXT; "
                  "ALTER TABLE docs_lidos ADD COLUMN IF NOT EXISTS corte INTEGER; "
                  "ALTER TABLE docs_lidos ADD COLUMN IF NOT EXISTS chars INTEGER; "
                  "CREATE INDEX IF NOT EXISTS docs_lidos_texto_sha_ix ON docs_lidos (texto_sha, versao)")


_COLUNAS_E8 = {"fatos": ("doc_sha", "pagina", "inicio", "fim", "contexto", "chave", "estagio_versao"),
               "leituras": ("texto_sha", "modelo", "chave", "pecas_nao_lidas", "fatos_verificados", "fatos_falha")}


def verificar_schema(con) -> list[str]:
    falta = []
    for t, cols in _COLUNAS_E8.items():
        tem = {r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s "
                                         "AND table_schema = current_schema()", (t,))}
        falta += [f"{t}.{c}" for c in cols if c not in tem] if tem else [t]
    return falta


def ja_lidos(con, prompt_version: str = PROMPT_VERSION, modelo: str = MODELO) -> set[str]:
    return {r[0] for r in con.execute("SELECT sha FROM docs_lidos WHERE versao = ANY(%s)",
                                      (versoes_lidas(prompt_version, modelo),))}


def saidas_do_processo(con_cap, processo: str) -> list[str]:
    """Os textos de saída do E4/E5 do processo — tudo o que `acervo_do_estagio` pode perguntar a `textos_lidos`."""
    if con_cap is None:                          # legado: o acervo nem consulta `textos_lidos`
        return []
    return [r[0] for r in con_cap.execute("SELECT DISTINCT saida_sha FROM transformacao WHERE processo = %s AND "
                                          "saida_sha IS NOT NULL", (processo,)).fetchall()]


def textos_ja_lidos(con, prompt_version: str = PROMPT_VERSION, modelo: str = MODELO,
                    so: list[str] | None = None) -> dict[str, dict]:
    """texto_sha (saída do E4/E5) → a 1ª leitura dele nesta versão do prompt (sha normalizado, cabeça, corte,
    tamanho e de que processo/documento vieram os fatos). `so`: apenas estes textos — cada job de UM processo baixava a
    tabela inteira pela rede (22/12/2026 medido: 41.770 linhas, 6,6 s da VM-1 e > 95 s do it-campo; filtrado, 0,05 s)."""
    out: dict[str, dict] = {}
    for ts, sha, cab, corte, chars, proc, doc in con.execute(
            "SELECT texto_sha, sha, cabeca, corte, chars, processo, doc_id FROM docs_lidos WHERE versao = ANY(%s) AND "
            "texto_sha IS NOT NULL AND (%s::text[] IS NULL OR texto_sha = ANY(%s::text[])) ORDER BY em, processo, doc_id",
            (versoes_lidas(prompt_version, modelo), so, so)):
        out.setdefault(ts, {"sha": sha, "cabeca": cab, "corte": corte, "chars": chars, "processo": proc,
                            "doc_id": doc})
    return out


def registrar_textos(con, p: "Preparo", lidos: set[str], prompt_version: str = PROMPT_VERSION,
                     modelo: str = MODELO) -> int:
    """O texto aberto agora cujo sha JÁ estava lido (piloto, ou outra saída do E4/E5 com o mesmo texto) ganha o
    texto_sha na linha de `docs_lidos` — sem esperar o modelo: o próximo documento com o mesmo texto não o reabre."""
    n = 0
    for sha, (ts, cab, corte, chars) in p.meta.items():
        if sha in lidos:
            n += con.execute("UPDATE docs_lidos SET texto_sha = %s, cabeca = %s, corte = %s, chars = %s WHERE sha = %s "
                             "AND versao = ANY(%s) AND texto_sha IS NULL",
                             (ts, cab, corte, chars, sha, versoes_lidas(prompt_version, modelo))).rowcount
    return n


def _fatos_do_piloto(con, src: dict, p: "Preparo", r: dict, prompt_version: str, textos) -> list[tuple]:
    """O piloto (22/11/2026) gravou fatos sem sha, página nem posição: o reuso não os achava e a peça ficava «lida» sem
    fato nenhum. Cada um é conferido de novo contra o texto deste documento; só volta o que ancora. `textos()`: os
    documentos do processo com o texto, abertos só quando há o que conferir."""
    proprio = (src["processo"], src["doc_id"]) == (p.processo, r["doc_id"])      # os verificados dele já estão no processo
    linhas = con.execute(
        "SELECT tipo, valor, descricao, citacao, motor, payload_sha FROM fatos WHERE processo = %s AND doc_id = %s AND "
        "doc_sha IS NULL AND versao = %s AND chave IS NULL AND NOT (%s AND estado = %s) ORDER BY id",
        (src["processo"], src["doc_id"], prompt_version, proprio, VERIFICADO)).fetchall()
    d = textos().get(r["doc_id"]) if linhas else None
    if d is None or d["sha"] != _sha_do_original(r["sha"]):
        return []
    out = []
    for t, v, de, c, mt, ps in linhas:
        f = ancorar({"tipo": t, "valor": v, "descricao": de, "citacao": c, "doc_id": r["doc_id"]}, {r["doc_id"]: d}, {})
        if f["estado"] == VERIFICADO:
            out.append((f["tipo"], f["valor"], de, f["citacao"], VERIFICADO, None, mt, ps, f["pagina"], f["inicio"],
                        f["fim"], f["contexto"]))
    return out


def copiar_fatos(con, p: "Preparo", prompt_version: str = PROMPT_VERSION, modelo: str = MODELO, con_cap=None) -> dict:
    """Os fatos ANCORADOS da leitura de origem, regravados para cada documento que reaproveitou o texto: mesmo
    doc_sha, página, offset e citação (o texto é o mesmo), outro processo/documento. Idempotente pela chave."""
    out = {"docs": len(p.reusos), "fatos_copiados": 0, "sem_fatos_ancorados": 0}

    @lru_cache(maxsize=1)
    def textos() -> dict[str, dict]:
        return {d["doc_id"]: {**d, "texto": texto_citavel(d)} for d in acervo(p.processo, con_cap).docs}
    for r in p.reusos:
        src = r["src"]
        if src is None:
            lin = con.execute("SELECT processo, doc_id FROM docs_lidos WHERE sha = %s AND versao = ANY(%s) ORDER BY em "
                              "LIMIT 1", (r["sha"], versoes_lidas(prompt_version, modelo))).fetchone()
            src = {"processo": lin[0], "doc_id": lin[1]} if lin else None
        linhas = con.execute(
            "SELECT tipo, valor, descricao, citacao, estado, motivo, motor, payload_sha, pagina, inicio, fim, contexto "
            "FROM fatos WHERE processo = %s AND doc_id = %s AND doc_sha = %s AND versao = %s AND estado = %s "
            "ORDER BY id", (src["processo"], src["doc_id"], _sha_do_original(r["sha"]), prompt_version, VERIFICADO)).fetchall() \
            if src else []
        if src and not linhas:
            linhas = _fatos_do_piloto(con, src, p, r, prompt_version, textos)
        agora = EV._agora()
        with con.transaction():
            con.execute("DELETE FROM fatos WHERE chave = %s", (r["chave"],))
            con.cursor().executemany(_INS_FATO, [
                (p.processo, r["doc_id"], t, v, de, c, e, mo, mt, prompt_version, ps, agora, _sha_do_original(r["sha"]), pg, ini, fim, ctx,
                 r["chave"], VERSAO) for t, v, de, c, e, mo, mt, ps, pg, ini, fim, ctx in linhas])
        out["fatos_copiados"] += len(linhas)
        out["sem_fatos_ancorados"] += not linhas
    return out


def tabelas_lidas(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT sha FROM tabelas_lidas")}


def leitura_concluida(con, processo: str, chave: str) -> bool:
    """Lida = registrada nesta chave, não fora da porta e sem fatia de JSON inválido (achado 1.13: a "parcial" por
    JSON inválido voltava `ja_lido` e a fatia nunca era relida). A "parcial" do fatiador (tabela/OCR à espera) segue
    concluída: o que falta não entra na chave e muda a chave quando chegar."""
    r = con.execute("SELECT leitura, pecas_nao_lidas FROM leituras WHERE processo = %s AND estagio = %s AND "
                    "versao = %s AND chave = %s", (processo, ESTAGIO_NOME, versao_chave(), chave)).fetchone()
    if r is None or str(r[0] or "").startswith(FORA_DA_PORTA):
        return False
    pecas = r[1] if isinstance(r[1], list) else json.loads(r[1] or "[]")
    return not any(isinstance(x, dict) and x.get("motivo") == MOTIVO_JSON_INVALIDO for x in pecas)


def fatia_gravada(con, chave: str) -> bool:
    return con.execute("SELECT 1 FROM fatos WHERE chave = %s LIMIT 1", (chave,)).fetchone() is not None


_INS_FATO = ("INSERT INTO fatos(processo, doc_id, tipo, valor, descricao, citacao, estado, motivo, motor, versao, "
             "payload_sha, em, doc_sha, pagina, inicio, fim, contexto, chave, estagio_versao) "
             "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)")


def gravar_fatia(con, processo: str, fatia: Fatia, fatos: list[dict], motor: str) -> int:
    """Uma transação: apaga o que houver com a chave da fatia e grava os fatos dela (idempotente)."""
    agora = EV._agora()
    with con.transaction():
        con.execute("DELETE FROM fatos WHERE chave = %s", (fatia.chave,))
        con.cursor().executemany(_INS_FATO, [
            (processo, f["doc_id"], f.get("tipo"), f.get("valor"), f.get("descricao"), f.get("citacao"), f["estado"],
             f.get("motivo"), f.get("motor") or motor, PROMPT_VERSION, _sha(fatia.texto), agora, f.get("doc_sha"), f.get("pagina"),
             f.get("inicio"), f.get("fim"), f.get("contexto"), fatia.chave, VERSAO) for f in fatos])
    return len(fatos)


def concluir(con, p: Preparo, via: str, invalidas: list[Fatia] = ()) -> dict:
    """Registra a leitura do processo (cobertura + peças não lidas) e os documentos lidos. Fatia com resposta
    inválida: os documentos dela entram em `pecas_nao_lidas` e NÃO em `docs_lidos`."""
    pecas = list(p.pecas_nao_lidas) + [{"doc_id": d, "motivo": MOTIVO_JSON_INVALIDO}
                                       for f in invalidas for d in f.docs]
    chaves = [f.chave for f in p.fatias] + [t["chave"] for t in p.telas]
    with con.transaction():
        gravar_telas(con, p)
    cont = dict(con.execute("SELECT estado, count(*) FROM fatos WHERE chave = ANY(%s) GROUP BY estado",
                            (chaves,)).fetchall()) if chaves else {}
    ver, fal = int(cont.get(VERIFICADO, 0)), int(sum(v for k, v in cont.items() if k != VERIFICADO))
    leitura = (f"{FORA_DA_PORTA}: {p.fora_da_porta}" if p.fora_da_porta
               else ("parcial" if invalidas else p.cobertura.get("leitura")))
    ok_inv = {f.chave for f in invalidas}
    agora = EV._agora()
    with con.transaction():
        con.execute(
            "INSERT INTO leituras(processo, estagio, versao, chars_existentes, chars_enviados, fracao, leitura, fatias, "
            "lote, em, texto_sha, modelo, chave, pecas_nao_lidas, fatos_verificados, fatos_falha) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s) "
            "ON CONFLICT (processo, estagio, versao) DO UPDATE SET chars_existentes = excluded.chars_existentes, "
            "chars_enviados = excluded.chars_enviados, fracao = excluded.fracao, leitura = excluded.leitura, "
            "fatias = excluded.fatias, lote = excluded.lote, em = excluded.em, texto_sha = excluded.texto_sha, "
            "modelo = excluded.modelo, chave = excluded.chave, pecas_nao_lidas = excluded.pecas_nao_lidas, "
            "fatos_verificados = excluded.fatos_verificados, fatos_falha = excluded.fatos_falha",
            (p.processo, ESTAGIO_NOME, versao_chave(), p.cobertura.get("chars_existentes"),
             p.cobertura.get("chars_enviados"), p.cobertura.get("fracao"), leitura, len(p.fatias), via, agora,
             p.texto_sha, MODELO, p.chave, json.dumps(pecas, ensure_ascii=False), ver, fal))
        linhas = [(sha, versao_chave(), p.processo, doc, via, agora, *(p.meta.get(sha) or (None,) * 4))
                  for f in p.fatias if f.chave not in ok_inv for sha, doc in f.shas]
        linhas += [(t["sha"], versao_chave(), p.processo, t["doc_id"], t["motor"], agora, *(p.meta.get(t["sha"]) or (None,) * 4))
                   for t in p.telas if t["so_telas"]]
        if linhas:
            con.cursor().executemany("INSERT INTO docs_lidos(sha, versao, processo, doc_id, lote, em, texto_sha, "
                                     "cabeca, corte, chars) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO "
                                     "NOTHING", linhas)
    return {"fatos_verificados": ver, "fatos_falha": fal, "pecas_nao_lidas": len(pecas)}


# ══ 4. leitores (LLM injetável) ════════════════════════════════════════════════════════════════════════════════
@dataclass
class Leitura:
    texto: str
    motor: str                      # proveniência gravada em fatos.motor (ex.: claude-haiku-5-5@assinatura)


Leitor = Callable[[str, str], "Leitura | None"]
RELEITURA = "\n\n[Este trecho já foi lido uma vez e voltou sem nenhum fato. Leia de novo, do início ao fim.]"
_RX_DEVE_TER_FATO = re.compile(r"termo de refer|contrat|aditiv|medi[cç][aã]o|nota fiscal|nfs?-?e\b|danfe|fatura|ordem banc|liquida|empenho|"
                               r"desembolso|atest|ajuste de contas|edital", re.I)
_COMUNS = frozenset("para como pela pelo pelos pelas quando sobre este esta deverá serão entre contrato serviço serviços empresa valor prazo "
                    "data nota processo pagamento total documento contratada contratante objeto".split())


def deveria_ter_fato(fatia: Fatia) -> bool:
    """Peça que sempre tem fato (termo de referência, contrato, medição, NF, OB, NL, atesto…) e texto que se lê. Medido em
    26/12/2026: das 34.995 fatias, 473 voltaram vazias; a maioria é fonte quebrada, binário ou planilha, e reler não ajuda."""
    if not any(_RX_DEVE_TER_FATO.search(d.get("titulo") or "") for d in fatia.docs.values()):
        return False
    palavras = re.findall(r"[a-zà-ú]{4,}", fatia.texto.lower())
    return len(palavras) >= 60 and sum(w in _COMUNS for w in palavras) >= 0.02 * len(palavras)


FATIAS_JUNTAS = 2       # partes do mesmo processo lidas ao mesmo tempo; o teto de `claude` por máquina (JFN_CLAUDE_VAGAS) segue valendo


def motivo_assinatura(con_fluxo=None) -> str | None:
    """Por que NÃO usar a assinatura agora (None = pode): ritmo no PG (porta fechada sem medição) e a contingência
    local (ritmo semanal, limite da conta, kill-switch). "contido" ⇒ motivo."""
    from compliance_agent.fluxo import ritmo
    if con_fluxo is not None:
        m = ritmo.motivo(con_fluxo, TAREFA)
        if m:
            return m
    return ritmo.motivo_local(TAREFA)               # contingência + a exceção do dono (só no escopo do ensaio O8.5)


def leitor_assinatura(con_fluxo=None) -> Leitor:
    """Haiku pela ASSINATURA via gateway (só camada 2: nunca cai na API paga), com trace. Sem ritmo ⇒ None."""
    from compliance_agent.adaptadores.llm import gateway as G

    def ler(sistema: str, texto: str) -> Leitura | None:
        if motivo_assinatura(con_fluxo):
            return None
        try:
            r = G.chamar(TAREFA, [{"role": "system", "content": sistema}, {"role": "user", "content": texto}],
                         prompt_version=PROMPT_VERSION, modelo_pref=MODELO, classe_dado="interno",
                         max_tokens=MAX_TOKENS_SAIDA, timeout=600, so_camadas=[2])
        except (G.SemProvedor, G.OrcamentoEsgotado, G.CamadaForaDaPolitica) as e:
            print(f"fatos: assinatura não leu — {str(e)[:200]}", file=sys.stderr)
            return None
        return Leitura(texto=r.texto, motor=f"{r.modelo or MODELO}@assinatura")
    return ler


def preparar_sem_repagar(con, processo: str, ja_lidos: set[str], tabelas_lidas: set[str], **kw) -> Preparo:
    """`preparar` com a planilha remontada, salvo quando a leitura parou no meio da crua e nela falta ler menos: a chave da
    fatia muda, e a já paga ficaria órfã (25/12/2026: 7.613 fatias de 73 processos). Empate: a remontada."""
    p = preparar(processo, ja_lidos, tabelas_lidas, **kw)
    if any(t["so_telas"] for t in p.telas):      # tirar a tela da fatia muda a chave: leitura parada no meio não se repaga
        ia = preparar(processo, ja_lidos, tabelas_lidas, por_codigo=False, **kw)
        if any(fatia_gravada(con, f.chave) for f in ia.fatias):
            kw["por_codigo"], p = False, ia
    if os.environ.get(ENV_PLANILHA_REMONTADA, "0").strip() != "1" or not any(REMONTADA in sha for f in p.fatias for sha, _ in f.shas):
        return p
    crua = preparar(processo, ja_lidos, tabelas_lidas, crua=True, **kw)
    return min([p, crua], key=lambda x: sum(not fatia_gravada(con, f.chave) for f in x.fatias))


# ══ 5. o processo inteiro (handler) e a conferência (efeito) ═══════════════════════════════════════════════════
class SoSePrecisar(Set):
    """Conjunto que só vai ao banco no primeiro uso. 29/12/2026, medido no PG da VM-2: a lista de lidos (149 mil linhas) era
    baixada 17 vezes por minuto, quase sempre por processo que a porta do E8 devolvia sem ler: 25% de um processador."""

    def __init__(self, carregar):
        self._carregar = carregar

    @functools.cached_property
    def _itens(self) -> set[str]:
        return self._carregar()

    def __contains__(self, x) -> bool:
        return x in self._itens

    def __iter__(self):
        return iter(self._itens)

    def __len__(self) -> int:
        return len(self._itens)


class LidosDoBanco(Set):
    """Os já lidos, perguntados só pelos textos do processo. 1º/01/2027, medido: sete leituras ao mesmo tempo baixando a tabela inteira
    (232 mil linhas, 390 MB) para consultar dezenas de documentos; 9.117 vezes em 3 dias, 4 horas do banco."""

    def __init__(self, con):
        self._con, self._sabe = con, {}

    def perguntar(self, shas) -> None:
        novos = list(dict.fromkeys(s for s in shas if s not in self._sabe))
        for i in range(0, len(novos), 2000):
            ha = {r[0] for r in self._con.execute("SELECT sha FROM docs_lidos WHERE sha = ANY(%s) AND versao = ANY(%s)",
                                                  (novos[i:i + 2000], versoes_lidas(PROMPT_VERSION, MODELO)))}
            self._sabe.update((s, s in ha) for s in novos[i:i + 2000])

    def __contains__(self, x) -> bool:
        self.perguntar([x])
        return self._sabe[x]

    def __iter__(self):
        return iter(ja_lidos(self._con))

    def __len__(self) -> int:
        return len(ja_lidos(self._con))


def ler_processo(con, processo: str, leitor: Leitor, via: str = "assinatura", con_cap=None) -> dict:
    lidos = LidosDoBanco(con)
    p = preparar_sem_repagar(con, processo, lidos, SoSePrecisar(lambda: tabelas_lidas(con)), con_cap=con_cap,
                             textos_lidos=textos_ja_lidos(con, so=saidas_do_processo(con_cap, processo)))
    registrar_textos(con, p, lidos)
    base = {"processo": processo, "chave": p.chave, "versao": versao_chave(), "estagio_versao": VERSAO,
            "fatias": [f.chave for f in p.fatias] + [r["chave"] for r in p.reusos] + [t["chave"] for t in p.telas],
            "fatias_lidas_agora": 0,
            "fatos_gravados": 0, "fonte_texto": p.fonte_texto}
    if p.fora_da_porta:
        # 4/12/2026: o motivo por documento ficava só em memória — 267 jobs diziam «não confere» sem dizer qual nem por quê
        pend = list(p.pecas_nao_lidas or [])
        return {**base, **concluir(con, p, via), "fora_da_porta": p.fora_da_porta, "ja_lido": False,
                "pendencias": pend[:5], "pendencias_por_motivo": dict(Counter(str(x.get("motivo")) for x in pend))}
    if leitura_concluida(con, processo, p.chave):
        return {**base, "ja_lido": True}
    # sem fatia (tudo já lido pelo sha, ou à espera): a cobertura é registrada sem chamar o modelo. Tabela: o leitor
    # por CÓDIGO é o `leitura_integral.ler_tabelas` (à parte); até ele rodar, a peça fica em `pecas_nao_lidas`.
    invalidas: list[Fatia] = []
    faltam = [f for f in p.fatias if not fatia_gravada(con, f.chave)]
    with ThreadPoolExecutor(FATIAS_JUNTAS) as ex:
        for i in range(0, len(faltam), FATIAS_JUNTAS):      # em blocos: o que foi lido é gravado antes de seguir ou de parar
            bloco = faltam[i:i + FATIAS_JUNTAS]
            sem_cota = None
            for f, r in zip(bloco, list(ex.map(lambda f: leitor(sistema(), f.texto), bloco))):
                if r is None:
                    sem_cota = sem_cota or f
                    continue
                fatos = interpretar(r.texto, f.docs, f.mapa)
                base["fatias_lidas_agora"] += 1
                if fatos == [] and deveria_ter_fato(f):          # uma vez só; o texto muda para não voltar a mesma resposta da memória
                    if (r2 := leitor(sistema(), f.texto + RELEITURA)) is not None:
                        r, fatos = r2, interpretar(r2.texto, f.docs, f.mapa) or []
                    base["fatias_relidas"] = base.get("fatias_relidas", 0) + 1
                    base["relidas_com_fato"] = base.get("relidas_com_fato", 0) + bool(fatos)
                if fatos is None:
                    invalidas.append(f)
                    continue
                gravar_fatia(con, processo, f, fatos, r.motor)
            if sem_cota is not None:
                raise SemCota(f"{processo}: leitor sem cota na fatia {sem_cota.idx} — {base['fatias_lidas_agora']} fatia(s) "
                              "gravada(s); o processo NÃO foi marcado como lido")
    base["reuso"] = copiar_fatos(con, p, con_cap=con_cap)
    fim = concluir(con, p, via, invalidas)
    base["fatos_gravados"] = int(con.execute("SELECT count(*) FROM fatos WHERE chave = ANY(%s)",
                                             (base["fatias"],)).fetchone()[0]) if base["fatias"] else 0
    return {**base, **fim, "ja_lido": False, "fracao": p.cobertura.get("fracao"),
            "fatias_invalidas": [f.chave for f in invalidas]}


def conferir(con, efeito: dict, amostra: int = AMOSTRA_EFEITO, con_cap=None) -> dict:
    """Conferência INDEPENDENTE do que `ler_processo` declarou (lê o PG e o acervo, não a palavra do handler). O
    texto é relido da MESMA fonte declarada (`fonte_texto`): saída do E4/E5 (`con_cap`) ou o legado."""
    proc, chave = efeito.get("processo"), efeito.get("chave")
    r = con.execute("SELECT leitura FROM leituras WHERE processo = %s AND estagio = %s AND versao = %s AND chave = %s",
                    (proc, ESTAGIO_NOME, versao_chave(), chave)).fetchone()
    out = {"leitura_no_pg": r is not None, "recontados": None, "amostra": 0, "divergentes": []}
    if efeito.get("fora_da_porta"):
        por = efeito.get("pendencias_por_motivo") or {}
        out["motivo"] = (f"fora da porta do E8: {efeito['fora_da_porta']} — nada lido; não é feito (volta quando a "
                         "fonte mudar)" + (f"; por motivo: {json.dumps(por, ensure_ascii=False)[:300]}" if por else ""))
        # 29/11/2026 (dono): espera do texto (OCR/captura) não é falha — o supervisor adia sem gastar tentativa
        out["esperando_texto"] = True
    if r is None or efeito.get("ja_lido") or efeito.get("fora_da_porta"):
        return out
    fatias = list(efeito.get("fatias") or [])
    out["recontados"] = int(con.execute("SELECT count(*) FROM fatos WHERE chave = ANY(%s)",
                                        (fatias,)).fetchone()[0]) if fatias else 0
    linhas = con.execute("SELECT id, doc_id, doc_sha, inicio, fim, citacao FROM fatos WHERE chave = ANY(%s) "
                         "AND estado = %s", (fatias, VERIFICADO)).fetchall() if fatias else []
    sorteio = random.Random(chave).sample(linhas, min(amostra, len(linhas)))
    docs = {}
    if sorteio:
        if efeito.get("fonte_texto") == FONTE_ESTAGIO:
            if con_cap is None:
                raise ErroPermanente(f"{proc}: efeito declara o texto do estágio e a conferência não tem o PG da "
                                     "captura")
            ac = acervo_do_estagio(con_cap, proc)
            docs = {d["doc_id"]: d for d in (ac.docs if ac is not None else [])}
        else:
            docs = {d["doc_id"]: d for d in LI._docs(pasta_do(proc))}
    for fid, doc, sha, ini, fim, cit in sorteio:
        d = docs.get(doc)
        if d is None or d["sha"] != sha or texto_citavel(d)[ini:fim] != cit:
            out["divergentes"].append(fid)
    out["amostra"] = len(sorteio)
    return out


def _efeito_ok(efeito: dict, c: dict) -> bool:
    if not c["leitura_no_pg"]:
        return False
    if efeito.get("fora_da_porta"):              # achado 1.13: sem leitura não é "feito" (falhou_efeito com motivo)
        return False
    if efeito.get("ja_lido"):
        return True
    return c["recontados"] == efeito.get("fatos_gravados") and not c["divergentes"]


def _payload(payload: dict) -> str:
    proc = str(payload.get("processo") or "").strip()
    if not proc:
        raise ErroPermanente("payload sem 'processo'")
    return proc


def _conectar_captura(payload: dict):
    """O PG da captura (E2–E7: `documentos`, `versoes`, `transformacao`, `ocr_conferencia`) — o esquema vem de
    `JFN_CAPTURA_ESQUEMA` (ou `payload.esquema_captura`), o mesmo DSN dos fatos."""
    from compliance_agent.aplicacao.estagios import texto as T
    return T.conectar(payload.get("dsn"), payload.get("esquema_captura"))


PEDE_CAPTURA = (SEM_CAPTURA, "documentos faltando na captura")
CAPTURA_REPEDIDA_S = 6 * 3600       # captura que terminou há menos que isto não é repedida (sem laço com o E3)


def pedir_captura(cf, processo: str, fora_da_porta: str | None, *, grafo=None) -> str | None:
    """O E8 barrado por captura ausente/incompleta PEDE o E3 do processo (18/12/2026: 29 de 30 perícias novas
    esperavam um processo sem nenhuma captura na fila — nunca andariam). Contrato do yaml (`E3`); idempotente pela
    chave `capturar:<processo>`: na fila/rodando/quarentena fica como está; terminada há menos de
    `CAPTURA_REPEDIDA_S`, não repete. Devolve o que fez ('pedida' / 'reaberta') ou None."""
    if fora_da_porta not in PEDE_CAPTURA:
        return None
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    chave = f"capturar:{processo}"
    r = cf.execute("SELECT estado, extract(epoch FROM now() - concluido_em) FROM jobs WHERE chave = %s",
                   (chave,)).fetchone()
    if r is not None and (r[0] not in ("feito", "falhou_efeito") or (r[1] is not None and r[1] < CAPTURA_REPEDIDA_S)):
        return None
    g = grafo or G.carregar_grafo_cache()
    ek = next(k for k, e in g.estagios.items() if e.tipo == "capturar")
    c = g.contrato_do_estagio(ek)
    pay = {**g.payload_do_estagio(ek), "processo": processo, "pedido_por": f"fatos: {fora_da_porta}"}
    fila.enfileirar(cf, "capturar", chave, pay, prioridade=c["prioridade"], recursos=c["recursos"], volta=c["volta"],
                    no_preferido=c["no_preferido"], correlation_id=f"fatos:{processo}", reabrir=True)
    cf.commit()
    return "reaberta" if r is not None else "pedida"


def _handler(payload: dict, ctx: Contexto) -> Resultado:
    processo = _payload(payload)
    pg = conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        from compliance_agent.fluxo import fila
        cap = _conectar_captura(payload)
        try:
            cf = fila.conectar()
            try:
                r = ler_processo(pg, processo, leitor_assinatura(cf), via="assinatura", con_cap=cap)
                if (pedido := pedir_captura(cf, processo, r.get("fora_da_porta"))):
                    r["captura_pedida"] = pedido
            finally:
                cf.close()
        finally:
            cap.close()
    finally:
        pg.close()
    novos = r.get("fatos_gravados") and r.get("fatias_lidas_agora")
    return Resultado(efeito=r, eventos=[{"fonte": "fatos", "tipo": "mudou", "chave": processo}] if novos else [])


def _efeito(payload: dict, ctx: Contexto, resultado: Resultado) -> bool:
    pg = conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        cap = _conectar_captura(payload)
        try:
            c = conferir(pg, resultado.efeito, con_cap=cap)
        finally:
            cap.close()
    finally:
        pg.close()
    resultado.efeito["conferencia"] = c
    return _efeito_ok(resultado.efeito, c)


ESTAGIO = Estagio(handler=_handler, efeito=_efeito, recursos=["llm"], prioridade=45)


# ══ 6. ordem única (OB paga desc + cota Couto 50%) ═════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Candidato:
    processo: str                   # como no acervo ('020001/000354/2025') ou 'SEI-<chave>' sem acervo
    chave: str                      # ob_processo.chave_processo
    ob_paga: float
    couto: bool
    capturado: bool


def abrir_fonte(caminho: str | Path | None = None) -> sqlite3.Connection:
    p = Path(caminho or os.environ.get(ENV_FONTE) or fonte_coleta.caminho())
    if not p.exists():
        raise ErroPermanente(f"fonte só-leitura ausente: {p}")
    wal = Path(f"{p}-wal")
    if wal.exists() and wal.stat().st_size:      # base VIVA: `immutable` ignora o WAL e lê páginas de épocas diferentes
        return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=60)      # (23/12/2026: «malformed» com a base íntegra)
    return sqlite3.connect(f"file:{p}?mode=ro&immutable=1", uri=True)


def ob_paga_por_processo(fonte: sqlite3.Connection) -> dict[str, tuple[float, bool]]:
    """chave do processo → (R$ de OB PAGA no SIAFE, tem OB paga emitida no período Couto). Régua canônica do pago.
    Processo sem OB própria vale o que o EMPENHO dele pagou em outros processos (`ob_processo.pagos_por_empenho`) ou, sem empenho
    ligado, o que a observação da OB diz ser despesa dele (`ob_processo.pagos_por_observacao`)."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.governo_couto import INICIO
    from compliance_agent.ob_processo import _JUNTA_OBSERVACAO, processo_da_observacao
    from compliance_agent.ob_processo import chave_processo as cp
    iso = "substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2)"
    out: dict[str, tuple[float, bool]] = {}
    for proc, v, ult in fonte.execute(f"SELECT processo, SUM(valor), MAX({iso}) FROM ob_orcamentaria_siafe "
                                      f"WHERE {ob_paga_sql(fonte)} GROUP BY processo"):
        k = cp(proc or "")
        if k:
            v0, c0 = out.get(k, (0.0, False))
            out[k] = (v0 + float(v or 0.0), c0 or bool(ult and ult >= INICIO))
    try:
        outros = fonte.execute(
            f"SELECT e.processo, SUM(o.valor), MAX({iso.replace('data_emissao', 'o.data_emissao')}) FROM ne_siafe e "
            "JOIN nl_siafe n ON n.ne = e.numero AND n.ug_emitente = e.ug_emitente "
            "JOIN ob_orcamentaria_siafe o ON o.nl = n.numero AND o.ug_emitente = n.ug_emitente "
            f"WHERE {ob_paga_sql(fonte, 'o')} GROUP BY e.processo").fetchall()
    except sqlite3.OperationalError:                      # base de teste sem empenho ou liquidação
        outros = []
    indiretos: dict[str, tuple[float, bool]] = {}
    for proc, v, ult in outros:
        k = cp(proc or "")
        if k and k not in out:
            v0, c0 = indiretos.get(k, (0.0, False))
            indiretos[k] = (v0 + float(v or 0.0), c0 or bool(ult and ult >= INICIO))
    ditos: dict[str, tuple[float, bool]] = {}
    try:
        linhas = fonte.execute(f"SELECT DISTINCT o.numero_ob, o.ug_emitente, o.processo, o.valor, {iso.replace('data_emissao', 'o.data_emissao')}, "
                               f"b.observacao FROM {_JUNTA_OBSERVACAO} WHERE b.observacao LIKE '%/______/20__%' AND (coalesce(o.processo, '') = '' OR instr(b.observacao, substr(o.processo, 5)) = 0) AND {ob_paga_sql(fonte, 'o')}")
        for _ob, _ug, proc, v, ult, texto in linhas:
            k = processo_da_observacao(texto, proc)
            if k and k not in out and k not in indiretos:
                v0, c0 = ditos.get(k, (0.0, False))
                ditos[k] = (v0 + float(v or 0.0), c0 or bool(ult and ult >= INICIO))
    except sqlite3.OperationalError:                      # base de teste sem o espelho do Portal
        ditos = {}
    return {**ditos, **indiretos, **out}


def pastas_por_chave() -> dict[str, str]:
    from compliance_agent.ob_processo import chave_processo as cp
    out = {}
    for m in EV.ARQUIVO.glob("*/manifest.json"):
        proc = m.parent.name.replace("_", "/")
        k = cp(proc)
        if k:
            out.setdefault(k, proc)
    return out


def ordem(valores: dict[str, tuple[float, bool]], pastas: dict[str, str], fracao_couto: float = 0.5,
          so_couto: bool = False) -> list[Candidato]:
    """A fila do E8 na ordem única (`fluxo.prioridade.ordenar`): OB paga maior antes, com ⌈n·50%⌉ processos do
    período Couto em todo prefixo. Só processo com OB paga entra; a posição na árvore nunca conta."""
    from compliance_agent.fluxo.prioridade import Sinais, ordenar
    cands = [Candidato(processo=pastas.get(k, f"SEI-{k}"), chave=k, ob_paga=v, couto=c, capturado=k in pastas)
             for k, (v, c) in valores.items() if v > 0 and (c or not so_couto)]
    return ordenar(cands, lambda x: Sinais(ob_paga=x.ob_paga, couto=x.couto), fracao_couto=fracao_couto)


# ══ 7. projeção de custo (não gasta) ═══════════════════════════════════════════════════════════════════════════
def precos_haiku() -> dict:
    """Preço oficial em US$/MTok de `config/llm_precos.yaml` (conferido na página oficial; data no próprio YAML)."""
    from compliance_agent.adaptadores.llm import gateway as G
    tab = G.precos()
    m = dict((tab.get("modelos") or {})[MODELO])
    m["desconto_lote"] = float(tab.get("desconto_lote") or 1.0)
    m["fonte"] = tab.get("fonte")
    return m


def custo_fatia(tokens_in: int, tokens_out: int, tokens_sistema: int, *, lote: bool, cache: bool,
                pr: dict) -> float:
    """US$ de uma fatia. Prompt > limiar ⇒ a requisição inteira na faixa longa (regra da página oficial)."""
    faixa = pr["longo"] if tokens_in + tokens_sistema > int(pr.get("longo_acima_de_tokens") or 10**12) else pr
    entrada = tokens_in * faixa["entrada"]
    sist = tokens_sistema * (faixa["cache_leitura"] if cache else faixa["entrada"])
    usd = (entrada + sist + tokens_out * faixa["saida"]) / 1e6
    return usd * (pr["desconto_lote"] if lote else 1.0)


def estimar(fatias_textos: list[str], *, saida_por_fatia: int, pr: dict, fator_real: float = LI.FATOR_REAL) -> dict:
    """Tokens pela régua conservadora da casa (2,5 car./token) × o fator medido real÷projetado; US$ com e sem lote e
    com e sem cache do sistema. `saida_por_fatia` = tokens de saída esperados (o pior caso é `MAX_TOKENS_SAIDA`)."""
    from compliance_agent.llm import claude_api as C
    ts = int(C._tokens_aprox(SISTEMA) * fator_real)
    tin = [int(C._tokens_aprox(t) * fator_real) for t in fatias_textos]
    out = {"fatias": len(tin), "tokens_entrada": sum(tin) + ts * len(tin), "tokens_saida": saida_por_fatia * len(tin)}
    for nome, lote, cache in (("usd_lote", True, False), ("usd_lote_cache", True, True), ("usd_sem_lote", False, False)):
        out[nome] = round(sum(custo_fatia(t, saida_por_fatia, ts, lote=lote, cache=cache, pr=pr) for t in tin), 6)
    return out


def projetar_universo(fonte: sqlite3.Connection, lidos: set[str], tabs: set[str], limite: int = 0) -> dict:
    """O universo-alvo do plano (§6 "E8 destravado"): processos com OB PAGA do período Couto ainda não lidos. Lê o
    acervo e conta; NÃO chama modelo nem grava nada. Processo sem acervo entra como 'a capturar' (a projeção de
    tokens dele é a média dos capturados que vão ao modelo — declarada como projeção, nunca como medida)."""
    pr = precos_haiku()
    fila = ordem(ob_paga_por_processo(fonte), pastas_por_chave(), so_couto=True)
    r = {"universo": len(fila), "ob_paga_universo": round(sum(c.ob_paga for c in fila), 2), "capturados": 0,
         "a_capturar": 0, "fora_da_porta": {}, "ja_lidos": 0, "a_ler": 0, "textos": [], "chars_a_ler": 0}
    for c in fila[: limite or None]:
        if not c.capturado:
            r["a_capturar"] += 1
            continue
        r["capturados"] += 1
        try:
            p = preparar(c.processo, lidos, tabs)
        except (OSError, ValueError) as e:
            r["fora_da_porta"][f"ilegível ({type(e).__name__})"] = r["fora_da_porta"].get(
                f"ilegível ({type(e).__name__})", 0) + 1
            continue
        if p.fora_da_porta:
            r["fora_da_porta"][p.fora_da_porta] = r["fora_da_porta"].get(p.fora_da_porta, 0) + 1
        elif not p.fatias:
            r["ja_lidos"] += 1
        else:
            r["a_ler"] += 1
            r["textos"] += [f.texto for f in p.fatias]
            r["chars_a_ler"] += sum(len(f.texto) for f in p.fatias)
    textos = r.pop("textos")
    r["medido"] = {"esperado_1500": estimar(textos, saida_por_fatia=1500, pr=pr),
                   "pior_caso": estimar(textos, saida_por_fatia=MAX_TOKENS_SAIDA, pr=pr)}
    r["precos"] = {k: pr[k] for k in ("entrada", "saida", "cache_leitura")} | {"desconto_lote": pr["desconto_lote"],
                                                                              "fonte": pr["fonte"]}
    return r


# ══ 8. Batch Haiku (piloto e volume)═══════════════════════════════════════════════════════════════════════════
def lote_enviar(con, processos: list[str], teto_usd: float, enviar: bool) -> dict:
    """Prepara as fatias ainda não gravadas, IMPRIME a estimativa (pior caso = saída no teto) e só envia com
    `enviar=True`, pior caso ≤ `teto_usd` e dentro do teto mensal do gateway. O `claude_api.enviar_lote` ainda passa
    pelo livro-caixa dele (baldes, teto do ciclo) e pode recusar — a recusa é impressa, nunca contornada."""
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.llm import claude_api as C
    lidos, tabs, txt = ja_lidos(con), tabelas_lidas(con), textos_ja_lidos(con)
    itens, mapas, resumo = [], {}, {"processos": 0, "fatias": 0, "fora_da_porta": 0, "ja_lidos": 0}
    cap = _conectar_captura({})   # 18/12/2026: sem o PG da captura o preparo caía no legado — «sem acervo» em 36/36
    for proc in processos:
        p = preparar_sem_repagar(con, proc, lidos, tabs, con_cap=cap, textos_lidos=txt)
        if p.fora_da_porta:
            resumo["fora_da_porta"] += 1
            print(f"fora da porta: {proc} — {p.fora_da_porta}", file=sys.stderr)
            continue
        if leitura_concluida(con, proc, p.chave):
            resumo["ja_lidos"] += 1
            continue
        resumo["processos"] += 1
        for f in p.fatias:
            if fatia_gravada(con, f.chave):
                continue
            cid = f.chave[:40]
            itens.append((cid, f.texto))
            mapas[cid] = {"processo": proc, "chave": f.chave, "chave_processo": p.chave, "mapa": f.mapa}
    pr = precos_haiku()
    textos = [t for _, t in itens]
    pior = estimar(textos, saida_por_fatia=MAX_TOKENS_SAIDA, pr=pr)
    esperado = estimar(textos, saida_por_fatia=1500, pr=pr)
    orc = G.estado_orcamento()
    resumo.update({"fatias": len(itens), "usd_pior_caso_lote": pior["usd_lote"], "usd_esperado_lote":
                   esperado["usd_lote"], "teto_usd": teto_usd, "gateway_mes": orc, "precos": pr["fonte"]})
    print(json.dumps(resumo, ensure_ascii=False, default=str))
    if not enviar or not itens:
        return resumo
    if pior["usd_lote"] > teto_usd:
        resumo["recusa"] = f"pior caso US$ {pior['usd_lote']:.4f} > teto pedido US$ {teto_usd:.2f}"
        return resumo
    if orc["gasto_usd"] + orc["reservado_usd"] + pior["usd_lote"] > orc["corte_usd"]:
        resumo["recusa"] = "teto mensal do gateway: passaria do corte de 85%"
        return resumo
    lote = C.enviar_lote(TAREFA, itens, sistema=SISTEMA, modelo=MODELO, max_tokens=MAX_TOKENS_SAIDA)
    if not lote:
        resumo["recusa"] = f"claude_api recusou: {C.ultimo_motivo}"
        return resumo
    DIR_LOTES.mkdir(parents=True, exist_ok=True)
    (DIR_LOTES / f"{lote}.json").write_text(json.dumps(mapas, ensure_ascii=False), encoding="utf-8")
    resumo["lote"] = lote
    return resumo


def processos_da_fila(n: int) -> list[str]:
    """Os `n` primeiros processos com job `fatos` na fila, na ordem do motor (prioridade: Couto e urgentes primeiro).
    17/12/2026 (dono: «faz mais barato com batch o que puder»): o envio em lote passa a sair da própria fila."""
    from compliance_agent.fluxo.fila import conectar as conectar_fila
    c = conectar_fila()
    try:
        return [r[0] for r in c.execute(
            "SELECT payload->>'processo' FROM jobs WHERE tipo = 'fatos' AND estado = 'fila' "
            "AND coalesce(payload->>'processo', '') <> '' ORDER BY prioridade, disponivel_em, id LIMIT %s", (n,))]
    finally:
        c.close()


def lote_colher(con) -> list[dict]:
    """Colhe os lotes prontos: cada resposta é ancorada na fatia REFEITA do acervo (mesma chave ⇒ mesmo texto; chave
    diferente = o acervo mudou ⇒ a resposta é descartada, nunca ancorada em texto que o modelo não viu)."""
    from compliance_agent.llm import claude_api as C
    saidas = []
    for arq in sorted(DIR_LOTES.glob("*.json")):
        lote = arq.stem
        saida = C.colher_lote(lote)
        if saida is None:
            saidas.append({"lote": lote, "estado": "em curso"})
            continue
        mapas = json.loads(arq.read_text(encoding="utf-8"))
        lidos, tabs, txt = ja_lidos(con), tabelas_lidas(con), textos_ja_lidos(con)
        cap = _conectar_captura({})   # a MESMA porta do envio: mesma fatia, mesma chave
        por_proc: dict[str, list[str]] = {}
        for cid, info in mapas.items():
            por_proc.setdefault(info["processo"], []).append(cid)
        r = {"lote": lote, "gravadas": 0, "descartadas": 0, "invalidas": 0, "processos_concluidos": 0}
        for proc, cids in por_proc.items():
            p = preparar_sem_repagar(con, proc, lidos, tabs, con_cap=cap, textos_lidos=txt)
            fat = {f.chave: f for f in p.fatias}
            invalidas = []
            for cid in cids:
                f = fat.get(mapas[cid]["chave"])
                if f is None or saida.get(cid) is None:
                    r["descartadas"] += 1
                    continue
                fatos = interpretar(saida[cid], f.docs, mapas[cid]["mapa"])
                if fatos is None:
                    r["invalidas"] += 1
                    invalidas.append(f)
                    continue
                gravar_fatia(con, proc, f, fatos, f"{MODELO}{C.SUFIXO_API}-lote")
                r["gravadas"] += 1
            if p.chave and all(fatia_gravada(con, f.chave) or f in invalidas for f in p.fatias):
                concluir(con, p, f"lote:{lote}", invalidas)
                r["processos_concluidos"] += 1
        arq.rename(arq.with_suffix(".colhido"))
        saidas.append(r)
    return saidas


# ══ CLI ════════════════════════════════════════════════════════════════════════════════════════════════════════
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="E8 fatos (O6.3)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("schema")
    s.add_argument("acao", choices=("aplicar", "verificar"))
    o = sub.add_parser("ordem")
    o.add_argument("--limite", type=int, default=30)
    o.add_argument("--fonte")
    o.add_argument("--so-couto", action="store_true")
    pj = sub.add_parser("projetar")
    pj.add_argument("--fonte")
    pj.add_argument("--limite", type=int, default=0)
    pj.add_argument("--saida")
    le = sub.add_parser("ler")
    le.add_argument("--processo", required=True)
    lt = sub.add_parser("lote")
    lt.add_argument("acao", choices=("enviar", "colher"))
    lt.add_argument("--processos", help="arquivo com um processo por linha (enviar)")
    lt.add_argument("--da-fila", type=int, default=0, help="enviar: os N primeiros processos da fila do E8 (prioridade)")
    lt.add_argument("--teto-usd", type=float, default=2.0)
    lt.add_argument("--enviar", action="store_true", help="sem isto, só imprime a estimativa")
    a = ap.parse_args(argv)
    if a.cmd == "ordem":
        fonte = abrir_fonte(a.fonte)
        try:
            fila = ordem(ob_paga_por_processo(fonte), pastas_por_chave(), so_couto=a.so_couto)
        finally:
            fonte.close()
        for c in fila[: a.limite]:
            print(json.dumps({"processo": c.processo, "ob_paga": round(c.ob_paga, 2), "couto": c.couto,
                              "capturado": c.capturado}, ensure_ascii=False))
        return 0
    con = conectar()
    try:
        if a.cmd == "projetar":            # só lê: PG (docs_lidos/tabelas_lidas), fonte imutável e acervo
            fonte = abrir_fonte(a.fonte)
            try:
                r = projetar_universo(fonte, ja_lidos(con), tabelas_lidas(con), a.limite)
            finally:
                fonte.close()
            txt = json.dumps(r, ensure_ascii=False, default=str)
            if a.saida:
                Path(a.saida).write_text(txt, encoding="utf-8")
            print(txt)
            return 0
        if a.cmd == "schema":
            if a.acao == "aplicar":
                aplicar_schema(con)
            falta = verificar_schema(con)
            print(json.dumps({"esquema": esquema_vigente(), "ok": not falta, "faltando": falta}, ensure_ascii=False))
            return 0 if not falta else 1
        if a.cmd == "lote":
            if a.acao == "colher":
                print(json.dumps(lote_colher(con), ensure_ascii=False))
                return 0
            procs = (processos_da_fila(a.da_fila) if a.da_fila else
                     [ln.strip() for ln in Path(a.processos).read_text(encoding="utf-8").splitlines() if ln.strip()])
            r = lote_enviar(con, procs, a.teto_usd, a.enviar)
            if r.get("recusa"):
                print(f"fatos: lote NÃO enviado — {r['recusa']}", file=sys.stderr)
                return 1
            return 0
        payload = {"processo": a.processo}
        ctx = Contexto(no=os.environ.get("JFN_NO", "cli"), tipo="fatos", chave=f"fatos:{a.processo}", ficha=0,
                       tentativa=1)
        res = _handler(payload, ctx)
        ok = _efeito(payload, ctx, res)
        print(json.dumps(res.efeito, ensure_ascii=False, default=str))
        if not ok:
            print("fatos: EFEITO NÃO CONFERIDO", file=sys.stderr)
            return 1
        print(f"fatos: {res.efeito.get('fatos_gravados', 0)} fato(s) conferido(s) em {esquema_vigente()}.fatos "
              f"({a.processo})")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
