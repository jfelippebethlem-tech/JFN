# -*- coding: utf-8 -*-
"""FUNDAMENTO do framework de detectores de corrupção em licitações (§1 do spec V2 do dono).

Arquitetura para IA FRACA (manual V2, `~/vault/notas/detectores-corrupcao-licitacoes-v2.md`): cada red flag é
decomposta em (a) REGRAS OBJETIVAS computáveis em código determinístico e (b) avaliações subjetivas convertidas
em RUBRICAS FECHADAS de 3-4 níveis com citação literal obrigatória. O LLM extrai e classifica (âncora, nunca
valor contínuo); o CÓDIGO compara e pontua. Separação de papéis inegociável: **limiar numérico fica no código,
nunca no prompt do LLM**.

HONESTIDADE JFN (cláusula absoluta): indício ≠ acusação; presunção de regularidade; `INDISPONÍVEL`/`nao_avaliavel`
≠ 0; nunca inventar número. Score é indício INTERNO (não nota pública). Tudo que toca o LLM degrada honesto: se
o LLM cai, o detector marca `nao_avaliavel` no campo afetado e NUNCA quebra nem fabrica.

Camadas (spec §1.1): 1.Extração · 2.Regras objetivas (código puro) · 3.Avaliação subjetiva (LLM rubrica fechada)
· 4.Agregação + verificador adversarial. Score padronizado [0,1] com ÂNCORAS fixas (§1.2). Schema de saída fixo
(§1.4) em `ResultadoDetector`. Convergência multiplicativa (§7.2): `score_processo = 1 − Π(1 − w·s)`.


MAPA DOS DETECTORES → O QUE O JFN JÁ TEM (para os próximos plugarem REUSANDO, sem duplicar)
============================================================================================
Convenção: ✅ já coberto (reusar) · 🟡 parcial (base existe, falta o card do detector) · ⬜ a construir.
Os módulos citados vivem em `compliance_agent/`.

  FASE DE PLANEJAMENTO
  P1  Especificação dirigida / marca disfarçada ...... ✅ (`detectores/p1_especificacao_dirigida.py`) · base: `direcionamento_cerebro` (cérebro edital+ata) +
                                                          `precos_extract` (extrai requisitos do TR)
  P2  Cotações combinadas (orçamentos fachada) ....... ✅ (`detectores/p2_cotacoes_combinadas.py`) · base: `precos_extract.sobrepreco_interno` (CV das cotações)
                                                          + `rede_societaria`/`relacoes` (vínculo cotantes)
  P3  Sobrepreço na estimativa ....................... ✅ `precos_extract` + `sobrepreco.py` + `anomalias.py`
  P4  Fracionamento de despesa ....................... ✅ `detectores/p4_fracionamento.py` (ESTE pacote)
  P5  Emergência fabricada ......................... ✅ (`detectores/p5_emergencia_fabricada.py`)

  FASE DE EDITAL
  E1  Barreira de entrada (qualificação) ............. ✅ (`detectores/e1_barreira.py`) · base: `direcionamento_cerebro` (exigências restritivas/atestado)
  E2  Publicidade e prazos minimizados ............. ✅ (`detectores/e2_prazos.py`)
  E3  Lote-pacote (agregação anticompetitiva) ...... ✅ (`detectores/e3_lote_pacote.py`)
  E4  Visita técnica como filtro ................... ✅ (`detectores/e4_visita_tecnica.py`)
  E5  Edital iterado (republicações dirigidas) ..... ✅ (`detectores/e5_edital_iterado.py`)
  E6  Pontuação técnica dirigida ..................... ✅ (`detectores/e6_pontuacao_dirigida.py`) · base: `direcionamento_cerebro` (matriz/cascata de julgamento)

  FASE DE JULGAMENTO (conluio — estatístico, exige série)
  J1  Rodízio de vencedores .......................... ✅ `grafo_cartel.concentracao_por_grupo` (HHI/grupo) +
                                                          `rodizio_temporal` (runs/alternância)
  J2  Propostas de cobertura (screens de preço) ...... ✅ (`detectores/j2_propostas_cobertura.py`) · base: `anomalias.py` (Benford/dispersão); falta CV/RD/DIFFP
  J3  Desconto anômalo ............................... ✅ (`detectores/j3_desconto_anomalo.py`) · base: `anomalias.py` / `sobrepreco.py` (desconto vs baseline)
  J4  Supressão de propostas / licitante único ....... ✅ (`detectores/j4_supressao_propostas.py`) · base: `rodizio_temporal` (perdedora profissional)
  J5  Digitais compartilhadas (metadados) .......... ✅ (`detectores/j5_digitais_compartilhadas.py`)
  J6  Subcontratação cruzada / consórcio ............. ✅ (`detectores/j6_subcontratacao_cruzada.py`) · base: `rede_societaria`/`grafo_cartel.socios_compartilhados`
  J7  Inabilitação seletiva (dois pesos) ............. ✅ (`detectores/j7_inabilitacao_seletiva.py`) · base: `direcionamento_cerebro` (lê a ata de julgamento)

  PERFIL DO CONTRATADO
  C1  CNPJ recém-nascido ............................. 🟡 `fornecedor` enrich (idade CNPJ) — ver `enrichers/`
  C2  Estrutura incompatível com o objeto ............ 🟡 `verificacao_endereco` (sede real) + capital social
  C3  Atividade (CNAE) incompatível .................. 🟡 enrich CNAE (BrasilAPI) em `enrich/`/`enrichers/`
  C4  Quadro societário suspeito (laranjas) .......... ✅ `grafo_cartel.cartel_com_qsa` + `rede_societaria` +
                                                          `relacoes` + `resolucao_cpf` (QSA/grafo/homonímia)
  C5  Reencarnação de empresa sancionada ............. ✅ `lex_sancoes` (CEIS/CNEP/inidôneos TCU) + QSA histórico
  C6  Vínculo político-financeiro (doações) .......... ✅ `grafo_poder` + tabela `doacoes_eleitorais` (TSE)

  EXECUÇÃO
  X1  Crescimento aditivo (contrato engorda) ......... ✅ (`detectores/x1_crescimento_aditivo.py`) · base: `contratos` (aditivos); teto do art. 125 em `limites_aditivo`
  X2  Prorrogação perpétua ......................... ✅ (`detectores/x2_prorrogacao_perpetua.py`)
  X3  Execução financeira anômala .................... ✅ `ob_orcamentaria_siafe` + `ordens_bancarias`
                                                          (tríade empenho→liquidação→pagamento) + `anomalias.py`
  X4  Carona abusiva em Ata de Registro de Preços .. ✅ (`detectores/x4_carona_abusiva.py`)
  X5  Jogo de planilha ............................. ✅ (`detectores/x5_jogo_planilha.py`)
  X6  Entrega fantasma / atesto de fachada ........... ✅ (`detectores/x6_entrega_fantasma.py`) · base: `correlacao_sei` (atesto↔OB) + `verificacao_endereco` (C2)
  X7  Reequilíbrio indevido (art. 124) ............. ✅ (`detectores/x7_reequilibrio_indevido.py`)
  X8  Aditivo retroativo (fora da vigência) ....... ✅ (`detectores/x8_aditivo_retroativo.py`)
  X9  Supressão abusiva (arts. 125 e 126) ......... ✅ (`detectores/x9_supressao_abusiva.py`)
  X10 Aditivo desinstruído (checklist dos autos) .. ✅ (`detectores/x10_aditivo_desinstruido.py`)
  X11 Objeto descaracterizado (art. 126) .......... ✅ (`detectores/x11_objeto_descaracterizado.py`)
  X12 Benford nos quantitativos (triagem) ......... ✅ (`detectores/x12_benford_quantitativos.py`)
  X13 Sub-rogação de fato / troca de controle ...... ✅ (`detectores/x13_sub_rogacao.py`)

  TRANSVERSAIS (já no JFN, alimentam vários cards)
  · Teto remuneratório CF 37 XI ..................... ✅ `acima_do_teto.py` (não é card de licitação, mas é detector)
  · Acúmulo de cargos .............................. ✅ `acumulo_cargos.py`
  · Investigação doubt-driven (H-hipóteses) ........ ✅ `investigacao_dd` / `investigacao_orgao_dd`
  · Priorização / dual scoring (§7.3) .............. ✅ `priorizacao.py`
  · Motor LLM (co-motor Claude × cascata) .......... ✅ `llm.comotor.juizo` (usado por `verificar_adversarial`)

  ACRESCENTADOS EM 2026-07-28 — existiam no REGISTRO e não constavam neste mapa.
  Mapa que OMITE detector engana tanto quanto mapa que declara inexistente o que existe:
  um manda reconstruir o pronto, o outro esconde o que já poderia estar em uso.
  C   Perfil do contratado (fachada/laranja) ....... ✅ (`detectores/c_fachada.py`)
  C7  Sancionada contratada (sanção vigente à ép ... ✅ (`detectores/c7_sancionada_contratada.py`)
  C8  Servidor público no QSA da contratada ......... ✅ (`detectores/c8_servidor_socio.py`)
  C9  Pagamento majoritário por TAC/indenização ..... ✅ (`detectores/c9_tac_fornecedor.py`)
  E7  Cláusula restritiva (análise finalística + ... ✅ (`detectores/e7_clausula_restritiva.py`)
  E8  Deserto/fracassado dirigido (edital inviáv ... ✅ (`detectores/e8_deserto_dirigido.py`)
  J8  Atestado de capacidade técnica cruzado (em ... ✅ (`detectores/j_atestado_cruzado.py`)
  J9  Propostas GÊMEAS (planilha derivada/texto) ... ✅ (`detectores/j9_propostas_gemeas.py`)
  P6  Contratação direta acima do limite de disp ... ✅ (`detectores/p6_direta_indevida.py`)
"""
from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Sequence

