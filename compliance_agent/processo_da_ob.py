# -*- coding: utf-8 -*-
"""A que processo a Ordem Bancária pertence: o ponto único de onde as regras e os sinais leem isso.

ORIGEM (02/01/2027): a 2026OB14839 está na base com o processo 080002/030476/2026, e a sua nota de liquidação (2026NL06390) e o seu empenho
(2026NE04338) dizem 080002/030476/2025. Os sinais `atesto_depois_da_ob` e `pago_por_tac` acusavam o processo errado.

REGRA: vale o processo da NL quando a NE concorda com ela E o valor da OB cabe num termo de ajuste (TAC) da mesma empresa publicado para esse processo, e em
nenhum do processo gravado na OB. Nos demais vale o gravado na OB, e a divergência vai marcada. A base não é regravada. OB sem NL colhida não tem
como ser conferida: fica como está.

POR QUE A NE NÃO BASTA (02/01/2027, todas as OBs pagas; 153.554 com NL colhida e processo nas duas): a NL e a NE concordam entre si contra a OB em 45.446. A NL
herda o número da NE, então não são duas provas; e quase sempre a NE traz o processo do contrato e a OB o do pagamento (2024OB09316). Onde o número
parece erro de digitação, o erro está tanto de um lado como do outro: na 2026OB27552 a OB está certa (080002/014058/2026, termo de R$ 632.304,11) e a NL e a
NE trazem o 014018. Só o valor do termo de ajuste, que vem do Diário Oficial, decide.
"""
from __future__ import annotations

import sqlite3
from functools import lru_cache
from typing import NamedTuple

from compliance_agent.dominio import processo_id as PID
from compliance_agent.nome_empresa import nome_empresa
from compliance_agent.tac_pago import MAXIMO, MINIMO


class Divergencia(NamedTuple):
    na_ob: str
    na_nl: str
    vale: str

    @property
    def texto(self) -> str:
        return (f"a OB traz o processo {self.na_ob}; a NL, a NE e o valor do termo de ajuste dizem {self.vale}" if self.vale != self.na_ob
                else f"a NL da OB diz outro processo, {self.na_nl}, que pode ser o do contrato")


_memo: dict[tuple, dict[int, Divergencia]] = {}                # (arquivo, últimas linhas) → {rowid da OB: divergência}


def _termos(con: sqlite3.Connection) -> dict[str, list[tuple[float, str]]]:
    """{processo: [(valor, empresa)]} dos termos de ajuste publicados."""
    out: dict[str, list[tuple[float, str]]] = {}
    for p, v, nome in con.execute("SELECT processo, valor, fornecedor FROM doerj_tac WHERE valor > 0 AND processo <> ''"):
        if k := PID.chave_processo(p):
            out.setdefault(k, []).append((float(v), nome_empresa(nome or "")))
    return out


def _cabe(termos: list[tuple[float, str]], valor: float, empresa: str) -> bool:
    return any(nome == empresa and MINIMO <= valor / v <= MAXIMO for v, nome in termos)


def divergencias(con: sqlite3.Connection) -> dict[int, Divergencia]:
    """{rowid da OB: divergência} das OBs cuja NL diz outro processo."""
    try:
        # ob-qualquer-status: só se confere o número do processo; quem consulta aplica o filtro de OB paga
        memo = (next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), ""),
                *(con.execute(f"SELECT max(rowid) FROM {t}").fetchone()[0] for t in ("ob_orcamentaria_siafe", "nl_siafe", "ne_siafe")))
        if memo[0] and memo in _memo:
            return _memo[memo]
        linhas = con.execute(
            "SELECT o.rowid, o.processo, n.processo, e.processo, o.valor, o.nome_credor FROM nl_siafe n JOIN ob_orcamentaria_siafe o ON o.nl = n.numero AND o.exercicio = n.exercicio "
            "AND coalesce(nullif(o.ug_liquidante, ''), o.ug_emitente) = n.ug_emitente LEFT JOIN ne_siafe e ON e.numero = n.ne AND e.ug_emitente = n.ug_emitente "
            "AND e.exercicio = n.exercicio WHERE o.processo <> '' AND n.processo <> '' AND o.processo <> n.processo").fetchall()
        termos = _termos(con)
    except sqlite3.OperationalError:                           # base sem as tabelas de liquidação de empenho ou de termos de ajuste: nada a conferir
        return {}
    chave = lru_cache(None)(PID.chave_processo)
    out = {}
    for rowid, ob, nl, ne, valor, nome in linhas:
        k, q = chave(ob), chave(nl)
        if k and q and k != q:
            pelo_termo = (q in termos and chave(ne or "") == q and _cabe(termos[q], valor or 0, emp := nome_empresa(nome or ""))
                          and not _cabe(termos.get(k, []), valor or 0, emp))
            out[rowid] = Divergencia(k, q, q if pelo_termo else k)
    if memo[0]:
        _memo.clear()
        _memo[memo] = out
    return out


_memo_trocas: tuple[dict, dict] = ({}, {})


def _trocas(con: sqlite3.Connection) -> dict[int, Divergencia]:
    """As poucas que mudam de processo. Guardadas à parte: `onde` é chamada processo a processo, e as divergências são dezenas de milhares."""
    global _memo_trocas
    div = divergencias(con)
    if div is not _memo_trocas[0]:
        _memo_trocas = (div, {i: d for i, d in div.items() if d.vale != d.na_ob})
    return _memo_trocas[1]


def coluna(con: sqlite3.Connection) -> str:
    """Expressão SQL do processo da OB, no lugar da coluna `processo`, para quem varre `ob_orcamentaria_siafe`."""
    trocas = {i: PID.legivel(d.vale) for i, d in _trocas(con).items()}
    if not trocas:
        return "processo"
    con.create_function("processo_da_ob", 2, lambda i, p: trocas.get(i, p), deterministic=True)
    return "processo_da_ob(rowid, processo)"


def onde(con: sqlite3.Connection, condicao: str, processos) -> str:
    """A `condicao` SQL sobre a coluna `processo` (que usa o índice), sem as OBs que são de outro processo e com as que são destes."""
    ks = {k for p in processos if (k := PID.chave_processo(p))}
    trocas = _trocas(con)
    saem = ",".join(str(i) for i, d in trocas.items() if d.na_ob in ks)
    entram = ",".join(str(i) for i, d in trocas.items() if d.vale in ks)
    return f"((({condicao}) AND rowid NOT IN ({saem})) OR rowid IN ({entram}))"
