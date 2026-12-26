# -*- coding: utf-8 -*-
"""Prazo do edital abaixo do mínimo legal, em lote, pelas datas do PNCP (26/12/2026). Sem IA, só leitura.

Sinal da Open Contracting Partnership (Red Flags 2024, R003 «submission period too short»). O detector E2 mede o mesmo por
processo, mas nunca rodou em lote; aqui a base é `pncp_certame_datas`. Dias ÚTEIS, sem o dia da divulgação e com o do encerramento:

  Lei 14.133/2021, art. 55: bens 8 · serviços e obras comuns 10 (menor preço ou maior desconto), da divulgação do edital, que é a
  do PNCP (art. 54). Lei 13.303/2016, art. 39 (estatais): bens 5 · obras e serviços 15.

  forte       curto pelo PNCP e também pelo aviso no Diário Oficial (ou o Diário não foi achado: `diario` diz)
  a_conferir  curto só pelo PNCP: contado do aviso no Diário, o prazo fecha
  tardia      o PNCP só recebeu o edital no dia da abertura ou depois: defeito de publicidade, não de prazo

Hipótese inocente que a base não exclui: republicação do mesmo edital sem mudar a proposta (art. 55, §1º), que dispensa novo
prazo. `outro_aviso` avisa quando o Diário traz aviso anterior. Objeto que não diz se é bem ou serviço usa o prazo MENOR.

    python -m compliance_agent.prazo_edital_pncp
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from compliance_agent.detectores.e2_prazos import dias_uteis

DB = Path(os.environ.get("JFN_DB") or Path(__file__).resolve().parents[1] / "data" / "compliance.db")
MINIMO = {("14.133", "bem"): 8, ("14.133", "servico"): 10, ("13.303", "bem"): 5, ("13.303", "servico"): 15}
_RX_BEM = re.compile(r"\b(?:AQUISI[ÇC][ÃA]O|COMPRA|FORNECIMENTO)\b", re.I)
_RX_SERVICO = re.compile(r"\b(?:SERVI[ÇC]OS?|OBRAS?|MANUTEN[ÇC][ÃA]O|LOCA[ÇC][ÃA]O|REFORMA)\b", re.I)
_RX_PROC = re.compile(r"(\d{6})/(\d{6})[-A-Z]*/+(\d{4})")


def feriados(ano: int) -> set[date]:
    """Nacionais, estaduais do RJ (23/04 e 20/11) e os móveis (carnaval, Sexta-feira Santa, Corpus Christi)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    pascoa = date(ano, f // 31, f % 31 + 1)
    fixos = ((1, 1), (4, 21), (4, 23), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))
    return {date(ano, m, x) for m, x in fixos} | {pascoa + timedelta(k) for k in (-48, -47, -2, 60)}


def natureza(objeto: str | None) -> str:
    """'servico' só quando o objeto fala de serviço ou obra e não de compra; na dúvida, 'bem' (prazo menor)."""
    o = objeto or ""
    return "servico" if _RX_SERVICO.search(o) and not _RX_BEM.search(o) else "bem"


def _avisos(con: sqlite3.Connection, processo: str | None) -> list[date]:
    m = _RX_PROC.search(str(processo or ""))
    if not m or not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'fts_doerj'").fetchone():
        return []
    return sorted({date.fromisoformat(d[:10]) for (d,) in con.execute(
        "SELECT p.data_publicacao FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid WHERE fts_doerj MATCH ?",
        (f'"{m[1]} {m[2]} {m[3]}"',)) if d})


def apurar(con: sqlite3.Connection) -> dict:
    out, vistos = [], 0
    for cert, proc, uni, obj, pub, ab, enc, valor, amparo in con.execute(
            "SELECT certame, processo, unidade, objeto, data_publicacao, data_abertura, data_encerramento, valor_estimado, amparo_legal "
            "FROM pncp_certame_datas WHERE estado = 'ok' AND modalidade_id IN (4, 5, 6, 7) AND data_publicacao IS NOT NULL "
            "AND data_encerramento IS NOT NULL AND coalesce(situacao, '') NOT LIKE '%nulad%' AND coalesce(situacao, '') NOT LIKE '%evogad%'"):
        lei = next((x for x in ("14.133", "13.303") if x in (amparo or "")), None)
        if not lei:
            continue
        vistos += 1
        p, e = date.fromisoformat(pub[:10]), date.fromisoformat(enc[:10])
        a = date.fromisoformat(ab[:10]) if ab else e
        if p == e == a:
            continue                                  # data provisória: abertura, encerramento e publicação no mesmo dia
        fer = feriados(p.year) | feriados(e.year)
        nat = natureza(obj)
        minimo, n = MINIMO[lei, nat], dias_uteis(p, e, fer)
        if n >= minimo:
            continue
        avisos = [d for d in _avisos(con, proc) if d <= e]
        perto = [d for d in avisos if p - timedelta(12) <= d <= p + timedelta(3)]
        n_do = dias_uteis(min(perto), e, fer) if perto else None
        nivel = "tardia" if p >= e else "a_conferir" if n_do is not None and n_do >= minimo else "forte"
        out.append({"certame": cert, "processo": proc, "unidade": uni, "objeto": (obj or "")[:200], "valor_estimado": valor, "lei": lei,
                    "natureza": nat, "publicacao": pub[:10], "encerramento": enc[:10], "dias_uteis": n, "minimo": minimo,
                    "diario": str(min(perto)) if perto else None, "dias_uteis_diario": n_do, "nivel": nivel,
                    "outro_aviso": any(d < p - timedelta(12) for d in avisos)})
    out.sort(key=lambda x: (x["nivel"] != "forte", x["nivel"], -(x["valor_estimado"] or 0)))
    return {"certames_medidos": vistos, "achados": out}


if __name__ == "__main__":
    print(json.dumps(apurar(sqlite3.connect(f"file:{DB}?mode=ro", uri=True)), ensure_ascii=False, indent=1))