from compliance_agent.llm.json_resposta import parse_json_llm

# ───────────────────────────── Score: ÂNCORAS FIXAS (spec §1.2) ─────────────────────────────
# A IA NUNCA inventa valores intermediários: escolhe a âncora. O código pondera/agrega.
ANCORAS: dict[str, float] = {
    "ausente": 0.0,   # regra testada, indício NÃO encontrado
    "fraco": 0.3,     # compatível com irregularidade mas com explicações inocentes comuns; só vale em convergência
    "medio": 0.6,     # anomalia clara frente à base; exige confirmação por outro detector
    "forte": 0.85,    # anomalia grave; explicação inocente improvável; sustenta representação se houver outro forte
    "critico": 1.0,   # violação objetiva de norma ou prova direta (ex.: sócio comum entre licitantes)
}

# Pesos por família para a convergência multiplicativa (spec §7.2).
PESOS_FAMILIA: dict[str, float] = {
    "violacao_legal": 1.0,   # limites art.86/125 excedidos, sancionado contratado, sócio comum
    "conluio": 0.9,
    "perfil": 0.8,
    "preco": 0.8,
    "desenho_certame": 0.6,
    "execucao": 0.8,
}

STATUS_VALIDOS = ("confirmado", "descartado", "nao_avaliavel")


