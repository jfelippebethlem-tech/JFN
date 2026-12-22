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


def _pago(ugs_: list[str], ano: int, credor: str) -> dict:     # ano 0 = todos os exercícios da base
    from compliance_agent import ugs
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.reporting.intel_base import SQL_CREDOR_TERCEIRO_SIAFE as TERC
    con = _ro(linhas=True)
    try:
        paga, onde = _ob_paga(con), f"{TERC} AND valor > 0" + (" AND exercicio = ?" if ano else "")
        args: list = [ano] if ano else []
        if ugs_:
            onde += f" AND ug_emitente IN ({','.join('?' * len(ugs_))})"
            args += ugs_
        if credor:
            doc = re.sub(r"\D", "", credor)
            onde += " AND credor LIKE ?" if len(doc) >= 8 else " AND upper(nome_credor) LIKE upper(?)"
            args.append(f"{doc}%" if len(doc) >= 8 else f"%{credor}%")
        tot = con.execute(f"SELECT COUNT(*) n, ROUND(SUM(valor),2) t, MAX(data_emissao_iso) ate, COUNT(DISTINCT credor) c "
                          f"FROM ob_orcamentaria_siafe WHERE {paga} AND {onde}", args).fetchone()
        orgaos = [{"ug": r[0], "nome": ugs.nome_canonico(r[0], f"UG {r[0]}"), "n_ob": r[1], "total": r[2]} for r in con.execute(
            f"SELECT ug_emitente, COUNT(*), ROUND(SUM(valor),2) t FROM ob_orcamentaria_siafe WHERE {paga} AND {onde} "
            f"GROUP BY ug_emitente ORDER BY t DESC LIMIT 15", args)]
        credores = [{"credor": _mascarar_doc(r[0]), "nome": r[1], "n_ob": r[2], "total": r[3]} for r in con.execute(
            f"SELECT credor, MAX(nome_credor), COUNT(*), ROUND(SUM(valor),2) t FROM ob_orcamentaria_siafe WHERE {paga} AND {onde} "
            f"GROUP BY credor ORDER BY t DESC LIMIT 15", args)]
        por_ano = [] if ano else [{"ano": r[0], "total": r[1], "n_ob": r[2], "n_credores": r[3]} for r in con.execute(
            f"SELECT exercicio, ROUND(SUM(valor),2), COUNT(*), COUNT(DISTINCT credor) FROM ob_orcamentaria_siafe WHERE {paga} "
            f"AND {onde} GROUP BY exercicio ORDER BY exercicio", args)]
    finally:
        con.close()
    return {"ok": True, "estado": "VERIFICADO" if tot["n"] else "INDISPONIVEL", "ano": ano or "todos", "total": tot["t"], "n_ob": tot["n"],
            "n_credores": tot["c"], "ultima_ob": tot["ate"], "orgaos": orgaos, "credores": credores,
            **({"por_ano": por_ano, "nota": "ano ausente em por_ano = INDISPONÍVEL na base, não zero"} if not ano else {}),
            "fonte": "SIAFE-Rio — Ordem Bancária paga a terceiros (credor CPF/CNPJ, valor > 0); empenho não entra"}


@router.get("/api/pago")
def api_pago(orgao: str = "", credor: str = "", ano: str = ""):
    """Resposta rápida a «quanto o órgão X pagou» e «quanto a empresa Y recebeu», sem gerar relatório (22/12/2026: o
    Yoda pedia um PDF para responder uma pergunta de uma linha). `ano` vazio = exercício corrente; `ano=todos` = a base inteira, com o total de credores
    distintos e o quadro por ano (somar ano a ano repetia credor e o Yoda não fechava a conta)."""
    from datetime import date

    from compliance_agent import ugs
    if ano.strip().lower() not in ("", "todos") and not re.fullmatch(r"20\d\d", ano.strip()):
        return JSONResponse({"ok": False, "erro": "ano = AAAA ou «todos»"}, status_code=400)
    exercicio = 0 if ano.strip().lower() == "todos" else int(ano or date.today().year)
    credor = " ".join((credor or "").split())
    alvo = ugs.achar(orgao) if orgao.strip() else []
    if orgao.strip() and not alvo:
        return JSONResponse({"ok": False, "erro": f"não achei órgão com «{orgao}»; tente a sigla ou o código da UG"}, status_code=404)
    if not alvo and len(credor) < 3:
        return JSONResponse({"ok": False, "erro": "informe orgao= (nome, sigla ou UG) e/ou credor= (nome ou CNPJ)"}, status_code=400)
    try:
        return JSONResponse(_cache_calc(f"pago:{','.join(alvo)}:{exercicio}:{credor.lower()}", 1800, lambda: _pago(alvo, exercicio, credor)))
    except (sqlite3.Error, OSError) as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=500)


def _mascarar_doc(v):
    d = str(v or "")
    if len(d) == 11 and d.isdigit():
        return f"***.{d[3:6]}.{d[6:9]}-**"
    return v


