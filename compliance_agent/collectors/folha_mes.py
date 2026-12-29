# -*- coding: utf-8 -*-
"""O que os coletores de folha por mês têm em comum: quais meses faltam, gravar um mês inteiro e dizer até onde a FONTE publicou.

29/12/2026, dono: «todos os dados das fontes precisam ser verificados pra nao ficarem vencidos ou ultrapassados». Naquele dia a
Defensoria estava 14 meses atrás, o Ministério Público constava como fora do ar (era o nosso endereço errado) e a consulta antiga
do TCE parava em 12/2023 sem avisar. `conferencia` separa «a fonte não publicou» de «nós atrasamos»."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime

from compliance_agent.acima_do_teto import teto_da_competencia
from compliance_agent.collectors.arquivos import abrir_banco, dir_dados, gravar_atomico

_DDL = """CREATE TABLE IF NOT EXISTS folha_verbas (fonte TEXT, competencia TEXT, matricula TEXT, nome TEXT, tipo TEXT,
    verbas TEXT, descontos TEXT)"""
SUBTETO = 0.9025          # verbas só de quem passa disto do teto: é o que a conferência do teto precisa ler


def meses(desde: str, ate: date | None = None) -> list[str]:
    ate = ate or date.today()
    a, m = int(desde[:4]), int(desde[5:7])
    return [f"{k // 12}-{k % 12 + 1:02d}" for k in range(a * 12 + m - 1, ate.year * 12 + ate.month)]


def guardados(fonte: str, db=None, com_verbas: bool = False) -> set[str]:
    """Meses que já temos; `com_verbas`: só os que têm a composição do contracheque."""
    con = abrir_banco(db)
    try:
        con.execute(_DDL)
        if com_verbas:
            return {c for (c,) in con.execute("SELECT DISTINCT competencia FROM folha_verbas WHERE fonte=?", (fonte,))}
        return {c for (c,) in con.execute("SELECT DISTINCT competencia FROM registros_folha WHERE fonte=?", (fonte,))}
    finally:
        con.close()


def a_coletar(publicados: list[str], tem: set[str], reler: int = 2) -> list[str]:
    """Do mais novo para trás: o que falta no banco, mais os `reler` últimos que temos (o órgão corrige a folha publicada)."""
    de_novo = sorted(tem, reverse=True)[:reler]
    return [c for c in sorted(publicados, reverse=True) if c not in tem or c in de_novo]


ESPERA_BANCO = 300        # s; a troca de um mês do TJRJ segura o banco por mais de 60 s e derrubou a coleta vizinha (29/12/2026)


def gravar_mes(fonte: str, orgao: tuple[str, str], competencia: str, regs: list[dict], db=None) -> int:
    """Troca o mês inteiro numa transação. Vir com menos da metade do que já havia é leitura quebrada: recusa e mantém o que tem.

    `regs`: nome, matricula, cargo, vinculo, bruto, liquido, abonos, descontos; e verbas/verbas_descontos ({rótulo: valor})."""
    if not regs:
        raise ValueError(f"{fonte} {competencia}: nenhuma linha")
    limite = (teto_da_competencia(competencia) or 0) * SUBTETO
    con = abrir_banco(db, timeout=ESPERA_BANCO)
    try:
        con.execute(_DDL)
        con.execute("CREATE INDEX IF NOT EXISTS ix_folha_verbas ON folha_verbas(fonte, competencia)")
        antes = con.execute("SELECT count(*) FROM registros_folha WHERE fonte=? AND competencia=?", (fonte, competencia)).fetchone()[0]
        if len(regs) < antes / 2:
            raise ValueError(f"{fonte} {competencia}: vieram {len(regs)} linhas e já havia {antes}")
        with con:
            for tab in ("registros_folha", "folha_verbas"):
                con.execute(f"DELETE FROM {tab} WHERE fonte=? AND competencia=?", (fonte, competencia))
            con.executemany(
                "INSERT INTO registros_folha (cpf,nome,orgao_codigo,orgao_nome,cargo,vinculo,competencia,remuneracao_bruta,"
                "remuneracao_liquida,abonos,descontos,fonte,matricula,created_at) VALUES ('',?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'))",
                [(r["nome"], *orgao, r["cargo"], r["vinculo"], competencia, r["bruto"], r["liquido"], r["abonos"], r["descontos"],
                  fonte, r["matricula"]) for r in regs])
            con.executemany("INSERT INTO folha_verbas VALUES (?,?,?,?,?,?,?)",
                            [(fonte, competencia, r["matricula"], r["nome"], r["vinculo"], json.dumps(r["verbas"], ensure_ascii=False),
                              json.dumps(r["verbas_descontos"], ensure_ascii=False)) for r in regs if r["bruto"] > limite])
        return len(regs)
    finally:
        con.close()


def coletar_meses(fonte: str, orgao: tuple[str, str], publicados: list[str], baixar, max_meses: int, db=None, reler: int = 2,
                  com_verbas: bool = False) -> dict:
    """`baixar(competencia)` devolve as linhas do mês, ou [] quando a fonte ainda não o publicou."""
    import httpx
    tem = guardados(fonte, db)
    alvo = a_coletar(publicados, guardados(fonte, db, True) if com_verbas else tem, reler)
    res = {"coletadas": [], "sem_publicacao": [], "falhas": []}
    seguidas = 0
    for comp in alvo:
        if len(res["coletadas"]) >= max_meses or seguidas == 3:      # três falhas seguidas: a fonte mudou, insistir não ajuda
            break
        try:
            regs = baixar(comp)
            seguidas = 0
            if regs:
                res["coletadas"].append(f"{comp}:{gravar_mes(fonte, orgao, comp, regs, db)}")
            else:
                res["sem_publicacao"].append(comp)
        except (httpx.HTTPError, ValueError, KeyError, sqlite3.OperationalError) as e:
            seguidas += 1
            res["falhas"].append(f"{comp}: {type(e).__name__}: {str(e)[:120]}")
    return {"ok": not res["falhas"], **res, "faltam": len(alvo) - len(res["coletadas"]) - len(res["sem_publicacao"]),
            "publicado_ate": max(tem | {c.split(":")[0] for c in res["coletadas"]}, default=None)}


def _arquivo():
    return dir_dados() / "folha_fontes.json"


def ler_conferencia() -> dict:
    try:
        return json.loads(_arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def conferencia(fonte: str, resultado: dict, agora: datetime | None = None) -> dict:
    """Anota se a fonte respondeu hoje e até que mês ela publicou. Falha não apaga a última conferência boa."""
    tudo, hoje = ler_conferencia(), (agora or datetime.now()).isoformat(timespec="seconds")
    f = tudo.setdefault(fonte, {})
    f["tentado_em"] = hoje
    if resultado.get("no_ar") and resultado.get("ok") is not False and "erro" not in resultado:
        f.update(conferido_em=hoje, publicado_ate=resultado.get("publicado_ate") or f.get("publicado_ate"), erro=None)
    else:
        f["erro"] = str(resultado.get("erro") or resultado.get("falhas") or resultado.get("nota") or resultado.get("acao") or "falhou")[:200]
    gravar_atomico(_arquivo(), json.dumps(tudo, ensure_ascii=False, indent=1))
    return f


def sem_conferir(dias: float = 3, agora: datetime | None = None) -> dict[str, str]:
    """{fonte: motivo} das que não respondem direito há mais de `dias`: entra no pulso, que avisa."""
    agora, out = agora or datetime.now(), {}
    for fonte, f in ler_conferencia().items():
        bom = f.get("conferido_em")
        if bom is None or (agora - datetime.fromisoformat(bom)).total_seconds() > dias * 86400:
            out[fonte] = f"folha {fonte} sem conferência boa desde {bom or 'sempre'}: {f.get('erro') or 'rotina não rodou'}"
    return out