def ancora(nivel: str) -> float:
    """Converte um nível NOMEADO de âncora no score fixo [0,1]. O LLM/regra escolhe a âncora, nunca o valor
    contínuo (spec §1.2). Nível desconhecido → erro explícito (não silenciar com 0)."""
    n = (nivel or "").strip().lower()
    if n not in ANCORAS:
        raise ValueError(f"âncora inválida: {nivel!r} — use uma de {tuple(ANCORAS)}")
    return ANCORAS[n]


def sha256_hex(texto: str) -> str:
    """Hash de higiene probatória (spec §7.4): toda evidência citada carrega sha256 do trecho-fonte."""
    return "sha256:" + hashlib.sha256((texto or "").encode("utf-8")).hexdigest()


def sem_acentos(texto: str) -> str:
    """Minúsculas sem acentos (NFKD, completo — cobre ê/ô/õ/â/ú/ü etc.) p/ chaves de comparação de texto."""
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


# ATENÇÃO À ORDEM: os formatos COM hora vêm todos antes dos formatos só-data. Faltavam as variantes ISO sem
# segundos (`...T17:00`), que é como o PNCP costuma entregar — sem elas, "2026-07-03T17:00" casava com "%Y-%m-%d"
# (por causa do truncamento) e virava 00:00, DESCARTANDO A HORA em silêncio (a data-sombra do E2 nunca disparava);
# e os parsers próprios de X1/X2/X3/P4, sem truncar, devolviam None para ela (a data inteira sumia).
FORMATOS_DATA = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M",
                 "%d/%m/%Y %H:%M", "%Y-%m-%d", "%d/%m/%Y")


def para_datahora(v) -> datetime | None:
    """datetime / date / texto ISO ou BR (com ou sem hora) → `datetime`. Ausente ou inparseável → None (≠ 0)."""
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    if not isinstance(v, str):
        return None
    s = v.strip()
    for fmt in FORMATOS_DATA:
        try:
            return datetime.strptime(s[:len(fmt) + 2], fmt)
        except ValueError:
            continue
    return None


def para_data(v) -> date | None:
    """Como `para_datahora`, sem a hora."""
    dt = para_datahora(v)
    return dt.date() if dt else None


def _agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def evidencia(fonte: str, trecho: str, capturado_em: str | None = None) -> dict:
    """Monta um item de evidência no schema fixo {fonte, trecho, hash, capturado_em} com sha256 do trecho
    (higiene probatória §7.4). Use isto para nunca esquecer o hash/timestamp."""
    return {
        "fonte": fonte,
        "trecho": trecho,
        "hash": sha256_hex(trecho),
        "capturado_em": capturado_em or _agora_iso(),
    }


