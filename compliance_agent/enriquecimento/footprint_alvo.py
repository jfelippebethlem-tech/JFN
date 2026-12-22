# -*- coding: utf-8 -*-
"""Rastro digital do fornecedor — de QUEM é o domínio do e-mail que a empresa declarou à Receita, e desde quando.

O Registro.br publica (RDAP, grátis, sem chave) o titular de todo domínio .br, com CNPJ, e a data do registro. Isso
responde o que interessa à fiscalização: o domínio é da própria empresa, de OUTRA empresa (contador, grupo econômico —
pista de vínculo a conferir) ou de pessoa física (CPF já vem mascarado da fonte).

22/12/2026: antes o módulo chamava o SpiderFoot. Medido em 4 empresas reais: 130 s cada, nenhuma resposta, e processos
órfãos consumindo a VM. O Registro.br respondeu em ~0,1 s.

DUAS RECUSAS que vêm da medição sobre os 4.258.994 e-mails do dump:
  · E-mail de provedor livre (87,3% do país) não é domínio da empresa: consultar `gmail.com` diria o dono do Gmail.
  · Não ter domínio próprio NÃO é sinal de fachada — é a norma da micro e pequena empresa. Sai INDISPONIVEL, nunca alerta.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import requests

from compliance_agent.adaptadores import rede_segura

__all__ = ["PROVEDORES_LIVRES", "dominio_proprio_do_cnpj", "titular_do_dominio", "avaliar_footprint"]

_ESTAB = Path(__file__).resolve().parent.parent.parent / "data" / "receita_estab.db"
_RE_DIG = re.compile(r"\D")
_RE_DOMINIO = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
_RDAP = "https://rdap.registro.br/domain/"

PROVEDORES_LIVRES = frozenset({
    "gmail.com", "hotmail.com", "hotmail.com.br", "yahoo.com", "yahoo.com.br", "outlook.com",
    "outlook.com.br", "bol.com.br", "uol.com.br", "terra.com.br", "ig.com.br", "live.com",
    "icloud.com", "msn.com", "globo.com", "r7.com", "oi.com.br", "globomail.com", "zipmail.com.br",
    "aol.com", "protonmail.com", "me.com", "gmail.com.br",
})


def dominio_proprio_do_cnpj(cnpj: str, *, db_estab: str = "") -> dict[str, Any]:
    """{dominio, email, motivo}. `dominio` vazio nunca significa «empresa sem presença»: o motivo diz qual é a lacuna."""
    caminho = db_estab or str(_ESTAB)
    d = _RE_DIG.sub("", str(cnpj or ""))
    vazio = {"dominio": "", "email": ""}
    if len(d) != 14:
        return {**vazio, "motivo": "CNPJ inválido"}
    if not Path(caminho).exists():
        return {**vazio, "motivo": "base de estabelecimentos ausente nesta máquina"}
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        r = con.execute("SELECT correio_eletronico FROM estabelecimentos WHERE cnpj=?", (d,)).fetchone()
    finally:
        con.close()
    if not r:
        return {**vazio, "motivo": "CNPJ sem registro no dump de estabelecimentos — lacuna de captura"}
    email = (r[0] or "").strip().lower()
    dom = email.rsplit("@", 1)[-1] if "@" in email else ""
    if not _RE_DOMINIO.fullmatch(dom):
        return {**vazio, "motivo": "a Receita não publicou e-mail para este CNPJ — INDISPONÍVEL, não ausência de presença digital"}
    if dom in PROVEDORES_LIVRES:
        return {"dominio": "", "email": email,
                "motivo": f"e-mail de provedor livre ({dom}): 87,3% do país usa, é a NORMA da micro e pequena empresa, não indício"}
    return {"dominio": dom, "email": email, "motivo": ""}


def titular_do_dominio(dominio: str) -> dict[str, Any]:
    """Titular e data de registro pelo RDAP do Registro.br. Falha de rede ou domínio fora do .br = INDISPONIVEL."""
    base: dict[str, Any] = {"estado": "INDISPONIVEL", "dominio": dominio}
    if not dominio.endswith(".br"):
        return {**base, "motivo": "domínio fora do .br: o registro internacional não publica o titular"}
    try:
        r = rede_segura.obter(_RDAP + dominio, "registro_br", timeout=20, max_bytes=2 * 1024 ** 2)
        if r.status_code == 404:
            return {**base, "estado": "NAO_REGISTRADO", "motivo": "o domínio do e-mail declarado não está registrado no Registro.br"}
        r.raise_for_status()
        j = r.json()
    except (requests.RequestException, rede_segura.RedeBloqueada, ValueError) as e:
        return {**base, "motivo": f"Registro.br não respondeu ({type(e).__name__})"}
    for ent in j.get("entities") or []:
        if "registrant" not in (ent.get("roles") or []):
            continue
        ids = {i.get("type"): i.get("identifier") for i in ent.get("publicIds") or []}
        nome = next((v[3] for v in (ent.get("vcardArray") or [0, []])[1] if v[0] == "fn"), "")
        eventos = {e.get("eventAction"): str(e.get("eventDate") or "")[:10] for e in j.get("events") or []}
        return {"estado": "MEDIDO", "dominio": dominio, "titular": nome, "titular_cnpj": _RE_DIG.sub("", ids.get("cnpj") or ""),
                "registrado_em": eventos.get("registration", ""), "expira_em": eventos.get("expiration", "")}
    return {**base, "motivo": "o Registro.br não informou o titular"}


def avaliar_footprint(cnpj: str, *, db_estab: str = "") -> dict[str, Any]:
    """{estado, vinculo, leitura, …}. `vinculo`: proprio | outra_empresa | pessoa_fisica | None (não medido)."""
    res = dominio_proprio_do_cnpj(cnpj, db_estab=db_estab)
    if not res["dominio"]:
        return {"cnpj": cnpj, "estado": "INDISPONIVEL", "vinculo": None, "motivo": res["motivo"]}
    t = titular_do_dominio(res["dominio"])
    if t["estado"] != "MEDIDO":
        return {"cnpj": cnpj, "vinculo": None, **t}
    raiz = _RE_DIG.sub("", str(cnpj))[:8]
    if not t["titular_cnpj"]:
        vinculo, leitura = "pessoa_fisica", ("O domínio está em nome de pessoa física. É comum em empresa pequena ou quando o "
                                             "e-mail é do contador; conferir se o titular é sócio.")
    elif t["titular_cnpj"][:8] == raiz:
        vinculo, leitura = "proprio", "O domínio pertence à própria empresa."
    else:
        vinculo, leitura = "outra_empresa", ("O domínio pertence a OUTRA empresa. Pode ser o escritório de contabilidade ou o "
                                             "mesmo grupo econômico: conferir o quadro societário dos dois CNPJs.")
    return {"cnpj": cnpj, "vinculo": vinculo, "leitura": leitura, **t}
