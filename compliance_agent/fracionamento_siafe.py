# -*- coding: utf-8 -*-
"""CANDIDATO AO P4 pela ótica do PAGAMENTO (SIAFE) — triagem, não veredito.

O4.8 (plano mestre v2 §4.5): este módulo NÃO diz "fracionamento". Fracionamento é o mesmo OBJETO em contratações
distintas na mesma UG e exercício (art. 75 §1º) e só o P4, por objeto, o afirma
(`aplicacao/detectores/fracionamento_objeto.py`). A série de OB por credor × UG abaixo do teto é `candidato_p4`
(processos[] a resolver), como o E10 `candidato_p4_siafe` já emite. O nome do módulo fica (17 importadores).

O dono autorizou aproveitar a fonte SIAFE (2026-07-24: "já que temos esses dados, aproveite tudo"). O que
ela adiciona, e ninguém mais tem:

  • **DATA** de cada pagamento — é o que destrava os sinais temporais do art. 75 (dispensas coladas no
    tempo), hoje desligados no P4 porque `compras_diretas_tcerj` não tem data;
  • **pagamento EFETIVO** — Ordem Bancária é dinheiro que saiu (§2), não empenho nem liquidação.

O que ela NÃO tem: descrição do OBJETO (o campo `finalidade` é um código numérico) e a MODALIDADE da
contratação. E o número de processo do SIAFE ('2026-06041596') não casa com o do SEI
('SEI-120001/009348/2022') — os formatos são de sistemas diferentes, então não há cruzamento automático
confiável com a fonte que tem objeto e modalidade.

Consequência assumida: **isto é uma FILA DE CANDIDATOS AO P4, não um achado.** O grau é sempre
`a_verificar`, e cada candidato carrega os números de processo para o auditor puxar os autos e conferir o
que falta. Afirmar fracionamento sem objeto nem modalidade seria inventar — o mesmo erro que a casa evita
em toda parte (INDISPONÍVEL ≠ irregular).

Sinal usado (todo ele objetivo): mesma UNIDADE GESTORA (art. 75, §1º, I) + mesmo CREDOR + mesmo
EXERCÍCIO, com ≥3 Ordens Bancárias de valor individual ABAIXO do limite de dispensa do ano e SOMA ACIMA
dele. Prioriza pela proximidade temporal entre os pagamentos.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import statistics
from datetime import date, datetime

from compliance_agent.entidades_gov import eh_nao_fornecedor, forma_privada
from compliance_agent.limites_dispensa import ato_normativo, limite_dispensa
from compliance_agent.reporting.intel_base import moeda

MIN_OBS = 3          # o padrão do art. 75 §1º é a REPETIÇÃO; duas compras não fazem série
_STATUS_NAO_PAGO = ("exclu", "cancelad", "estornad", "anulad")
# credores que não são fornecedor licitável: folha, tributos, encargos, sentenças, transferências.
# Não se "fraciona" folha de pagamento — somá-los produziria uma fila cheia de ruído.
# Duas famílias, um só filtro: `_CREDOR_ENCARGO_OU_ENTE` (folha, tributo, encargo, sentença, transferência, órgão
# público) não é fornecedor nenhum; `_CREDOR_CONCESSIONARIA` É fornecedor, só não se contrata por dispensa. O painel
# (rotas/investigacao._siafe_pago_total) separa "outros credores" só pela primeira (24/11/2026).
_SRC_ENCARGO = (
    r"folha\s+de\s+pagamento|sal[áa]rio|INSS|FGTS|PASEP|IRRF|DARF|\bGRU\b|tributo|imposto|"
    r"contribui[çc][ãa]o|senten[çc]a|precat[óo]rio|dep[óo]sito\s+judicial|suprimento\s+de\s+fundos|"
    r"restitui[çc][ãa]o|transfer[êe]ncia|repasse|fundo\s+especial|encargo|"
    r"receita\s+federal|tesouro|banco\s+central|caixa\s+econ[ôo]mica")
# Palavras que também aparecem em nome de empresa ou de entidade privada: só valem quando o nome não diz que é uma delas.
# 25/12/2026, medido na OB paga: «Estado do R.J.» no fim escondia o CIEE (R$ 396,9 mi), «Pessoal» a Seres Recrutamento Ltda.
_SRC_ENTE = (
    r"\bpessoal\b|di[áa]ria|"
    # ÓRGÃO PÚBLICO como credor = tributo/repasse entre entes, não compra. (No dado real, "MINISTÉRIO DA
    # FAZENDA" liderava a fila de 2025 com 252 OBs — puro ruído.)
    r"minist[ée]rio|secretaria\s+de|prefeitura|munic[íi]pio\s+de|estado\s+do|da\s+uni[ãa]o\b|uni[ãa]o\s+federal|"
    r"tribunal|assembleia")
_SRC_ENCARGO_OU_ENTE = f"{_SRC_ENCARGO}|{_SRC_ENTE}"
_SRC_CONCESSIONARIA = (
    # CONCESSIONÁRIA de utilidade pública: contratação por INEXIGIBILIDADE (art. 74) — hipótese própria,
    # não dispensa por valor. Somá-la produziria acusação contra conta de água e de luz.
    r"companhia\s+estadual|CEDAE|[áa]guas\s+d[eo]\b|igu[áa]\s+rio|prolagos|\bceg\b|naturgy|distr\w*\.?\s*de\s+energia|ampla\s+energia|energisa|vibra\s+energia|"
    r"\blight\b|\benel\b|telef[ôo]nica|\bclaro\b|\bvivo\b|"
    r"oi\s+s\.?a|correios|concession[áa]ria")
_CREDOR_ENCARGO_OU_ENTE = re.compile(_SRC_ENCARGO_OU_ENTE, re.I)
_CREDOR_CONCESSIONARIA = re.compile(_SRC_CONCESSIONARIA, re.I)
_CREDOR_NAO_LICITAVEL = re.compile(f"{_SRC_ENCARGO_OU_ENTE}|{_SRC_CONCESSIONARIA}", re.I)
_CREDOR_ENCARGO = re.compile(_SRC_ENCARGO, re.I)


def credor_nao_licitavel(nome: str) -> bool:
    """Não se compra dele por dispensa: folha, tributo, encargo, ente público ou concessionária."""
    nome = nome or ""
    if eh_nao_fornecedor(nome) or _CREDOR_CONCESSIONARIA.search(nome) or _CREDOR_ENCARGO.search(nome):
        return True
    return bool(_CREDOR_ENCARGO_OU_ENTE.search(nome)) and not forma_privada(nome)


# 23/11/2026 — a peneira era GULOSA e tirava fornecedor privado da fila (falso negativo), medido contra a natureza
# jurídica da Receita: `GRU` pegava "Grupo Hospitalar do RJ" (R$ 92,67 mi) e todo "Grupo ..."; `pessoal` pegava
# "UNIPESSOAL"; `vivo` pegava "PLASVIVO"; `energia` solto pegava instaladora solar e de nobreak (Inducta R$ 61,27 mi);
# `uni[ãa]o` pegava "Uniao Norte Fluminense Eng." (R$ 201,38 mi). Agora palavra inteira, União só como ente e energia
# só a distribuidora (Light, Ampla, Enel, Energisa) e a Vibra (combustível, contínuo).


# Decisão do dono (24/11/2026): esta fila é SINAL DE ONDE PUXAR, não achado, até a triagem resolver o processo-mãe da
# CONTRATAÇÃO. Motivo medido em 23/11: o `processo` da OB é, na SES, o processo de PAGAMENTO (um SEI por fatura) — dos 4
# objetos lidos entre os 40 primeiros, 3 eram liquidação/parcela/fatura —, e dos 44 grupos de 2024–25 com empenho
# conhecido, 35 eram DEA/indenização (elemento 92/93).
NATUREZA = "candidato_p4"     # O4.8: o que esta fila É (nunca "fracionamento")
FONTE = "candidato_p4 pela OB paga do SIAFE (§2)"
SINAL = "sinal de onde puxar — agrega PAGAMENTO por credor/UG; não lê a contratação (processo-mãe a resolver)"

# Elemento de despesa que NÃO é contratação (MCASP 11ª ed., pp. 96–97; Lei 4.320 art. 37): 91 sentença judicial,
# 92 despesa de exercício anterior (paga o já consumido), 93 indenização/restituição. Lido da NE pela NL da OB.
_ELEMENTO_NAO_CONTRATACAO = ("91", "92", "93")


def _nl_nao_contratacao(con: sqlite3.Connection, exercicio: int) -> set[tuple]:
    """(UG, NL) das liquidações cujo empenho é sentença/DEA/indenização. Sem as tabelas de NL/NE → conjunto vazio
    (o empenho é INDISPONÍVEL; nada é excluído por suposição)."""
    try:
        tem = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                         "AND name IN ('nl_siafe','ne_siafe')")}
        if tem != {"nl_siafe", "ne_siafe"}:
            return set()
        rows = con.execute(
            "SELECT l.ug_emitente, l.numero, e.natureza FROM nl_siafe l JOIN ne_siafe e "
            "ON e.numero = l.ne AND e.ug_emitente = l.ug_emitente WHERE l.exercicio = ?", (exercicio,)).fetchall()
    except sqlite3.Error:
        logging.getLogger(__name__).debug("NL/NE ilegíveis — sem exclusão por natureza", exc_info=True)
        return set()
    return {(ug, nl) for ug, nl, nat in rows if str(nat or "")[4:6] in _ELEMENTO_NAO_CONTRATACAO}


def _data(s: str | None) -> date | None:
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime((s or "")[:10], fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def _pago(status: str | None) -> bool:
    """§2: só a OB efetivamente paga conta. 'Excluído'/'Cancelado' é dinheiro que NÃO saiu."""
    s = (status or "").strip().lower()
    return not any(k in s for k in _STATUS_NAO_PAGO)


FAIXA_RENTE_AO_TETO = 0.8      # valor individual entre 80% e 100% do limite = "encaixado" no teto


def _prioridade(intervalo_mediano: float | None, razao_soma: float, n: int,
                fracao_rente_ao_teto: float = 0.0) -> float:
    """0-1: ordem da FILA (não probabilidade de fraude).

    O peso maior é o do valor RENTE AO TETO: comprar três vezes por R$ 59 mil quando o limite é R$ 59,9
    mil denuncia encaixe deliberado; comprar duzentas vezes por R$ 5 mil é rotina de almoxarifado. Foi o
    que separou o joio no dado real — sem isso, TODOS os primeiros colocados saturavam em 1,00 e a fila
    não ordenava nada. A soma entra em escala logarítmica pelo mesmo motivo (60× e 22× o teto precisam
    se distinguir), e a proximidade temporal continua, com peso menor."""
    import math
    p_teto = max(0.0, min(1.0, fracao_rente_ao_teto))
    p_tempo = 0.5 if intervalo_mediano is None else max(0.0, min(1.0, (60 - intervalo_mediano) / 60))
    p_soma = max(0.0, min(1.0, math.log10(max(razao_soma, 1.0)) / 2.0))    # 1×→0 · 10×→0,5 · 100×→1
    p_n = max(0.0, min(1.0, (n - MIN_OBS) / 20.0))
    return round(0.45 * p_teto + 0.25 * p_soma + 0.20 * p_tempo + 0.10 * p_n, 3)


def triagem(con: sqlite3.Connection, *, exercicio: int, tipo: str = "compras",
            min_obs: int = MIN_OBS, limite_ug: str | None = None) -> dict:
    """Fila de candidatos ao P4 (`candidato_p4`) no exercício, pela ótica do pagamento (OB do SIAFE).

    Retorna {candidatos:[...], obs_lidas, obs_descartadas_status, obs_descartadas_credor, limite, ato}.
    Cada candidato traz UG, credor, n_obs, soma, intervalo mediano, prioridade, processos e a ressalva
    honesta do que a fonte NÃO permite afirmar."""
    con.row_factory = sqlite3.Row
    cols = {r[1] for r in con.execute("PRAGMA table_info(ob_orcamentaria_siafe)")}
    from compliance_agent.dominio.pagamento import ob_paga_sql   # devolvida pelo banco, reemitida e complementar não somam
    sql = (f"SELECT ug_emitente, credor, nome_credor, data_emissao, valor, processo, numero_ob, ({ob_paga_sql(con)}) AS paga"
           + (", nl" if "nl" in cols else ", NULL AS nl") + " FROM ob_orcamentaria_siafe WHERE exercicio = ?")
    params: list = [exercicio]
    if limite_ug:
        sql += " AND ug_emitente = ?"
        params.append(limite_ug)
    linhas = con.execute(sql, params).fetchall()
    limite = limite_dispensa(exercicio, tipo)
    nao_contratacao = _nl_nao_contratacao(con, exercicio)
    grupos: dict[tuple, list[dict]] = {}
    desc_status = desc_credor = desc_natureza = 0
    for r in linhas:
        if not r["paga"]:
            desc_status += 1
            continue
        nome = (r["nome_credor"] or "").strip()
        # Duas peneiras: o regex local (tributo, folha, precatório, concessionária) MAIS o
        # classificador canônico da casa. Medido no dado real em 2026-07-27: 70 dos 1.240
        # candidatos eram ente público que o regex local deixava passar — "Fundo Municipal de
        # Saúde de Itaboraí" liderava a fila de 2024. Repasse fundo-a-fundo do SUS é transferência
        # legal, não contratação: fracionar é juridicamente impossível ali.
        if not nome or credor_nao_licitavel(nome):
            desc_credor += 1
            continue
        if (r["ug_emitente"], r["nl"]) in nao_contratacao:
            desc_natureza += 1                 # DEA / indenização / sentença pela natureza do empenho
            continue
        valor = float(r["valor"] or 0)
        if valor <= 0 or valor >= limite:      # acima do teto ⇒ não é a manobra da dispensa por valor
            continue
        chave = (r["ug_emitente"], (r["credor"] or nome).strip())
        grupos.setdefault(chave, []).append(
            {"data": _data(r["data_emissao"]), "valor": valor, "processo": r["processo"],
             "numero_ob": r["numero_ob"], "nome_credor": nome})
    candidatos = []
    desc_processo_unico = 0
    for (ug, credor), obs in grupos.items():
        if len(obs) < min_obs:
            continue
        # FRACIONAMENTO é picar a MESMA necessidade em CONTRATAÇÕES separadas. Várias Ordens Bancárias
        # do MESMO processo são parcelas de um contrato só (medido no real: 84 OBs no mesmo dia ao
        # mesmo credor). Exige-se, portanto, pelo menos `min_obs` PROCESSOS distintos.
        processos_distintos = {o["processo"] for o in obs if o["processo"]}
        if len(processos_distintos) < min_obs:
            desc_processo_unico += 1
            continue
        soma = sum(o["valor"] for o in obs)
        if soma <= limite:
            continue
        rente = [o for o in obs if o["valor"] >= limite * FAIXA_RENTE_AO_TETO]
        datas = sorted(o["data"] for o in obs if o["data"])
        intervalos = [(b - a).days for a, b in zip(datas, datas[1:])] if len(datas) > 1 else []
        mediana = statistics.median(intervalos) if intervalos else None
        candidatos.append({
            "grau": "a_verificar",             # NUNCA vermelho: falta objeto e modalidade
            "natureza_sinal": SINAL,
            "ug_emitente": ug, "credor": credor, "nome_credor": obs[0]["nome_credor"],
            "exercicio": exercicio, "n_obs": len(obs), "n_processos": len(processos_distintos),
            "soma": round(soma, 2),
            "limite_dispensa": limite, "razao_soma_limite": round(soma / limite, 2),
            "intervalo_mediano_dias": mediana,
            "primeira_ob": datas[0].isoformat() if datas else None,
            "ultima_ob": datas[-1].isoformat() if datas else None,
            "n_rente_ao_teto": len(rente),
            "prioridade": _prioridade(mediana, soma / limite, len(obs), len(rente) / len(obs)),
            "processos": [o["processo"] for o in obs if o["processo"]][:20],
            "obs": [o["numero_ob"] for o in obs][:20],
            "resumo": (f"{len(obs)} Ordens Bancárias ({len(processos_distintos)} processos distintos) "
                       f"pagas à mesma empresa pela UG {ug} em {exercicio}, "
                       f"todas abaixo do limite de dispensa (R$ {moeda(limite)}) e somando "
                       f"R$ {moeda(soma)} — {soma/limite:.1f}× o teto"
                       + (f", com intervalo mediano de {mediana:.0f} dia(s) entre pagamentos" if mediana
                          is not None else "")
                       + (f". {len(rente)} pagamento(s) ficaram RENTES ao teto (≥80% do limite) — encaixe "
                          "no valor da dispensa é o sinal mais forte desta família" if rente else "") + "."),
            "natureza": NATUREZA,
            "acao": ("puxar os processos listados (SEI) e verificar OBJETO e MODALIDADE; o P4 (mesmo objeto em "
                     "contratações distintas, art. 75, §1º) decide. Contrato licitado, ata de registro de preços "
                     "ou hipótese própria de dispensa/inexigibilidade encerram o candidato."),
            "ressalva": ("CANDIDATO AO P4, não achado: o SIAFE não informa o OBJETO nem a MODALIDADE da "
                         "contratação, e seu número de processo não casa com o do SEI — por isso nada se "
                         "afirma aqui. Pagamento ≠ irregularidade; presunção de legitimidade."),
            "fundamento": f"art. 75, §1º, I e II, Lei 14.133/2021 · limite do exercício: {ato_normativo(exercicio)}",
            "fonte": FONTE,
        })
    candidatos.sort(key=lambda c: (-c["prioridade"], -c["soma"]))
    return {"candidatos": candidatos, "obs_lidas": len(linhas),
            "obs_descartadas_status": desc_status, "obs_descartadas_credor": desc_credor,
            "obs_descartadas_natureza": desc_natureza, "natureza_sinal": SINAL,
            "grupos_descartados_processo_unico": desc_processo_unico,
            "exercicio": exercicio, "limite_dispensa": limite, "ato": ato_normativo(exercicio),
            "fonte": FONTE, "natureza": NATUREZA}


# ──────────────────────────────────────────────────────────────────────────────────────────
# DISCRIMINANTE FINAL — a contratação era DIRETA?
#
# A fila acima é TRIAGEM, não achado. Pagamentos fracionados sob contrato LICITADO são execução
# normal de contrato; sob contratação DIRETA repetida ao mesmo credor, na mesma unidade e no
# mesmo exercício, é o que o art. 75, § 1º da Lei 14.133/2021 veda. Sem este discriminante a
# fila mistura as duas coisas e obriga o analista a abrir cada uma.
#
# O cruzamento possível é por FORNECEDOR + UNIDADE + EXERCÍCIO: o campo `processo` do SIAFE é
# número interno e NÃO casa com o `sei_norm` do TCE-RJ (já verificado). Isso produz falso
# negativo quando o nome está grafado de outro jeito — e falso negativo é o erro tolerável aqui.

_SUFIXOS_SOCIETARIOS = re.compile(
    # "S/A" com barra é a grafia mais comum no cadastro e não passava por `S\.?\s?A`.
    r"\b(?:LTDA|EIRELI|S[./\s]?A|ME|EPP|EI|MEI|SS|SOCIEDADE\s+SIMPLES)\b\.?", re.IGNORECASE)


def normalizar_fornecedor(nome: str) -> str:
    """Nome comparável entre bases: sem acento, sem pontuação, sem sufixo societário.

    "ACME SERVICOS LTDA", "Acme Serviços Ltda." e "ACME SERVICOS S/A" viram a mesma chave —
    são a mesma empresa para efeito deste cruzamento, e tratá-las como distintas produziria
    falso negativo em massa.
    """
    import unicodedata

    t = "".join(c for c in unicodedata.normalize("NFD", str(nome or ""))
                if unicodedata.category(c) != "Mn").upper()
    t = _SUFIXOS_SOCIETARIOS.sub(" ", t)
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]+", " ", t)).strip()


def fornecedor_teve_direta(con: sqlite3.Connection, grupo: dict) -> bool | None:
    """O fornecedor do grupo aparece no registro de contratações DIRETAS do TCE-RJ, neste
    exercício?

    ATENÇÃO AO QUE ESTA FUNÇÃO **NÃO** RESPONDE. Ela não diz que ESTA despesa foi direta. A
    unidade ficou FORA da chave porque as duas bases a guardam de formas incompatíveis: o
    TCE-RJ por nome ("SEPLAG - Secretaria de Estado de Planejamento e Gestão") e o SIAFE por
    código ("294200"), e o mapa de códigos disponível cobre 3% das UGs da fila. Com a unidade
    na chave, o cruzamento confirmava ZERO de 1.175 grupos — um discriminante que nunca
    discrimina não é conservador, é inútil.

    Então `True` significa: *este fornecedor teve contratação direta registrada no Estado neste
    exercício*. É sinal de triagem — sobe a prioridade do grupo, não fecha juízo sobre ele. Por
    isso o nome da função diz "fornecedor teve", e não "confirmar".

    `None` quando não há registro, e `None` NUNCA vira `False`: ausência de prova de dispensa
    não é prova de licitação.
    """
    alvo = normalizar_fornecedor(grupo.get("nome_credor"))
    if not alvo:
        return None                      # nome vazio casaria com tudo — o pior falso positivo
    try:
        rows = con.execute(
            "SELECT fornecedor FROM compras_diretas_tcerj WHERE ano_processo = ?",
            (int(grupo.get("exercicio") or 0),),
        ).fetchall()
    except (sqlite3.OperationalError, TypeError, ValueError):
        return None
    for r in rows:
        nome = r["fornecedor"] if isinstance(r, sqlite3.Row) else r[0]
        if normalizar_fornecedor(nome) == alvo:
            return True
    return None