# ───────────────────────────── Schema de saída padrão (spec §1.4) ─────────────────────────────
@dataclass
class ResultadoDetector:
    """SCHEMA PADRÃO de saída de TODO detector (spec §1.4). Honesto por construção: `status` distingue
    `confirmado`/`descartado`/`nao_avaliavel` (este ≠ score 0 — é ausência de juízo). `refutada` registra o
    veredito do verificador adversarial. `valores` guarda os números brutos (transparência/reprodutibilidade)."""

    detector: str
    processo: str
    score: float = 0.0
    valores: dict[str, Any] = field(default_factory=dict)
    evidencia: list[dict] = field(default_factory=list)
    explicacao_inocente: str = ""
    refutada: bool = False
    motivo_refutacao: str = ""
    status: str = "nao_avaliavel"

    def __post_init__(self) -> None:
        if self.status not in STATUS_VALIDOS:
            raise ValueError(f"status inválido: {self.status!r} — use {STATUS_VALIDOS}")
        # clamp defensivo: score é sempre [0,1] (jamais NaN/negativo/>1 por bug de cálculo)
        try:
            self.score = max(0.0, min(1.0, float(self.score)))
        except (TypeError, ValueError):
            self.score = 0.0

    def add_evidencia(self, fonte: str, trecho: str, capturado_em: str | None = None) -> "ResultadoDetector":
        """Acrescenta um item de evidência (com hash/timestamp). Retorna self p/ encadear."""
        self.evidencia.append(evidencia(fonte, trecho, capturado_em))
        return self

    def to_dict(self) -> dict:
        """Serializa no schema EXATO do spec §1.4 (ordem dos campos preservada)."""
        return {
            "detector": self.detector,
            "processo": self.processo,
            "score": self.score,
            "valores": self.valores,
            "evidencia": self.evidencia,
            "explicacao_inocente": self.explicacao_inocente,
            "refutada": self.refutada,
            "motivo_refutacao": self.motivo_refutacao,
            "status": self.status,
        }

    def to_json(self, **kw) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, **kw)


# ───────────────────────────── Rubrica fechada (spec §1.3, regras de ouro) ─────────────────────────────
def avaliar_rubrica(resposta: dict | None, escala: dict[str, str],
                    fonte: str | None = None) -> tuple[str | None, float, str]:
    """Avalia uma resposta de LLM contra uma RUBRICA FECHADA (escala nomeada 3-4 níveis → nível de âncora).

    `escala`: {nivel_da_rubrica: nivel_de_ancora}, ex.: {"ausente": "critico", "generica": "medio",
    "robusta": "ausente"}. `resposta` esperada: {"nivel": <chave da escala>, "trecho": "<citação literal>"}.

    REGRA DE OURO (spec §1.3): citação obrigatória — resposta SEM `trecho` é DESCARTADA (retorna nao_avaliavel,
    score 0, motivo). `nao_avaliavel` é resposta válida e preferível a chute. Honesto: nunca pontua sem citação.

    `fonte` (opcional): o TEXTO de onde o trecho deveria ter saído. Quando informado, a citação é
    CONFERIDA contra ele por `nucleo/grounding.ancorar` — antes, a regra de ouro exigia apenas que
    o campo `trecho` não estivesse vazio, de modo que qualquer frase inventada passava como
    "citação literal". Sem `fonte`, o comportamento é o de antes (presença), e o motivo declara
    que a conferência não foi feita: grounding não conferido ≠ grounding aprovado.

    Retorna (nivel_ancora | None, score, motivo). `None` + score 0 = descartado/sem juízo."""
    if not isinstance(resposta, dict):
        return None, 0.0, "rubrica: resposta ausente/inválida — nao_avaliavel"
    nivel = str(resposta.get("nivel") or resposta.get("classificacao") or "").strip().lower()
    if nivel in ("nao_avaliavel", "não_avaliavel", "nao avaliavel", "indeterminado", ""):
        return None, 0.0, "rubrica: LLM absteve-se (nao_avaliavel) — sem juízo"
    if nivel not in escala:
        return None, 0.0, f"rubrica: nível {nivel!r} fora da escala {tuple(escala)} — descartado"
    trecho = (resposta.get("trecho") or resposta.get("citacao") or "").strip()
    if not trecho:
        # citação obrigatória: sem trecho, a classificação é descartada (não pontua)
        return None, 0.0, "rubrica: classificação SEM citação literal (trecho) — descartada (regra de ouro §1.3)"
    sufixo = " [citação não conferida — fonte não informada]"
    if fonte:
        from compliance_agent.nucleo.grounding import ancorar
        anc = ancorar(trecho, fonte)
        if not anc["ancorado"]:
            return None, 0.0, (f"rubrica: citação NÃO localizada na fonte ({anc['motivo']}) — "
                               "descartada (grounding conferido, não declarado)")
        sufixo = f" [citação ancorada, similaridade {anc['similaridade']:.2f}]"
    nivel_ancora = escala[nivel]
    return nivel_ancora, ancora(nivel_ancora), f"rubrica: {nivel} → âncora {nivel_ancora}{sufixo}"