@router.get("/api/ob/ficha")
def api_ob_ficha(numero: str = "", ug: str = ""):
    """Ficha de UMA Ordem Bancária: a(s) linha(s) INTEIRA(s) do SIAFE (a fonte do pagamento) e do espelho TFE (só
    confronto), com o veredito da régua `_ob_paga` para cada linha do SIAFE. CPF de pessoa física mascarado."""
    numero = (numero or "").strip().upper()
    ug = re.sub(r"\D", "", ug or "")
    if not re.fullmatch(r"\d{4}OB\d{3,6}", numero):
        return JSONResponse({"ok": False, "erro": "informe o número da OB (AAAAOBnnnnn)"}, status_code=400)
    from compliance_agent.cruzamentos_intel import _ob_paga
    con = _ro(linhas=True)
    try:
        filtro_ug = " AND ug_emitente=?" if ug else ""
        siafe = [dict(r) for r in con.execute(
            f"SELECT *, ({_ob_paga(con)}) AS _e_pagamento FROM ob_orcamentaria_siafe WHERE numero_ob=?{filtro_ug}",
            (numero, *([ug] if ug else [])))]
        tfe = [dict(r) for r in con.execute(
            f"SELECT * FROM ordens_bancarias WHERE numero_ob=?{' AND ug_codigo=?' if ug else ''}",
            (numero, *([ug] if ug else [])))]
    except (sqlite3.Error, OSError) as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=500)
    finally:
        con.close()
    for r in siafe:
        r["credor"] = _mascarar_doc(r.get("credor"))
        r["_e_pagamento"] = bool(r.get("_e_pagamento"))
    for r in tfe:
        r["favorecido_cpf"] = _mascarar_doc(r.get("favorecido_cpf"))
        r.pop("raw_json", None)   # cópia crua da fonte: pode trazer CPF sem máscara; as colunas já têm tudo
    return JSONResponse({
        "ok": True, "numero": numero, "ug": ug or None, "siafe": siafe, "tfe": tfe,
        "estado": "VERIFICADO" if siafe else "INDISPONIVEL",
        "ressalva": ("Pagamento = linha do SIAFE com _e_pagamento verdadeiro (régua _ob_paga: contabilizada, não "
                     "devolvida, não complementar, não reemitida). O espelho TFE é confronto, nunca pagamento. "
                     "Sem linha no SIAFE = INDISPONÍVEL na nossa coleta, não «não pago»."),
    })


@router.get("/api/empresa/raiz")
def api_empresa_raiz(raiz: str = ""):
    """Ficha pela RAIZ do CNPJ (8 dígitos) — para onde o painel só conhece a raiz (Comunidades, holding do Sócio
    oculto). Cadastro da Receita + cada CNPJ (matriz/filial) desta raiz pago no SIAFE (régua `_ob_paga`), que o
    painel liga ao dossiê. Raiz sem OB paga = INDISPONÍVEL no pagamento, não zero."""
    raiz = re.sub(r"\D", "", raiz or "")[:8]
    if len(raiz) != 8:
        return JSONResponse({"ok": False, "erro": "informe a raiz do CNPJ (8 dígitos)"}, status_code=400)
    from compliance_agent.cruzamentos_intel import _ob_paga
    con = _ro(linhas=True)
    try:
        cad = con.execute("SELECT razao_social, natureza_cod, capital_social, porte_txt, fonte_mes "
                          "FROM empresas_cadastro WHERE cnpj_basico=?", (raiz,)).fetchone()
        pagos = [dict(r) for r in con.execute(
            f"SELECT credor cnpj, MAX(nome_credor) nome, COUNT(*) n_ob, ROUND(SUM(valor),2) total, "
            f"MIN(data_emissao_iso) primeira, MAX(data_emissao_iso) ultima, COUNT(DISTINCT ug_emitente) n_ugs "
            f"FROM ob_orcamentaria_siafe WHERE credor GLOB ? AND length(credor)=14 AND {_ob_paga(con)} "
            f"GROUP BY credor ORDER BY total DESC", (raiz + "*",))]
    except (sqlite3.Error, OSError) as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=500)
    finally:
        con.close()
    for p in pagos:
        d = p["cnpj"]
        p["cnpj"] = f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return JSONResponse({
        "ok": True, "raiz": raiz, "cadastro": dict(cad) if cad else None,
        "pagamento": {"estado": "VERIFICADO" if pagos else "INDISPONIVEL", "cnpjs": pagos,
                      "total": round(sum(p["total"] or 0 for p in pagos), 2),
                      "fonte": "SIAFE-Rio — OB paga (régua _ob_paga), matriz e filiais pela raiz"},
        "ressalva": "Sem OB paga na base = INDISPONÍVEL, não R$ 0,00. Cadastro = Receita Federal (empresas_cadastro).",
    })
