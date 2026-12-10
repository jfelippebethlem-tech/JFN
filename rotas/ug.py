# -*- coding: utf-8 -*-
"""Ficha de UG (órgão) — `/api/ug/ficha?ug=` (10/12/2026, pedido do dono: «tudo clicável… no detalhe», «não é pra
perder informação nenhuma»). Qualquer «UG 133100» citado no painel abre esta ficha (ui/ligador.js).

O QUE MOSTRA, cada bloco com a fonte: o pagamento da UG por exercício (OB PAGA do SIAFE, régua `_ob_paga` —
nunca empenho, nunca o espelho TFE), a janela de datas que a base cobre, TODOS os credores pagos (ordenados pelo
valor) e as perícias de fornecedor da UG. Só leitura; cache de 30 min por UG.

Numeração: `ob_orcamentaria_siafe.ug_emitente` e `pericia_fornecedor.ug` usam o MESMO código (medido em 10/12/2026:
30.546 de 30.546 linhas da perícia casam uma UG do SIAFE)."""
from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from rotas.investigacao import _cache_calc, _ro

router = APIRouter()


def _ficha(ug: str) -> dict:
    from compliance_agent import ugs
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.reporting.intel_base import SQL_CREDOR_TERCEIRO_SIAFE as TERC

    nome = ugs.nome_canonico(ug, "") or None
    con = _ro(linhas=True)
    try:
        paga = _ob_paga(con)
        # TERCEIROS (credor CPF/CNPJ, valor > 0) = a mesma régua do catálogo de UGs e do /orgao; o que a UG pagou a
        # código interno (outra UG, conta do Tesouro…) vem À PARTE — nada some, e os dois números não se confundem.
        anos = [dict(r) for r in con.execute(
            f"SELECT exercicio, "
            f"SUM(CASE WHEN {TERC} AND valor>0 THEN 1 ELSE 0 END) n_ob, "
            f"ROUND(SUM(CASE WHEN {TERC} AND valor>0 THEN valor ELSE 0 END),2) total, "
            f"SUM(CASE WHEN {TERC} AND valor>0 THEN 0 ELSE 1 END) n_ob_outros, "
            f"ROUND(SUM(CASE WHEN {TERC} AND valor>0 THEN 0 ELSE valor END),2) total_outros "
            f"FROM ob_orcamentaria_siafe WHERE ug_emitente=? AND {paga} GROUP BY exercicio ORDER BY exercicio",
            (ug,))]
        jan = con.execute(
            f"SELECT MIN(data_emissao_iso), MAX(data_emissao_iso) FROM ob_orcamentaria_siafe "
            f"WHERE ug_emitente=? AND {paga}", (ug,)).fetchone()
        credores = [dict(r) for r in con.execute(
            f"SELECT credor, MAX(nome_credor) nome, ({TERC}) terceiro, COUNT(*) n_ob, ROUND(SUM(valor),2) total, "
            f"MIN(data_emissao_iso) primeira, MAX(data_emissao_iso) ultima FROM ob_orcamentaria_siafe "
            f"WHERE ug_emitente=? AND {paga} GROUP BY credor ORDER BY total DESC", (ug,))]
        pericias = [dict(r) for r in con.execute(
            "SELECT cnpj, favorecido, grau, score, total_pago, n_obs, n_confirmados, n_indicios, resumo, "
            "atualizado_em FROM pericia_fornecedor WHERE ug=? ORDER BY score DESC", (ug,))]
    finally:
        con.close()
    for c in credores:   # LGPD: credor pessoa física (CPF, 11 dígitos) sai mascarado — só os 6 do meio
        d = str(c["credor"] or "")
        if len(d) == 11 and d.isdigit():
            c["credor"] = f"***.{d[3:6]}.{d[6:9]}-**"
        elif len(d) == 14 and d.isdigit():
            c["credor"] = f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
        c["terceiro"] = bool(c["terceiro"])
    for p in pericias:
        d = str(p["cnpj"] or "")
        if len(d) == 14 and d.isdigit():
            p["cnpj"] = f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    graus: dict = {}
    for p in pericias:
        graus[p["grau"] or "⚪"] = graus.get(p["grau"] or "⚪", 0) + 1
    return {
        "ok": True, "ug": ug, "nome": nome,
        "pagamento": {"estado": "VERIFICADO" if anos else "INDISPONIVEL", "por_exercicio": anos,
                      "total": round(sum(a["total"] or 0 for a in anos), 2), "n_ob": sum(a["n_ob"] for a in anos),
                      "total_outros": round(sum(a["total_outros"] or 0 for a in anos), 2),
                      "n_ob_outros": sum(a["n_ob_outros"] for a in anos),
                      "regua": "total = pago a TERCEIROS (credor CPF/CNPJ, valor > 0), régua do catálogo de UGs; "
                               "total_outros = OB paga a código interno ou de valor ≤ 0",
                      "janela": [jan[0], jan[1]] if jan else [None, None],
                      "fonte": "SIAFE-Rio — OB paga (ob_orcamentaria_siafe, régua _ob_paga)"},
        "credores": credores,
        "pericias": {"n": len(pericias), "por_grau": graus, "itens": pericias,
                     "fonte": "pericia_fornecedor (perícia de fornecedor por UG)"},
        "ressalva": ("Pagamento = Ordem Bancária paga no SIAFE (empenho não entra). UG sem OB na base sai como "
                     "INDISPONÍVEL, não como zero. Perícia = indício interno, não acusação."),
    }


@router.get("/api/ug/ficha")
def api_ug_ficha(ug: str = ""):
    ug = re.sub(r"\D", "", ug or "")
    if len(ug) != 6:
        return JSONResponse({"ok": False, "erro": "informe o código da UG (6 dígitos)"}, status_code=400)
    try:
        return JSONResponse(_cache_calc(f"ugficha:{ug}", 1800, lambda: _ficha(ug)))
    except (sqlite3.Error, OSError) as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=500)