def nivel_rubrica(resposta: dict | None, escala: dict[str, str]) -> tuple[str, str]:
    """(nível DA RUBRICA escolhido, motivo) — ou ("nao_avaliavel", motivo) quando `avaliar_rubrica` descarta.

    É o que os detectores comparam (`"generica"`, `"robusta"`…), não a âncora. Lê `nivel` ou `classificacao`, os
    mesmos campos que `avaliar_rubrica` aceita."""
    nivel, _score, motivo = avaliar_rubrica(resposta, escala)
    if nivel is None:
        return "nao_avaliavel", motivo
    return str(resposta.get("nivel") or resposta.get("classificacao") or "").strip().lower(), motivo


def perguntar_rubrica(gerar: Callable[[str, str], str], prompt: str, sistema: str,
                      escala: dict[str, str]) -> tuple[str, str, dict | None]:
    """Pergunta ao LLM e classifica pela rubrica fechada: (nível da rubrica | "nao_avaliavel", motivo, resposta).

    LLM que levanta exceção ou devolve texto sem JSON degrada para `nao_avaliavel` (honesto, nunca quebra o
    detector). `resposta` é o dicionário devolvido (para quem quer o `trecho`), ou None."""
    try:
        raw = gerar(prompt, sistema)
    except Exception as ex:  # noqa: BLE001 — LLM caiu: degrada honesto
        return "nao_avaliavel", f"LLM indisponível ({str(ex)[:50]})", None
    dados = parse_json_llm(raw)
    status, motivo = nivel_rubrica(dados, escala)
    return status, motivo, dados if isinstance(dados, dict) else None


# ───────────────────────────── Verificador adversarial (spec §1.3) ─────────────────────────────
_SYS_ADVERSARIAL = (
    "Você é AUDITOR ADVERSARIAL de controle externo. Recebe uma EVIDÊNCIA e um ACHADO preliminar de indício de "
    "irregularidade em licitação. Sua tarefa é a CHECAGEM INVERSA: escreva a MELHOR explicação INOCENTE possível "
    "para a evidência (presunção de legitimidade dos atos administrativos) e diga se os dados, como apresentados, "
    "REFUTAM o achado. NUNCA invente fatos não presentes na evidência. Se a evidência for insuficiente para julgar, "
    "diga isso. Responda SOMENTE com um objeto JSON: "
    '{"explicacao_inocente":"<a melhor hipótese lícita>","refuta":true|false,'
    '"motivo":"<por que refuta ou por que o achado sobrevive — cite o dado>"}'
)


def verificar_adversarial(
    evidencia_list: Sequence[dict],
    achado: str,
    *,
    gerar: Callable[[str, str], str] | None = None,
) -> tuple[bool, str, str]:
    """Passo exculpatório adversarial (spec §1.3): uma segunda chamada INDEPENDENTE recebe a evidência + a
    instrução inversa ('escreva a melhor explicação inocente e diga se os dados a refutam'). Só sobrevive o que
    passa.

    LLM-OPCIONAL e DEGRADA HONESTO (cláusula JFN): se nenhum LLM responde (ou a resposta é inparseável), NÃO
    refuta automaticamente — retorna (refutada=False, motivo='nao_avaliavel: LLM indisponível', explicacao='').
    Indisponível ≠ refutado e ≠ confirmado: marca-se a ausência de juízo no campo de refutação, e NUNCA quebra.

    `gerar`: callable SÍNCRONO (prompt, sistema)->str. Default = `llm.comotor.juizo("camada_subjetiva")`. Em teste,
    injete um fake (sem rede).

    Retorna (refutada: bool, motivo_refutacao: str, explicacao_inocente: str)."""
    if gerar is None:
        try:
            from compliance_agent.llm.comotor import juizo  # co-motor Claude × cascata, cruzado
            gerar = juizo("camada_subjetiva")
        except Exception as e:  # noqa: BLE001 — sem motor LLM disponível
            return False, f"nao_avaliavel: motor LLM não importável ({str(e)[:60]})", ""

    ev_txt = json.dumps(list(evidencia_list or []), ensure_ascii=False)
    if len(ev_txt) > 6000:      # o modelo precisa saber que não viu tudo: falta de prova no pedaço não refuta o achado
        ev_txt = ev_txt[:6000] + f"… [evidência cortada: 6000 de {len(ev_txt)} caracteres]"
    prompt = (
        f"ACHADO PRELIMINAR (indício a refutar): {achado}\n\n"
        f"EVIDÊNCIA (lista de {{fonte,trecho,hash,capturado_em}}):\n{ev_txt}\n\n"
        "Faça a checagem inversa e responda SOMENTE com o JSON pedido."
    )
    try:
        raw = gerar(prompt, _SYS_ADVERSARIAL)
    except Exception as e:  # noqa: BLE001 — LLM caiu: honesto, não refuta nem confirma
        return False, f"nao_avaliavel: LLM indisponível ({str(e)[:60]}) — exculpatória não realizada", ""

    dados = parse_json_llm(raw)
    if not isinstance(dados, dict):
        return False, "nao_avaliavel: resposta adversarial não-parseável — exculpatória descartada (honesto)", ""

    refuta = bool(dados.get("refuta"))
    motivo = str(dados.get("motivo") or "").strip()
    explicacao = str(dados.get("explicacao_inocente") or "").strip()
    if refuta:
        return True, motivo or "refutada pela checagem inversa", explicacao
    return False, motivo or "achado sobreviveu à checagem inversa", explicacao


