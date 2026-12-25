# -*- coding: utf-8 -*-
"""Contexto de um certame, montado a partir do que a base realmente tem.

Separado de `varredura_certames` porque é aqui que mora a decisão delicada: **o que se
preenche e o que se deixa vazio**. Cada campo entregue a um detector é uma afirmação sobre o
mundo; preencher um campo com aproximação faz o detector produzir achado com aparência de
medido. Vazio faz ele responder `nao_avaliavel`, que é a resposta honesta.

REGRA DESTE MÓDULO: nenhum campo é inferido. Ou o dado está na base, ou a chave não existe.

Fontes e o que cada uma entrega:
  `pncp_resultado`   — um registro por ITEM por fornecedor, com valor homologado e classificação.
                       É daqui que sai a lista de propostas e a contagem de licitantes.
  `edital_documento` — objeto, valor estimado e o TEXTO do edital/TR.
  `edital_clausula`  — cláusula já classificada por eixo/subtipo, com o trecho-fonte.

Sobre `valor_estimado`: vem do edital, não do resultado. Somar homologados e chamar de
estimativa inverteria a comparação que J3 faz — o desconto ficaria sempre zero.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

logger = logging.getLogger(__name__)


def _linhas(con: sqlite3.Connection, sql: str, par: tuple) -> list[sqlite3.Row]:
    """Consulta tolerante a tabela ausente — base incompleta não derruba a varredura."""
    try:
        return list(con.execute(sql, par))
    except sqlite3.OperationalError as e:
        logger.debug("consulta indisponível (%s)", str(e)[:80])
        return []


def _propostas(con: sqlite3.Connection, certame: str) -> list[dict]:
    """Uma proposta por fornecedor, com o valor do certame e a melhor classificação dele.

    `pncp_resultado` tem uma linha por ITEM. Agrupar por fornecedor evita contar o mesmo
    licitante N vezes num certame de N itens — que faria J4 achar concorrência onde há um só.
    """
    rows = _linhas(con, """
        SELECT fornecedor_cnpj cnpj, MIN(fornecedor_nome) nome,
               SUM(COALESCE(valor_homologado,0)) valor,
               MIN(COALESCE(ordem_classificacao, 9999)) classificacao,
               MIN(COALESCE(porte_fornecedor,'')) porte,
               COUNT(*) n_itens
        FROM pncp_resultado
        WHERE certame = ? AND COALESCE(fornecedor_cnpj,'') <> ''
        GROUP BY fornecedor_cnpj
        ORDER BY classificacao
    """, (certame,))
    out = []
    for r in rows:
        d = dict(r)
        d["classificacao"] = None if d["classificacao"] == 9999 else int(d["classificacao"])
        out.append(d)
    return out


def _edital(con: sqlite3.Connection, certame: str) -> dict:
    rows = _linhas(con, """
        SELECT objeto, valor_estimado, texto, itens_json, material_servico, ano, orgao_cnpj
        FROM edital_documento WHERE numero_controle_pncp = ? LIMIT 1
    """, (certame,))
    return dict(rows[0]) if rows else {}


def _clausulas(con: sqlite3.Connection, certame: str) -> list[dict]:
    return [dict(r) for r in _linhas(con, """
        SELECT eixo, subtipo, texto, parametro_num, trecho_fonte
        FROM edital_clausula WHERE numero_controle_pncp = ?
    """, (certame,))]


def _cabecalho(con: sqlite3.Connection, certame: str) -> dict:
    rows = _linhas(con, """
        SELECT MIN(orgao_cnpj) orgao_cnpj, MIN(orgao_nome) orgao_nome,
               MIN(modalidade) modalidade, MIN(objeto) objeto, MIN(data_pub) data_pub,
               MIN(uf) uf, MIN(municipio) municipio
        FROM pncp_resultado WHERE certame = ?
    """, (certame,))
    return dict(rows[0]) if rows else {}


def _itens(edital: dict) -> list[dict]:
    try:
        dados = json.loads(edital.get("itens_json") or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    return dados if isinstance(dados, list) else []


def _serie_do_item(con: sqlite3.Connection, certame: str) -> tuple[list[dict], list[dict]] | None:
    """(registros, achados) do P3 para TODOS os itens do certame, pela régua única do comparador de preços: grupo homogêneo
    (CATMAT ou descrição com especificação, preço na mesma unidade, sem salto de 4×) e item DESTE certame a 2× a mediana ou mais.
    None = nenhum item do certame tem grupo comparável (segue `nao_avaliavel`).

    Até 25/12/2026 a consulta procurava a descrição do 1º item na coluna `item`, que é o NÚMERO: nunca casava, e o P3 não media
    certame nenhum. Comparar por descrição solta não serve (12/11/2026: marcaria 70% dos itens). Pela régua do comparador, dos
    17.129 certames do Estado e da Prefeitura, 791 têm item comparável e 17 pontuam. Remédio sem a concentração e órgão público como fornecedor ficam de fora.
    """
    from compliance_agent import comparador_precos as CP
    from compliance_agent.entidades_gov import eh_nao_fornecedor
    from compliance_agent.equivalencia_item import equivalente, na_menor_unidade
    if not _linhas(con, "SELECT 1 FROM pncp_resultado WHERE certame = ? AND ordem_classificacao = 1 AND valor_unitario > 0 "
                        "AND quantidade >= 2 LIMIT 1", (certame,)):
        return None
    base = CP.comparacao_homogenea(con)
    if "por_certame" not in base:               # índice guardado junto do memo do comparador (10 min)
        base["por_certame"] = idx = {}
        for grp in base["grupos"]:
            for c in {r["certame"] for r in grp["itens"]}:
                idx.setdefault(c, []).append(grp)
    registros, achados = [], []
    for grp in base["por_certame"].get(certame) or []:
        registros += [{"descricao": grp["desc"], "preco_unitario": r["pn"], "ref": r["certame"], "orgao": r.get("orgao_nome")}
                      for r in grp["itens"]]
        barato = min(grp["itens"], key=lambda r: r["pn"])
        for r, _z in CP.achados_do_grupo(grp):
            m = na_menor_unidade(r["d"], r["un"])
            if (r["certame"] != certame or not m["ok"] or not equivalente(r, CP._norm_item, m)[0]
                    or eh_nao_fornecedor(r.get("fornecedor_nome") or "")):      # PRODERJ e afins cobram tabela própria
                continue
            achados.append({"item": f"{r['d']} ({grp['rotulo']})", "n": grp["n"], "min": grp["min"], "max": r["pn"],
                            "mediana": grp["mediana"], "razao_max_min": round(r["pn"] / grp["min"], 1),
                            "mais_caro": {"preco": r["pn"], "ref": certame, "orgao": r.get("orgao_nome")},
                            "mais_barato": {"preco": barato["pn"], "ref": barato["certame"], "orgao": barato.get("orgao_nome")},
                            "sobrepreco_pct_vs_mediana": round(100 * (r["pn"] / grp["mediana"] - 1), 1)})
    return (registros, achados) if registros else None


def _homologado_pareado(con: sqlite3.Connection, certame: str, itens: list[dict],
                        valor_estimado: float) -> float | None:
    """Valor homologado do certame quando o PNCP não traz `ordem_classificacao`.

    Medido em 11/11/2026: 20.433 das 82.987 linhas de `pncp_resultado` vêm sem classificação, e
    50 certames ficavam `nao_avaliavel` no J3 tendo valor estimado no edital e o vencedor do item
    na base. Cada linha de `pncp_resultado` é o RESULTADO homologado do item (o PNCP só expõe o
    vencedor), então a soma por item é o homologado — DESDE QUE cubra exatamente os mesmos itens
    do estimado. Só preenche quando TODOS os itens do edital estão 'Homologado', têm valor
    estimado e exatamente UM resultado; qualquer furo devolve None. Homologado parcial contra
    estimado total fabricaria desconto.
    """
    if not itens:
        return None
    por_item: dict[int, list[float]] = {}
    for r in _linhas(con, "SELECT item, valor_homologado FROM pncp_resultado WHERE certame = ?",
                     (certame,)):
        por_item.setdefault(int(r[0]), []).append(r[1])
    soma_est = soma_hom = 0.0
    for it in itens:
        if not isinstance(it, dict):
            return None
        try:
            n = int(it.get("numeroItem"))
            est = float(it.get("valorTotal") or 0)
        except (TypeError, ValueError):
            return None
        if str(it.get("situacaoCompraItemNome") or "").lower() != "homologado" or est <= 0:
            return None
        res = por_item.get(n) or []
        if len(res) != 1 or not res[0] or res[0] <= 0:
            return None
        soma_est += est
        soma_hom += float(res[0])
    if len(por_item) != len(itens):          # resultado de item que o edital não lista
        return None
    # a soma dos itens tem de ser o próprio estimado do edital (lista de itens completa)
    if abs(soma_est - float(valor_estimado)) > 0.01 * float(valor_estimado):
        return None
    return round(soma_hom, 2)


def montar_contexto(con: sqlite3.Connection, certame: str) -> dict[str, Any]:
    """Contexto do certame. Chave ausente = dado ausente — nunca preenchida por estimativa."""
    cab = _cabecalho(con, certame)
    edital = _edital(con, certame)
    propostas = _propostas(con, certame)
    clausulas = _clausulas(con, certame)
    itens = _itens(edital)

    ctx: dict[str, Any] = {
        "processo": certame,
        "id": certame,
        "orgao_cnpj": cab.get("orgao_cnpj") or edital.get("orgao_cnpj") or "",
        "orgao_contratante": cab.get("orgao_nome") or "",
        "modalidade": cab.get("modalidade") or "",
        "objeto": edital.get("objeto") or cab.get("objeto") or "",
        "data_publicacao": cab.get("data_pub") or "",
        # Desligados de propósito: caros e não pertinentes ao eixo certame.
        "usar_rede": False, "geocode": False, "usar_beneficios": False,
    }

    if propostas:
        ctx["propostas"] = propostas
        ctx["licitantes"] = [p["cnpj"] for p in propostas]
        ctx["licitantes_inscritos"] = [p["cnpj"] for p in propostas]
        ctx["licitantes_classificados"] = [p["cnpj"] for p in propostas
                                           if p.get("classificacao") is not None]
        vencedor = next((p for p in propostas if p.get("classificacao") == 1), None)
        if vencedor:
            ctx["vencedor_cnpj"] = vencedor["cnpj"]
            ctx["valor_homologado"] = vencedor["valor"]
        ctx["resultado"] = {"propostas": propostas,
                            "n_licitantes": len(propostas),
                            "vencedor": (vencedor or {}).get("cnpj")}

    if edital.get("valor_estimado") is not None:
        ctx["valor_estimado"] = edital["valor_estimado"]
    if "valor_homologado" not in ctx and ctx.get("valor_estimado"):
        homologado = _homologado_pareado(con, certame, _itens(edital), ctx["valor_estimado"])
        if homologado is not None:
            ctx["valor_homologado"] = homologado
    if edital.get("texto"):
        ctx["tr_texto"] = edital["texto"]
        ctx["texto_habilitacao"] = edital["texto"]
    if clausulas:
        ctx["clausulas_edital"] = clausulas
        # E1 lê exigências de habilitação; o eixo já vem classificado pelo extrator de cláusulas.
        hab = [c for c in clausulas if (c.get("eixo") or "").lower().startswith("habilit")]
        if hab:
            ctx["exigencias_habilitacao"] = hab
    if itens:
        ctx["itens"] = itens
        ctx["lotes"] = [{"id": str(i.get("numero") or n),
                         "itens": [i]} for n, i in enumerate(itens, 1)]
        cat = {str(i.get("numero") or n): i.get("catmat")
               for n, i in enumerate(itens, 1) if i.get("catmat")}
        if cat:
            ctx["catmat_por_item"] = cat
    if serie := _serie_do_item(con, certame):
        ctx["registros"], ctx["achados"] = serie
    return ctx
