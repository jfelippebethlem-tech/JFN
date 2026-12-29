# -*- coding: utf-8 -*-
"""Índice de Direcionamento de Certame — score contextual agregado 0-100 (Task 4.3 da F4).

Método (docs/BENCHMARKS-EXTERNOS.md §3.2 — CRI/Fazekas + OCP/Cardinal + ARACHNE):
  1. Flags agrupados em 7 FAMÍLIAS (`FAMILIAS`: transparencia, competicao, conluio,
     fraude_cadastral, preco, execucao, certame_ata); **MÁXIMO por família** antes de ponderar — nunca soma: evita dupla
     contagem de flags correlacionados (single-bidding + poucos licitantes + cláusula
     restritiva são o MESMO fenômeno visto por 3 janelas).
  2. Score 0-100 = média ponderada (`_PESOS_FAMILIA`) das famílias APURÁVEIS, renormalizada
     pelos pesos apuráveis — família INDISPONÍVEL não zera nem pontua (INDISPONÍVEL ≠ 0);
     ela só reduz `confianca` = famílias apuráveis / 7.
  3. **Materialidade NUNCA entra no risco** (padrão TCU): `prioridade = score ×
     log1p(valor_total_certame)` — certame caro sobe na fila, não no risco.
  4. Matriz S×V (severidade × verossimilhança 1-5) com nível e ação da régua única
     `escalada.nivel_sv` — a mesma da ficha de cláusula (`relatorio_direcionamento._matriz_risco`).

DECISÕES DE JOIN (verificadas contra data/compliance.db em 2026-07-19):
  • `clausula_veredito.numero_controle_pncp` CASA com `pncp_resultado.certame` (mesma chave
    de COMPRA "-1-"; 226 casamentos reais) → restritividade entra na família COMPETICAO.
  • `contrato_aditivo.numero_controle_pncp` é chave de CONTRATO ("-2-") ≠ chave de compra
    ("-1-"), e o join DIRETO entre elas dá zero — isto continua verdade. O que NÃO era verdade
    é a conclusão que estava aqui ("não há tabela-ponte compra→contrato"): a ponte já estava no
    dado, em `pcrj_contratos.numero_compra`, preenchida em 92% dos contratos. Medido em
    2026-07-29: 4.120 contratos casam com `pncp_resultado`, cobrindo 2.058 dos 17.242 certames
    (11,9%), e 244 chegam à cadeia completa certame→contrato→aditivo.
    Use `compliance_agent/ponte_compra_contrato.py`. A família EXECUCAO deixa de ser
    indisponível POR CONSTRUÇÃO e passa a ser indisponível por COBERTURA — 11,9% é pouco, e é a
    diferença entre "não dá para saber" e "não existe vínculo".
  • `preco_referencia_cache` é chaveada por CATMAT, que `pncp_resultado` não tem → sobrepreço
    usa a mediana de `pncp_resultado.valor_unitario` do mesmo item normalizado (`_norm_item`),
    entre OUTROS certames (guarda anti-artefato de 10% da mediana, como `comparador_precos`).
  • Licitante único: o registro PNCP típico só traz o VENCEDOR (ordem_classificacao=1) —
    "1 fornecedor distinto" NÃO prova licitante único. O flag só é apurável quando há lances
    em `proposta_item` (a ata lista TODOS os proponentes) ou quando o próprio PNCP registrou
    ordem>1 (prova de que classificações além do vencedor foram gravadas).

REGRAS DE HONESTIDADE: indício ≠ acusação (presunção de legitimidade); tabela ausente =
fonte não coletada = INDISPONÍVEL; score = indício interno de priorização, nunca conclusão.
⚠️ Pesos = ponto de partida dos benchmarks; ARACHNE ensina que score sem calibração local
vira ruído — recalibrar contra desfechos RJ (vencedor depois sancionado, sobrepreço real).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import time
from collections import Counter, defaultdict

from compliance_agent.limites_aditivo import teto_acrescimo as _teto_acrescimo
from compliance_agent.collectors.pncp import MODALIDADE_NOME
from compliance_agent.cruzamentos_intel import _mediana, _norm_item, comparabilidade_item
from compliance_agent.editais.db import DDL_CERTAME_INDICE, SCORE_DIRECIONAMENTO, conectar, conectar_ro, consultar
from compliance_agent.editais.escalada import REGUA_SV, nivel_sv
from compliance_agent.editais.screens_conluio import screens
from compliance_agent.sancao_abrangencia import vigente_em

FAMILIAS = ("transparencia", "competicao", "conluio", "fraude_cadastral", "preco", "execucao",
            "certame_ata")

# ── Pesos por família (Σ=1.0). Fundamento: Banca d'Italia (Decarolis-Giorgiantonio 2022) —
# flags de DISCRICIONARIEDADE/competição predizem corrupção; urgência/publicidade foram não
# ou negativamente correlacionados → competicao+conluio carregam metade do peso e
# transparencia fica no piso. CRI/Fazekas: componente só pesa se prediz single-bidding e
# correlaciona com sobrepreço → preco/fraude_cadastral intermediários; execucao (aditivos)
# é sinal tardio (já contratado) → peso menor.
_PESOS_FAMILIA = {
    "transparencia": 0.10,
    "competicao": 0.25,
    "conluio": 0.25,
    "fraude_cadastral": 0.15,
    "preco": 0.15,
    "execucao": 0.10,
    # o que de fato OCORREU na sessão (certame_julgamento): inabilitação em massa/trivial é o sinal
    # finalístico da barreira funcionando. Σ nominal passa de 1.0 de propósito — o score renormaliza
    # pelos pesos das famílias APURÁVEIS, então certames sem ata persistida ficam idênticos.
    "certame_ata": 0.12,
}

# Faixas do score 0-100 (contrato da tabela certame_indice)
FAIXA_BAIXO_MAX = 25.0
FAIXA_MEDIO_MAX = 50.0
FAIXA_ALTO_MAX = 75.0

LIMIAR_DRIVER = 0.5            # família ≥ 0.5 vira driver (flag máximo + evidência textual)

# Modalidades PNCP (Manual de Integração PNCP / Lei 14.133): 8=dispensa (art. 75),
# 9=inexigibilidade (art. 74). Inexigibilidade = juízo discricionário puro → intensidade
# máxima (Banca d'Italia: discricionariedade é o preditor); dispensa tem hipóteses objetivas.
MODALIDADE_DISPENSA = 8
MODALIDADE_INEXIGIBILIDADE = 9
# Credenciamento (12) NÃO é procedimento com disputa: contrata-se TODO mundo que atende aos
# requisitos, sem competição entre os credenciados (Lei 14.133 art. 79). Ele não estava
# previsto aqui, e o `else` da família de transparência afirmava "procedimento com disputa"
# para qualquer código fora de 8 e 9 — afirmação FALSA num documento de fiscalização. Hoje
# o defeito é latente (o coletor só traz 4, 6, 8 e 9), mas basta alguém ampliar
# MODALIDADES_PADRAO para ele acordar.
MODALIDADE_CREDENCIAMENTO = 12
VALOR_FLAG_CREDENCIAMENTO = 0.5   # sem disputa, mas com regra objetiva de adesão: entre dispensa e nada
VALOR_FLAG_INEXIGIBILIDADE = 1.0
VALOR_FLAG_DISPENSA = 0.7
VALOR_FLAG_SEM_DATA_PUB = 0.4  # registro incompleto no PNCP = opacidade documental (fraca)

# Competição: gradação por nº de proponentes (CRI usa single-bidding como âncora)
VALOR_LICITANTE_UNICO = 1.0
VALOR_DOIS_LICITANTES = 0.5
VALOR_TRES_LICITANTES = 0.25
MIN_LICITANTES_SAUDAVEL = 4    # ≥4 proponentes → flag de competição = 0

ESCALA_FANTASMA = 100.0        # fantasma_score.score é 0-100 (observado 0-68 na base)
SOBREPRECO_FATOR = 2.0         # razão preço/mediana que satura o flag em 1.0 (≥2× = clássico)
MIN_AMOSTRA_PRECO = 5          # mediana só com ≥5 preços de OUTROS certames (robustez)
PISO_ARTEFATO = 0.10           # preço <10% da mediana = artefato de unidade (comparador_precos)

# Execução: Lei 14.133 art. 125 — acréscimo contratual limitado a 25%.
# O teto vem da fonte única `limites_aditivo` (era a 6ª cópia do número no projeto).
LIMITE_ADITIVO_LEGAL = _teto_acrescimo(None)
# NOTA de leitura: 0.5 aqui é a NOTA do driver quando o acréscimo passou da metade do teto sem
# estourá-lo — é pontuação do índice, não percentual legal. Nome mantido por compatibilidade.
VALOR_ADITIVO_METADE_LIMITE = 0.5

FAIXAS_ROTULO = ("BAIXO", "MEDIO", "ALTO", "EXTREMO")


def _so_digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _flag(nome: str, valor: float, evidencia: str) -> dict:
    return {"flag": nome, "valor": round(min(1.0, max(0.0, valor)), 3), "evidencia": evidencia}


def _familia(flags: list[dict], fonte: str, nota: str | None = None) -> dict:
    """Fecha a família: valor = MÁXIMO dos flags apuráveis (nunca soma — §3.2 anti-dupla-contagem).
    Sem flag apurável → INDISPONÍVEL (valor None, apuravel False)."""
    d = {"apuravel": bool(flags), "valor": max((f["valor"] for f in flags), default=None),
         "flags": flags, "fonte": fonte}
    if nota:
        d["nota"] = nota
    return d


# ───────────────────────────── contexto do certame (pncp_resultado) ─────────────────────────────
def _contexto_pncp(conn: sqlite3.Connection, certame: str) -> dict:
    rows = consultar(conn, "SELECT modalidade, data_pub, fornecedor_cnpj, ordem_classificacao, "
                           "valor_homologado, valor_unitario, item_descricao FROM pncp_resultado "
                           "WHERE certame=?", (certame,))
    vencedores = sorted({_so_digitos(r[2]) for r in rows
                         if r[2] and (r[3] == 1 or r[3] is None)})
    itens_vencedor = [(r[6], r[5]) for r in rows
                      if (r[3] == 1 or r[3] is None) and r[6] and r[5] and r[5] > 0]
    return {
        "tem_dado": bool(rows),
        "modalidade": next((r[0] for r in rows if r[0] is not None), None),
        "data_pub": next((r[1] for r in rows if r[1]), None),
        "vencedores": vencedores,
        "n_forn_ordem": len({r[2] for r in rows if r[2] and r[3] is not None}),
        "tem_ordem_alem_do_1o": any(r[3] is not None and r[3] > 1 for r in rows),
        "valor_total": sum(r[4] for r in rows if (r[3] == 1 or r[3] is None) and r[4]) or 0.0,
        "itens_vencedor": itens_vencedor,
    }


# ───────────────────────────────────── famílias ─────────────────────────────────────
def _f_transparencia(ctx: dict) -> dict:
    if not ctx["tem_dado"]:
        return _familia([], "pncp_resultado", "certame sem registro em pncp_resultado")
    flags = []
    mod = ctx["modalidade"]
    # o nome vem de MODALIDADE_NOME (Manual de Integração do PNCP), que existia no projeto e
    # nunca tinha sido usada: o dossiê saía dizendo "modalidade 6", código cru num entregável.
    nome = MODALIDADE_NOME.get(mod)
    rot = f"modalidade {mod} ({nome})" if nome else f"modalidade {mod}"
    if mod == MODALIDADE_INEXIGIBILIDADE:
        flags.append(_flag("contratacao_direta", VALOR_FLAG_INEXIGIBILIDADE,
                           f"{rot} = inexigibilidade (art. 74 Lei 14.133) — sem disputa"))
    elif mod == MODALIDADE_DISPENSA:
        flags.append(_flag("contratacao_direta", VALOR_FLAG_DISPENSA,
                           f"{rot} = dispensa (art. 75 Lei 14.133) — sem disputa"))
    elif mod == MODALIDADE_CREDENCIAMENTO:
        flags.append(_flag("contratacao_direta", VALOR_FLAG_CREDENCIAMENTO,
                           f"{rot} = credenciamento (art. 79 Lei 14.133) — contratação de TODOS "
                           "os que atendem aos requisitos, sem disputa entre eles"))
    elif nome:
        flags.append(_flag("contratacao_direta", 0.0, f"{rot} — procedimento com disputa"))
    else:
        # código fora da tabela de domínio: não afirmar nem disputa nem ausência dela.
        flags.append(_flag("contratacao_direta", 0.0,
                           f"{rot} — código fora da tabela de domínio do PNCP; "
                           "natureza do procedimento INDISPONÍVEL"))
    flags.append(_flag("sem_data_publicacao", 0.0 if ctx["data_pub"] else VALOR_FLAG_SEM_DATA_PUB,
                       f"data de publicação: {ctx['data_pub'] or 'AUSENTE no registro PNCP'}"))
    return _familia(flags, "pncp_resultado")


def _f_competicao(conn: sqlite3.Connection, certame: str, ctx: dict) -> dict:
    flags = []
    forn_propostas = {r[0] for r in consultar(conn, "SELECT DISTINCT fornecedor_cnpj FROM proposta_item "
                                                    "WHERE certame=?", (certame,))}
    # 3ª fonte: a ATA julgada nomeia quem participou (certame_julgamento.licitantes — ponte
    # ata_para_julgamento). Fonte real de contagem; registro PNCP só do vencedor continua
    # NÃO provando licitante único (ver docstring).
    row = consultar(conn, "SELECT licitantes FROM certame_julgamento WHERE certame=?", (certame,))
    n_ata = int(row[0][0] or 0) if row else 0
    if forn_propostas or ctx["tem_ordem_alem_do_1o"] or n_ata:
        n = max(len(forn_propostas), ctx["n_forn_ordem"], n_ata)
        valor = (VALOR_LICITANTE_UNICO if n <= 1 else
                 VALOR_DOIS_LICITANTES if n == 2 else
                 VALOR_TRES_LICITANTES if n < MIN_LICITANTES_SAUDAVEL else 0.0)
        nome = "licitante_unico" if n <= 1 else "poucos_licitantes"
        flags.append(_flag(nome, valor, f"{n} proponente(s) distinto(s) "
                           f"(proposta_item={len(forn_propostas)}, pncp ordem={ctx['n_forn_ordem']}, "
                           f"ata={n_ata})"))
    # restritividade de cláusulas (clausula_veredito casa por numero_controle_pncp — 226 na base)
    ver = consultar(conn, "SELECT score_final, veredito, forca_e7, sumula FROM clausula_veredito "
                          "WHERE numero_controle_pncp=? AND score_final IS NOT NULL", (certame,))
    if ver:
        top = max(ver, key=lambda r: r[0])
        flags.append(_flag("clausula_restritiva", top[0] / 10.0,
                           f"veredito '{top[1]}' escore {top[0]}/10 (força E7: {top[2]}"
                           + (f"; {top[3]}" if top[3] else "") + ")"))
        # efeito COMBINADO (doutrina E7/direcionamento_conjunto): várias cláusulas restritivas
        # fecham o certame mesmo quando cada uma isolada seria defensável
        n_restritivas = sum(1 for r in ver if r[0] >= SCORE_DIRECIONAMENTO)
        if n_restritivas >= 2:
            flags.append(_flag("efeito_combinado",
                               0.85 if n_restritivas >= 3 else 0.6,
                               f"{n_restritivas} cláusulas com escore ≥{SCORE_DIRECIONAMENTO}/10 no mesmo edital — "
                               "efeito combinado (Súmula TCU 272; Lei 14.133 art. 9º I)"))
    return _familia(flags, "proposta_item + pncp_resultado + clausula_veredito")


def _f_certame_ata(conn: sqlite3.Connection, certame: str) -> dict:
    """O que de fato OCORREU na sessão (certame_julgamento, persistido por editais/db.salvar_julgamento):
    inabilitação em massa, inabilitação por motivo TRIVIAL sem saneamento (art. 64 §1º c/c art. 12 III)
    e licitante único efetivo. Tabela ausente/vazia → INDISPONÍVEL (nunca 0)."""
    rows = consultar(conn, "SELECT licitantes, inabilitados, trivialidade_json, houve_diligencia "
                           "FROM certame_julgamento WHERE certame=?", (certame,))
    if not rows:
        return _familia([], "certame_julgamento")
    lic, inab, triv_json, _dil = rows[0]
    flags = []
    if lic and lic > 0 and inab is not None:
        taxa = inab / lic
        if taxa >= 1 / 3:
            flags.append(_flag("inabilitacao_em_massa", 0.85 if taxa >= 2 / 3 else 0.6,
                               f"{inab}/{lic} licitantes eliminados na sessão ({taxa:.0%})"))
        if lic - inab <= 1 and lic >= 2:
            flags.append(_flag("licitante_unico_efetivo", 0.85,
                               f"dos {lic} licitantes, restou {lic - inab} após as eliminações"))
    triv = json.loads(triv_json) if triv_json else {}
    v = triv.get("violacoes_saneamento") or 0
    if v:
        flags.append(_flag("inabilitacao_trivial_sem_saneamento",
                           0.85 if (v >= 2 or (triv.get("taxa_trivial") or 0) >= 0.5) else 0.6,
                           f"{v} eliminação(ões) por motivo TRIVIAL sem diligência de saneamento — "
                           "art. 64 §1º c/c art. 12 III da Lei 14.133/2021"))
    return _familia(flags, "certame_julgamento (resultado da ata persistido)")


def _f_conluio(conn: sqlite3.Connection, certame: str) -> dict:
    try:
        s = screens(conn, certame)  # já é honesto: confianca=0 quando nada era apurável
    except sqlite3.OperationalError:  # proposta_item ainda não criada = fonte não coletada
        s = None
    if not s or s["confianca"] <= 0:
        return _familia([], "screens_conluio(proposta_item)",
                        "sem lances/vetores apuráveis (screens exigem ≥3 lances)")
    ev = ", ".join(s["flags"]) if s["flags"] else "nenhum screen disparado"
    flags = [_flag("screens_conluio", s["score_conluio"],
                   f"{len(s['flags'])} screen(s) OCDE: {ev} (n_lances={s['n_lances']}, "
                   f"confianca screens={s['confianca']})")]
    return _familia(flags, "screens_conluio(proposta_item)")


def _f_fraude_cadastral(conn: sqlite3.Connection, ctx: dict) -> dict:
    if not ctx["vencedores"]:
        return _familia([], "fantasma_score + sancoes_federais",
                        "vencedor não identificado no certame")
    flags = []
    for cnpj in ctx["vencedores"]:
        fs = consultar(conn, "SELECT score, classificacao FROM fantasma_score WHERE cnpj=?", (cnpj,))
        if fs:
            sc, cla = fs[0]
            flags.append(_flag("vencedor_fantasma", (sc or 0) / ESCALA_FANTASMA,
                               f"vencedor {cnpj}: fantasma_score {sc}/100 ({cla})"))
    # sanção VIGENTE À ÉPOCA da publicação pela régua única `sancao_abrangencia.vigente_em` (O4.11, 24/11/2026):
    # fim aberto só conta quando a categoria NÃO é "com prazo determinado" (682 linhas sem data final no snapshot)
    if ctx["data_pub"] and consultar(conn, "SELECT 1 FROM sancoes_federais LIMIT 1"):
        sancionados = []
        for cnpj in ctx["vencedores"]:
            hit = [(cad, ini, fim) for cad, ini, fim, cat in consultar(
                       conn, "SELECT cadastro, data_inicio, data_fim, categoria FROM sancoes_federais "
                             "WHERE REPLACE(REPLACE(REPLACE(cpf_cnpj,'.',''),'/',''),'-','')=? "
                             "AND data_inicio<=? AND (data_fim IS NULL OR data_fim>=?)",
                       (cnpj, ctx["data_pub"], ctx["data_pub"]))
                   if vigente_em({"data_inicio": ini, "data_fim": fim, "categoria": cat}, ctx["data_pub"])]
            if hit:
                sancionados.append((cnpj, hit[0]))
        if sancionados:
            c, (cad, ini, fim) = sancionados[0]
            flags.append(_flag("sancao_vigente_a_epoca", 1.0,
                               f"vencedor {c} com sanção {cad} vigente na publicação "
                               f"({ini} → {fim or 'aberta'})"))
        else:
            flags.append(_flag("sancao_vigente_a_epoca", 0.0,
                               "nenhum vencedor sancionado na data de publicação"))
    return _familia(flags, "fantasma_score + sancoes_federais")


_PRECOS: tuple = (None, 0.0, {})     # (base, quando, {item normalizado: [(certame, unitário)]})


def _precos_por_item(conn: sqlite3.Connection) -> dict[str, list[tuple[str, float]]]:
    """Preços do PNCP por item normalizado, agrupados uma vez e guardados por até 10 min enquanto a tabela não muda. Refeito a
    cada certame, o índice levava 5 h (136 mil descrições × 6 mil certames, 25/12/2026)."""
    global _PRECOS
    base = (conn.execute("PRAGMA database_list").fetchone()[2], *conn.execute("SELECT count(*), max(rowid) FROM pncp_resultado").fetchone())
    if not base[0] or _PRECOS[0] != base or time.monotonic() - _PRECOS[1] > 600:
        por: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for c, d, v in consultar(conn, "SELECT certame, item_descricao, valor_unitario FROM pncp_resultado WHERE valor_unitario > 0", ()):
            por[_norm_item(d or "")].append((c, v))
        _PRECOS = (base, time.monotonic(), dict(por))
    return _PRECOS[2]


def _f_preco(conn: sqlite3.Connection, certame: str, ctx: dict) -> dict:
    """Sobrepreço do VENCEDOR vs mediana do item normalizado em OUTROS certames (outlier local,
    não threshold universal — Cardinal). preco_referencia_cache (CATMAT) não é joinável (ver
    docstring do módulo)."""
    melhor: tuple[float, str, str] | None = None
    apuravel = False
    for desc, vu in ctx["itens_vencedor"]:
        base = _norm_item(desc)
        if not base:
            continue
        precos = sorted(v for c, v in _precos_por_item(conn).get(base, ()) if c != certame)
        if len(precos) < MIN_AMOSTRA_PRECO:
            continue
        med = _mediana(precos)
        if not med or vu < PISO_ARTEFATO * med:
            continue  # artefato de unidade/embalagem — não comparar
        apuravel = True
        razao = vu / med
        valor = max(0.0, min(1.0, (razao - 1.0) / (SOBREPRECO_FATOR - 1.0)))
        comp, motivo = comparabilidade_item(desc)
        ev = (f"item '{desc[:60]}': unitário do vencedor {vu:,.2f} = {razao:.2f}× a mediana "
              f"{med:,.2f} de {len(precos)} preços em outros certames")
        if comp == "FRACA":
            ev += f" — COMPARAÇÃO FRACA: {motivo}"
        if melhor is None or valor > melhor[0]:
            melhor = (valor, ev, comp)
    if not apuravel:
        return _familia([], "pncp_resultado.valor_unitario (mediana por item)",
                        f"sem item com ≥{MIN_AMOSTRA_PRECO} preços comparáveis em outros certames")
    # `comparabilidade` é campo ADITIVO: o `valor` do flag NÃO muda. Mexer no score sem
    # recalibrar contra desfechos reais só trocaria um viés por outro (ver docstring do módulo).
    fl = _flag("sobrepreco_vs_mediana", melhor[0], melhor[1])
    fl["comparabilidade"] = melhor[2]
    return _familia([fl], "pncp_resultado.valor_unitario (mediana por item)")


def _f_execucao(conn: sqlite3.Connection, certame: str, ctx: dict) -> dict:
    """Aditivos do contrato decorrente da compra. PONTE DE DUAS PERNAS (destravada 2026-07-20):
    compra ("-1-") → `pcrj_contratos.numero_compra` → contrato ("-2-") → `contrato_aditivo`.
    O coletor de contratos sempre gravou `numeroControlePncpCompra`; o join é que não a usava.
    Denominador preferencial = valor_inicial do CONTRATO (base correta do art. 125); fallback
    honesto = valor homologado do certame."""
    contratos = consultar(conn, "SELECT numero_controle_pncp, valor_inicial FROM pcrj_contratos "
                                "WHERE numero_compra=?", (certame,))
    # fallback legado: alguma base pode ter aditivos gravados direto na chave da compra
    chaves = [r[0] for r in contratos] or [certame]
    marks = ",".join("?" for _ in chaves)
    rows = consultar(conn, f"SELECT numero_controle_pncp, valor_acrescido FROM contrato_aditivo "
                           f"WHERE numero_controle_pncp IN ({marks})", tuple(chaves))
    base = sum(r[1] for r in contratos if r[1]) or ctx["valor_total"]
    if not rows or not base:
        nota = ("compra sem contrato vinculado (numero_compra) nem aditivo na base — "
                "ausência de vínculo ≠ ausência de aditivo")
        return _familia([], "pcrj_contratos.numero_compra → contrato_aditivo", nota)
    acrescido = sum(r[1] for r in rows if r and r[1])
    flags = []
    pct = acrescido / base
    valor = (1.0 if pct > LIMITE_ADITIVO_LEGAL else
             VALOR_ADITIVO_METADE_LIMITE if pct > LIMITE_ADITIVO_LEGAL / 2 else 0.0)
    flags.append(_flag("aditivo_relevante", valor,
                       f"acréscimos somam {pct:.1%} do valor-base ({'contrato' if contratos else 'homologado'}) "
                       f"em {len(rows)} termo(s) — limite legal {LIMITE_ADITIVO_LEGAL:.0%}, art. 125 Lei 14.133"))
    if len(rows) >= 3:
        flags.append(_flag("aditivos_em_serie", 0.6,
                           f"{len(rows)} termos aditivos no(s) contrato(s) da compra — change orders em "
                           "série (red-flag OCDE/Banco Mundial)"))
    return _familia(flags, "pcrj_contratos.numero_compra → contrato_aditivo")


# ───────────────────────────── agregação, matriz e persistência ─────────────────────────────
def _faixa(score: float) -> str:
    return ("BAIXO" if score < FAIXA_BAIXO_MAX else "MEDIO" if score < FAIXA_MEDIO_MAX
            else "ALTO" if score < FAIXA_ALTO_MAX else "EXTREMO")


# nenhuma família com dado. Até 25/12/2026 saía «BAIXO»: 3.225 dos 6.002 certames indexados eram falta de dado
INDETERMINADO = "INDETERMINADO"


def matriz_sv(faixa: str, confianca: float, n_drivers: int) -> dict:
    """Matriz Severidade × Verossimilhança (escala 1-5 cada; nível e ação pela régua única
    `escalada.nivel_sv`). Severidade = dano potencial (faixa do score); Verossimilhança = robustez
    do indício (nº de famílias concordantes; teto 3 com confianca <0.5 — sem dado, não passa de
    'possível'). Certame INDETERMINADO não tem matriz: {}."""
    if faixa == INDETERMINADO:
        return {}
    sev = {"EXTREMO": 5, "ALTO": 4, "MEDIO": 3, "BAIXO": 2}[faixa]
    ver = 5 if n_drivers >= 3 else 4 if n_drivers == 2 else 3 if n_drivers == 1 else 2
    if confianca < 0.5:
        ver = min(ver, 3)
    prod = sev * ver
    nivel, acao = nivel_sv(prod)
    return {"severidade": sev, "verossimilhanca": ver, "produto": prod, "nivel": nivel,
            "acao": acao, "regua": REGUA_SV}


# ── por que está INDETERMINADO (29/12/2026: 1.637 certames saíam como vazio mudo) ──
_DESFECHO_ITEM = {"Deserto": "DESERTA", "Fracassado": "FRACASSADA", "Anulado/Revogado/Cancelado": "REVOGADA_OU_ANULADA",
                  "Homologado": "HOMOLOGADA_SEM_FORNECEDOR"}
_SEM_DISPUTA = (MODALIDADE_DISPENSA, MODALIDADE_INEXIGIBILIDADE, MODALIDADE_CREDENCIAMENTO)
_AUTOS = {"sem_processo": "o PNCP não informa processo SEI legível",
          "fora_do_acervo": "o processo não está no acervo",
          "sem_peca_publica": "o processo está no acervo sem nenhuma peça marcada como pública",
          "processo_de_varios_certames": "o processo reúne mais de uma compra no PNCP, e a leitura não escolhe uma por palpite",
          "sem_texto": "peças no acervo ainda sem texto (fila de texto/OCR)",
          "aguardando_leitura": "peças com texto aguardando a leitura do julgamento",
          "lido_sem_julgamento": "peças lidas sem tela do SIGA nem ata que diga quem caiu"}


def motivo_indeterminado(conn: sqlite3.Connection, certame: str) -> tuple[str, str]:
    """(código, frase) do que o PNCP e o acervo PROVAM sobre um certame sem família apurável. Não pontua nem conclui nada."""
    d = consultar(conn, "SELECT estado, situacao, modalidade_id, modalidade, coletado_em FROM pncp_certame_datas "
                        "WHERE certame=?", (certame,))
    estado, situacao, mod, mod_nome, visto = d[0] if d else (None,) * 5
    i = consultar(conn, "SELECT n_itens, n_com_resultado, n_em_andamento, lido_em FROM pncp_certame_itens WHERE certame=?",
                  (certame,))
    n, com, andamento, lido = i[0] if i else (None,) * 4
    quando = lido or visto                  # o que vem dos itens; a situação e o cadastro têm a data deles (`visto`)

    if estado == "ausente":
        cod, frase, quando = "REMOVIDA_DO_PNCP", "a compra não existe mais no PNCP", visto
    elif (situacao or "").startswith(("Revogad", "Anulad")):
        cod, frase, quando = "REVOGADA_OU_ANULADA", f"compra {situacao.lower()}", visto
    elif n == 0:
        cod, frase = "SEM_ITENS", "compra publicada sem itens"
    elif n and not com and not andamento:
        e = consultar(conn, "SELECT itens_json FROM edital_documento WHERE numero_controle_pncp=?", (certame,))
        itens = json.loads(e[0][0] or "[]") if e else []
        nomes = {x.get("situacaoCompraItemNome") for x in itens} if len(itens) == n else set()
        cod = _DESFECHO_ITEM.get(next(iter(nomes)), "SEM_VENCEDOR") if len(nomes) == 1 else "SEM_VENCEDOR"
        rotulo = " e ".join(sorted(x.lower() for x in nomes if x)) or "encerrado(s)"
        frase = f"{n} item(ns) {rotulo}, nenhum com vencedor publicado"
    elif situacao == "Suspensa":
        cod, frase, quando = "SUSPENSA", "compra suspensa", visto
    elif mod in _SEM_DISPUTA:
        cod, frase = "SEM_DISPUTA", f"contratação direta ({mod_nome}) sem vencedor publicado"
    elif andamento:
        cod, frase = "EM_ANDAMENTO", f"{andamento} de {n} item(ns) em andamento"
    elif com:
        cod, frase = "RESULTADO_NAO_COLETADO", f"{com} item(ns) com resultado que a base ainda não gravou"
    else:
        cod, frase = "NAO_LIDA", "itens da compra ainda não lidos no PNCP"
    frase = f"{frase[0].upper()}{frase[1:]}" + (f" (PNCP, {str(quando)[:10]})." if quando else ".")

    a = consultar(conn, "SELECT estado, processo, pecas, com_texto FROM certame_autos WHERE certame=?", (certame,))
    if a:
        estado_autos, processo, pecas, com_texto = a[0]
        frase += f" Autos{' ' + processo if processo else ''}: {_AUTOS.get(estado_autos, estado_autos)}"
        frase += f" ({com_texto} de {pecas} peças com texto)." if pecas else "."
    return cod, frase


def calcular(certame: str, db_path=None) -> dict:
    """Calcula o Índice de Direcionamento do certame (leitura; não persiste).
    Devolve {certame, score 0-100, prioridade, faixa, confianca, familias, drivers, matriz_sv,
    valor_total, _nota}."""
    conn = conectar_ro(db_path)
    try:
        ctx = _contexto_pncp(conn, certame)
        familias = {
            "transparencia": _f_transparencia(ctx),
            "competicao": _f_competicao(conn, certame, ctx),
            "conluio": _f_conluio(conn, certame),
            "fraude_cadastral": _f_fraude_cadastral(conn, ctx),
            "preco": _f_preco(conn, certame, ctx),
            "execucao": _f_execucao(conn, certame, ctx),
            "certame_ata": _f_certame_ata(conn, certame),
        }
        motivo = (None, None) if any(d["apuravel"] for d in familias.values()) else motivo_indeterminado(conn, certame)
    finally:
        conn.close()

    apuraveis = {f: d for f, d in familias.items() if d["apuravel"]}
    peso_total = sum(_PESOS_FAMILIA[f] for f in apuraveis)
    score = (100.0 * sum(_PESOS_FAMILIA[f] * d["valor"] for f, d in apuraveis.items()) / peso_total
             if peso_total else 0.0)
    score = round(score, 2)
    confianca = round(len(apuraveis) / len(FAMILIAS), 2)
    faixa = _faixa(score) if apuraveis else INDETERMINADO
    if faixa == "EXTREMO" and len(apuraveis) == 1:      # 25/12/2026: 434 dos 451 «EXTREMO» vinham de uma só família medida
        faixa = "ALTO"                                  # em sete; a faixa máxima exige concordância de ao menos duas

    drivers = []
    for f, d in apuraveis.items():
        if d["valor"] is not None and d["valor"] >= LIMIAR_DRIVER:
            top = max(d["flags"], key=lambda x: x["valor"])
            drivers.append({"familia": f, "flag": top["flag"], "valor": top["valor"],
                            "evidencia": top["evidencia"]})
    drivers.sort(key=lambda x: -x["valor"])

    return {
        "certame": certame,
        "score": score,
        "prioridade": round(score * math.log1p(ctx["valor_total"]), 2),
        "faixa": faixa,
        "motivo": motivo[0],
        "motivo_texto": motivo[1],
        "confianca": confianca,
        "valor_total": round(ctx["valor_total"], 2),
        "familias": familias,
        "drivers": drivers,
        "matriz_sv": matriz_sv(faixa, confianca, len(drivers)),
        "_nota": ("Índice contextual de PRIORIZAÇÃO interna (§3.2 BENCHMARKS-EXTERNOS): indício "
                  "≠ acusação; presume-se a legitimidade do certame. Família INDISPONÍVEL não "
                  "pontua nem zera — reduz a confiança. Pesos iniciais dos benchmarks; "
                  "calibração local pendente."),
    }


def garantir_tabela(conn: sqlite3.Connection) -> None:
    """Cria `certame_indice` (aditivo, idempotente — padrão editais/db.py)."""
    conn.execute(DDL_CERTAME_INDICE)
    colunas = {r[1] for r in conn.execute("PRAGMA table_info(certame_indice)")}
    for c in ("motivo", "motivo_texto"):
        if c not in colunas:
            conn.execute(f"ALTER TABLE certame_indice ADD COLUMN {c} TEXT")


# Espelho do schema REAL de `caso` no compliance.db (PRAGMA verificado em 2026-07-19);
# IF NOT EXISTS = aditivo: em produção a tabela já existe, em DB de teste é criada igual.
DDL_CASO = """CREATE TABLE IF NOT EXISTS caso (
  id TEXT PRIMARY KEY,
  alvo TEXT,
  tipo_achado TEXT,
  titulo TEXT,
  resumo TEXT,
  risco_achado REAL,
  risco_punicao REAL,
  economia_potencial REAL,
  status TEXT DEFAULT 'novo',
  evidencia_ids TEXT,
  criado_em TEXT,
  atualizado_em TEXT,
  nota TEXT
)"""

FAIXAS_CASO = ("ALTO", "EXTREMO")   # faixas que abrem caso de fiscalização (Task 4.5)


def gravar_caso_se_alto(resultado: dict, db_path=None) -> bool:
    """Abre um CASO de fiscalização quando o índice fecha em faixa ALTO/EXTREMO.

    Idempotente por (alvo, tipo_achado='direcionamento'): recomputar o índice nunca
    duplica o caso nem regride o `status` já em andamento (novo→apurando→...).
    `risco_punicao`/`economia_potencial` ficam NULL — não há fonte apurável aqui e
    INDISPONÍVEL ≠ 0. Devolve True só quando um caso NOVO foi gravado."""
    if resultado.get("faixa") not in FAIXAS_CASO:
        return False
    certame = resultado["certame"]
    conn = conectar(db_path)
    try:
        conn.execute(DDL_CASO)
        ja = conn.execute("SELECT 1 FROM caso WHERE alvo=? AND tipo_achado='direcionamento'",
                          (certame,)).fetchone()
        if ja:
            return False
        drivers = resultado.get("drivers") or []
        titulo = (f"Índice de Direcionamento {resultado['faixa']} "
                  f"({resultado['score']:.0f}/100) — certame {certame}")
        resumo = (f"Score {resultado['score']:.1f}/100 (confiança {resultado['confianca']:.2f}); "
                  f"{len(drivers)} driver(s): "
                  + ("; ".join(f"{d['familia']}/{d['flag']}" for d in drivers) or "nenhum")
                  + ". Indício de priorização interna — não é acusação.")
        conn.execute(
            "INSERT INTO caso (id, alvo, tipo_achado, titulo, resumo, risco_achado, "
            "risco_punicao, economia_potencial, status, evidencia_ids, criado_em, "
            "atualizado_em, nota) VALUES (?,?,?,?,?,?,NULL,NULL,'novo',?,"
            "datetime('now'),datetime('now'),?)",
            (f"direcionamento:{certame}", certame, "direcionamento", titulo, resumo,
             resultado["score"], json.dumps(drivers, ensure_ascii=False),
             resultado.get("_nota") or ""))
        conn.commit()
        return True
    finally:
        conn.close()


def calcular_e_persistir(certame: str, db_path=None, gravar_caso: bool = True) -> dict:
    """calcular() + UPSERT em certame_indice (gerado_em = agora); faixa ALTO/EXTREMO
    abre caso de fiscalização (idempotente — desligável com gravar_caso=False)."""
    r = calcular(certame, db_path)
    conn = conectar(db_path)
    try:
        garantir_tabela(conn)
        conn.execute(
            "INSERT OR REPLACE INTO certame_indice (certame, score, prioridade, faixa, confianca, "
            "familias_json, drivers_json, motivo, motivo_texto, gerado_em) VALUES (?,?,?,?,?,?,?,?,?,datetime('now'))",
            (r["certame"], r["score"], r["prioridade"], r["faixa"], r["confianca"],
             json.dumps(r["familias"], ensure_ascii=False),
             json.dumps(r["drivers"], ensure_ascii=False), r["motivo"], r["motivo_texto"]))
        conn.commit()
    finally:
        conn.close()
    if gravar_caso:
        gravar_caso_se_alto(r, db_path)
    return r


def _certames_com_contexto(db_path=None) -> list[str]:
    """Certames do Estado e da Prefeitura do Rio com algum sinal contextual coletado (edital, propostas ou vereditos),
    e os já indexados — o universo útil do índice; os 40k+ certames crus do PNCP seriam só transparencia."""
    from compliance_agent import esfera_orgao
    conn = conectar_ro(db_path)
    try:
        out: set[str] = set()
        for sql in ("SELECT DISTINCT numero_controle_pncp FROM edital_documento",
                    "SELECT DISTINCT certame FROM proposta_item",
                    "SELECT DISTINCT numero_controle_pncp FROM clausula_veredito "
                    "WHERE numero_controle_pncp IS NOT NULL",
                    "SELECT certame FROM certame_julgamento",   # julgamento novo dos autos entra mesmo sem edital
                    "SELECT certame FROM certame_indice"):
            out.update(r[0] for r in consultar(conn, sql) if r[0])
        return sorted(c for c in out if esfera_orgao.no_rj(esfera_orgao.cnpj_do_controle_pncp(c)))
    finally:
        conn.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Índice de Direcionamento de Certame (0-100)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--certame", help="numero de controle PNCP do certame")
    g.add_argument("--todos", action="store_true",
                   help="serial sobre certames com contexto coletado (edital/propostas/vereditos)")
    ap.add_argument("--sem-caso", action="store_true", help="não abre caso: pontuação alta é fila de leitura, não achado")
    ap.add_argument("--db", default=None, help="caminho alternativo do compliance.db")
    args = ap.parse_args(argv)
    alvos = [args.certame] if args.certame else _certames_com_contexto(args.db)
    faixas: Counter = Counter()
    for c in alvos:
        r = calcular_e_persistir(c, args.db, gravar_caso=not args.sem_caso)
        faixas[r["faixa"]] += 1
        if not args.todos:
            print(f"{c}  score={r['score']:.1f} ({r['faixa']})  confianca={r['confianca']} "
              f"prioridade={r['prioridade']:.1f}  drivers={len(r['drivers'])}")
    print(f"indice_certame: {len(alvos)} certames · " + " · ".join(f"{k} {v}" for k, v in faixas.most_common()))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