# ── painel adversarial: três lentes de refutação, não uma ─────────────────────────────────────
# O `verificar_adversarial` acima é bom e é UMA chamada com UMA lente ("a melhor explicação
# inocente"). Um achado pode ser falso por três razões diferentes, e a lente única só investiga a
# primeira delas:
#
#   (i)   o ato tem explicação ADMINISTRATIVA lícita — a hipótese que a lente original testa;
#   (ii)  o dado está FALTANDO ou capturado pela metade, e a ausência foi lida como irregularidade
#         — a causa de 59% das 9.863 red flags do sweep SEI, que eram queixa de captura;
#   (iii) o DETECTOR errou — o padrão casa com um falso positivo já conhecido da casa (MINISTÉRIO
#         DA FAZENDA em lista de fracionamento; "Rua da Assembleia 10" como ninho; empresa
#         "morta" que na verdade recebeu antes da baixa).
#
# Regra de maioria: ≥2 refutações descartam; 1 rebaixa e vai com ressalva. Redundância de lentes
# idênticas mede a mesma coisa três vezes; lentes distintas cobrem falhas distintas.
_LENTES_ADVERSARIAIS: tuple[tuple[str, str], ...] = (
    ("administrativa",
     "Sua hipótese é que o ato tem EXPLICAÇÃO ADMINISTRATIVA LÍCITA: prática usual do setor, "
     "exigência técnica real, obstáculo concreto do gestor (LINDB art. 22) ou norma que autoriza "
     "o que parece anômalo. Refuta se essa explicação basta para o que a evidência mostra."),
    ("captura",
     "Sua hipótese é que o achado é LACUNA DE DADO, não irregularidade: documento não capturado, "
     "campo vazio na base, série incompleta, período fora da coleta. INDISPONÍVEL não é "
     "irregular. Refuta se o achado se explica por ausência de dado em vez de desvio."),
    ("detector",
     "Sua hipótese é que o DETECTOR errou: o padrão casa com um falso positivo conhecido — órgão "
     "público tratado como fornecedor, endereço de prédio comercial lido como sede compartilhada, "
     "reajuste contado como acréscimo, unidade de medida divergente inflando comparação de preço. "
     "Refuta se a evidência é compatível com esse tipo de artefato."),
)


def painel_adversarial(evidencia_list: Sequence[dict], achado: str, *,
                       gerar: Callable[[str, str], str] | None = None,
                       maioria: int = 2) -> dict:
    """Três refutadores com hipóteses DISTINTAS. `{refutada, votos, refutacoes, explicacoes}`.

    Honesto como a lente única: lente indisponível não vota (INDISPONÍVEL ≠ refutado e ≠
    confirmado), e o quórum é medido sobre as lentes que responderam — nunca sobre as três
    nominais. Painel inteiro fora do ar devolve `refutada=False` com o motivo declarado.
    """
    votos: list[dict] = []
    for nome, hipotese in _LENTES_ADVERSARIAIS:
        sistema = _SYS_ADVERSARIAL + "\n\nHIPÓTESE DESTA LENTE: " + hipotese
        try:
            refutada, motivo, explicacao = verificar_adversarial(
                evidencia_list, achado, gerar=_com_sistema(gerar, sistema))
        except Exception as e:  # noqa: BLE001 — uma lente quebrada não derruba o painel
            votos.append({"lente": nome, "voto": None, "motivo": f"lente falhou: {str(e)[:60]}"})
            continue
        indisponivel = motivo.startswith("nao_avaliavel")
        votos.append({"lente": nome, "voto": None if indisponivel else refutada,
                      "motivo": motivo, "explicacao_inocente": explicacao})

    validos = [v for v in votos if v["voto"] is not None]
    refutam = [v for v in validos if v["voto"]]
    quorum = min(maioria, len(validos)) if validos else 0
    refutada = bool(validos) and len(refutam) >= max(1, quorum) and len(refutam) >= maioria
    return {
        "refutada": refutada,
        "n_lentes": len(_LENTES_ADVERSARIAIS),
        "n_responderam": len(validos),
        "n_refutaram": len(refutam),
        "rebaixa": bool(refutam) and not refutada,
        "votos": votos,
        "motivo": (
            "; ".join(f"[{v['lente']}] {v['motivo']}" for v in refutam) if refutam
            else ("painel adversarial indisponível — exculpatória não realizada" if not validos
                  else "achado sobreviveu às três lentes de refutação")),
        "explicacao_inocente": next((v.get("explicacao_inocente") for v in votos
                                     if v.get("explicacao_inocente")), ""),
    }


