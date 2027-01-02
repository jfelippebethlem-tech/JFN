# -*- coding: utf-8 -*-
"""Valor do contrato da Prefeitura: o que está ESCRITO no contrato assinado vence o que o órgão digitou no PNCP.

29/12/2026: quatro contratos estavam no PNCP com 100 vezes o valor do próprio texto (patrocínio de R$ 10.875.213,58 publicado como
R$ 1.087.521.358,00) e dois com 10 vezes. Somavam R$ 2,06 bilhões a mais nas telas e entravam nos detectores que leem `pcrj_contratos`.

Só corrige com prova: o valor do PNCP NÃO aparece no texto e a cláusula de valor («valor total», «valor global») traz exatamente a centésima
ou a décima parte dele. O valor publicado e o trecho ficam em `contrato_valor_lido`; a coleta seguinte regrava o do PNCP e `aplicar` o troca."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

DDL = """CREATE TABLE IF NOT EXISTS contrato_valor_lido (numero_controle_pncp TEXT PRIMARY KEY, valor_publicado REAL NOT NULL,
 valor_texto REAL NOT NULL, trecho TEXT NOT NULL, lido_em TEXT NOT NULL)"""
MINIMO = 1000.0            # R$ 0,01 é o «sem valor» do PNCP: qualquer divisão dele casaria por acaso
_CLAUSULA = re.compile(r"valor\s+(?:t\s?o\s?t\s?a\s?l|global)[^$]{0,120}?R\$\s*(\d{1,3}(?:\.\s?\d{3})*,\s?\d{2})", re.I)


def _br(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def no_texto(publicado: float | None, texto: str | None) -> tuple[float, str] | None:
    """(valor escrito no contrato, trecho) quando o publicado é 100 ou 10 vezes o da cláusula de valor; senão None."""
    t = re.sub(r"\s+", " ", texto or "")
    if not publicado or publicado < MINIMO or _br(publicado) in t.replace(" ", ""):
        return None
    for m in _CLAUSULA.finditer(t):
        escrito = float(m[1].replace(" ", "").replace(".", "").replace(",", "."))
        if escrito and any(abs(publicado - escrito * f) < 0.005 * f for f in (100, 10)):
            return escrito, t[max(0, m.start() - 80):m.end() + 90].strip()
    return None


def virgula_fora_do_lugar(linhas) -> list[dict]:
    """Certames em que o estimado é 10, 100 ou 1.000 vezes o homologado (ou o contrário), na casa do centavo: erro de digitação na fonte, não preço.
    `linhas` = (certame, estimado, homologado). Do maior valor ao menor."""
    out = []
    for certame, est, hom in linhas:
        maior, menor = max(est or 0, hom or 0), min(est or 0, hom or 0)
        vezes = next((k for k in (10, 100, 1000) if menor > 0 and abs(maior - k * menor) <= 0.01 * k + 1e-6), None)
        if vezes:
            out.append({"certame": certame, "estimado": est, "homologado": hom, "vezes": vezes})
    return sorted(out, key=lambda x: -max(x["estimado"], x["homologado"]))


def aplicar(con: sqlite3.Connection) -> int:
    """Troca o publicado pelo escrito onde a coleta o regravou. Barato: só as linhas de `contrato_valor_lido`."""
    con.execute(DDL)
    n = 0
    for numero, publicado, escrito in con.execute("SELECT numero_controle_pncp, valor_publicado, valor_texto FROM contrato_valor_lido").fetchall():
        for tabela, colunas in (("pcrj_contratos", ("valor_global", "valor_inicial")), ("contrato_integra", ("valor_global",))):
            for c in colunas:
                n += con.execute(f"UPDATE {tabela} SET {c}=? WHERE numero_controle_pncp=? AND {c}=?", (escrito, numero, publicado)).rowcount
    return n


def ler_e_aplicar(con: sqlite3.Connection) -> int:
    """Lê os contratos com texto, guarda a prova e aplica. Devolve quantos valores trocou."""
    con.execute(DDL)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for numero, publicado, texto in con.execute("SELECT numero_controle_pncp, valor_global, texto FROM contrato_integra "
                                                "WHERE texto IS NOT NULL AND valor_global IS NOT NULL").fetchall():
        if isinstance(publicado, (int, float)) and (r := no_texto(publicado, texto)):
            con.execute("INSERT OR REPLACE INTO contrato_valor_lido VALUES (?,?,?,?,?)", (numero, publicado, r[0], r[1], agora))
    n = aplicar(con)
    con.commit()
    return n