def _com_sistema(gerar, sistema: str):
    """Envolve `gerar` fixando o system-prompt da lente. `None` resolve a cascata de produção."""
    if gerar is None:
        try:
            from compliance_agent.llm.comotor import juizo  # co-motor Claude × cascata, cruzado
            gerar = juizo("camada_subjetiva")
        except ImportError:
            return None
    return lambda prompt, _sys="": gerar(prompt, sistema)


def aplicar_exculpatoria(res: ResultadoDetector, achado: str, *, gerar=None,
                         painel: bool = False) -> ResultadoDetector:
    """Roda o verificador adversarial sobre um ResultadoDetector e ATUALIZA seus campos `refutada`,
    `motivo_refutacao`, `explicacao_inocente`. Se refutado → status vira `descartado`. Honesto: se a exculpatória
    é nao_avaliavel (LLM offline), NÃO muda o status (o achado objetivo do código permanece).

    `painel=True` usa as TRÊS lentes de `painel_adversarial` em vez da lente única. Custa 3× em
    inferência, e por isso é opt-in: vale nos achados que vão virar peça, não na triagem em massa.
    Uma refutação isolada não descarta — rebaixa o score pela metade e registra a ressalva, porque
    discordância entre lentes é informação para quem assina, não empate a ser resolvido em silêncio.
    """
    if painel:
        r = painel_adversarial(res.evidencia, achado, gerar=gerar)
        res.refutada = r["refutada"]
        res.motivo_refutacao = r["motivo"]
        if r["explicacao_inocente"] and not res.explicacao_inocente:
            res.explicacao_inocente = r["explicacao_inocente"]
        if r["refutada"]:
            res.status = "descartado"
        elif r["rebaixa"]:
            res.score = round(res.score * 0.5, 4)
            res.motivo_refutacao = (
                f"{r['n_refutaram']}/{r['n_responderam']} lentes refutaram — sem maioria, o "
                f"achado sobrevive com score REBAIXADO e ressalva: {r['motivo']}")
        res.valores = {**(res.valores or {}), "painel_adversarial": r["votos"]}
        return res
    refutada, motivo, explicacao = verificar_adversarial(res.evidencia, achado, gerar=gerar)
    res.refutada = refutada
    res.motivo_refutacao = motivo
    if explicacao and not res.explicacao_inocente:
        res.explicacao_inocente = explicacao
    if refutada:
        res.status = "descartado"
    return res


# ───────────────────────────── Detector base ─────────────────────────────
class Detector(ABC):
    """Base de todo detector. Subclasses definem `id`, `nome`, `familia` e implementam `avaliar(contexto)`.

    A `familia` deve ser uma chave de `PESOS_FAMILIA` (para a convergência §7.2). `avaliar` recebe um dicionário
    de CONTEXTO (já extraído — camada 1) e devolve um `ResultadoDetector` no schema fixo. Regra de papéis: o
    código aplica limiares; o LLM (quando usado) só classifica rubrica fechada + cita trecho."""

    id: str = "?"
    nome: str = "detector"
    familia: str = "desenho_certame"

    @abstractmethod
    def avaliar(self, contexto: dict) -> ResultadoDetector:  # pragma: no cover - interface
        ...

    # helpers de conveniência para as subclasses
    def _novo(self, processo: str, **kw) -> ResultadoDetector:
        return ResultadoDetector(detector=self.id, processo=processo, **kw)

    def peso(self) -> float:
        return PESOS_FAMILIA.get(self.familia, 0.6)


# ───────────────────────────── Pipeline + convergência (spec §7) ─────────────────────────────
def pipeline(detectores: Sequence[Detector], contexto: dict, *, exculpatoria=False, gerar=None) -> list[ResultadoDetector]:
    """Roda VÁRIOS detectores sobre o mesmo contexto e devolve a lista de resultados. Cada detector falho é
    isolado (um detector que levanta exceção NÃO derruba os outros — vira um resultado `nao_avaliavel` honesto).

    `exculpatoria=True` roda o verificador adversarial em cada achado confirmado (LLM-opcional, degrada)."""
    resultados: list[ResultadoDetector] = []
    proc = str(contexto.get("processo") or contexto.get("id") or "?")
    for det in detectores:
        try:
            res = det.avaliar(contexto)
        except Exception as e:  # noqa: BLE001 — um detector quebrado não derruba o pipeline
            res = ResultadoDetector(
                detector=getattr(det, "id", "?"), processo=proc, status="nao_avaliavel",
                motivo_refutacao=f"detector levantou exceção: {str(e)[:80]}",
            )
        if exculpatoria and res.status == "confirmado":
            achado = f"{res.detector} ({getattr(det, 'nome', '')}) score={res.score}: {res.explicacao_inocente or 'indício objetivo'}"
            aplicar_exculpatoria(res, achado, gerar=gerar)
        resultados.append(res)
    return resultados


def score_processo(resultados: Sequence[ResultadoDetector], pesos: dict[str, float] | None = None) -> float:
    """Convergência multiplicativa (spec §7.2): `score = 1 − Π(1 − w_d·s_d)` sobre detectores CONFIRMADOS e
    NÃO refutados. Premia convergência sem deixar dezenas de sinais fracos somarem um alarme artificial.

    O peso `w_d` vem da família do detector. Como o `ResultadoDetector` não carrega a família, passe um mapa
    {detector_id: peso} em `pesos`; na ausência, usa 0.6 (desenho de certame, o mais conservador)."""
    pesos = pesos or {}
    prod = 1.0
    for r in resultados:
        if r.status != "confirmado" or r.refutada:
            continue
        w = pesos.get(r.detector, 0.6)
        prod *= (1.0 - w * r.score)
    return round(1.0 - prod, 4)


# ───────────────────────────── Convergência do PRODUTO (O4.8, plano mestre v2 §4 item 9) ─────────────────────────────
# `score_processo` segue como era (agregador técnico). O que vai ao PRODUTO passa por `convergencia`:
#   · Tier 3 (sem medida — onde todo detector entra no dia 1) e detector sem tier no registro ficam FORA;
#   · sinal FRACO (score ≤ âncora "fraco", 0,30) só vale em convergência, e só fracos juntos chegam no máximo a
#     ATENCAO: o score fica abaixo do degrau de ALTO, por mais fracos que se somem (1 − 0,7ⁿ passaria de 0,5 com 2).
NIVEIS_CONVERGENCIA = ("BAIXO", "ATENCAO", "ALTO", "CRITICO")
_DEGRAUS = ((0.75, "CRITICO"), (0.50, "ALTO"), (0.25, "ATENCAO"))     # as faixas do processo_360 (75/50/25)
TETO_SO_FRACOS = 0.49


def nivel_convergencia(score: float) -> str:
    return next((nome for lim, nome in _DEGRAUS if score >= lim), "BAIXO")


@dataclass(frozen=True)
class Convergencia:
    score: float
    nivel: str
    fortes: tuple[str, ...]
    fracos: tuple[str, ...]
    fora_tier: tuple[str, ...]
    so_fracos: bool


def convergencia(resultados: Sequence[ResultadoDetector], tiers: dict[str, int | None],
                 pesos: dict[str, float] | None = None) -> Convergencia:
    """Convergência que o PRODUTO pode mostrar. `tiers` = {detector_id: tier do registro} (obrigatório: sem ele
    não há como saber quem tem medida — e quem não tem é Tier 3)."""
    fraco = ancora("fraco")
    entra, fora = [], []
    for r in resultados:
        if r.status != "confirmado" or r.refutada:
            continue
        if tiers.get(r.detector) not in (1, 2):
            fora.append(r.detector)
            continue
        entra.append(r)
    fortes = tuple(r.detector for r in entra if float(r.score or 0) > fraco)
    fracos = tuple(r.detector for r in entra if float(r.score or 0) <= fraco)
    score = score_processo(entra, pesos)
    so_fracos = bool(entra) and not fortes
    if so_fracos:
        score = min(score, TETO_SO_FRACOS)
    return Convergencia(score=score, nivel=nivel_convergencia(score), fortes=fortes, fracos=fracos,
                        fora_tier=tuple(fora), so_fracos=so_fracos)
