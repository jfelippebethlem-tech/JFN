# -*- coding: utf-8 -*-
"""Composição do contracheque de quem passou do teto no Executivo do Estado (que inclui UERJ, UENF e FAPERJ).

A folha em lote só traz o total; sem as verbas, a régua do teto só sabe dizer «a conferir». A consulta oficial por pessoa traz cada
verba. Do mês mais novo para trás, um tanto por dia; quem a fonte não devolve por inteiro fica para a próxima rodada."""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

from compliance_agent.acima_do_teto import teto_da_competencia
from compliance_agent.collectors import folha_mes
from compliance_agent.collectors.arquivos import abrir_banco
from compliance_agent.collectors.folha_estado import _FONTE, contracheque

_JUNTOS = 4


def faltam(con, competencia: str) -> list[tuple[str, str]]:
    return con.execute(
        "SELECT nome, matricula FROM registros_folha r WHERE fonte=? AND competencia=? AND matricula<>'' GROUP BY nome, matricula "
        "HAVING sum(remuneracao_bruta)>? AND NOT EXISTS (SELECT 1 FROM folha_verbas v WHERE v.fonte=? AND v.competencia=? "
        "AND v.matricula=r.matricula AND v.nome=r.nome) ORDER BY sum(remuneracao_bruta) DESC",
        (_FONTE, competencia, teto_da_competencia(competencia), _FONTE, competencia)).fetchall()


def coletar(max_segundos: float = 3000, ler=contracheque) -> dict:
    ate, res = time.monotonic() + max_segundos, {"ok": True, "lidos": 0, "sem_resposta": 0, "faltam": 0}
    con = abrir_banco(timeout=folha_mes.ESPERA_BANCO)
    try:
        con.execute(folha_mes._DDL)
        con.execute("CREATE INDEX IF NOT EXISTS ix_folha_verbas ON folha_verbas(fonte, competencia)")
        meses = [c for (c,) in con.execute("SELECT DISTINCT competencia FROM registros_folha WHERE fonte=? ORDER BY 1 DESC", (_FONTE,))
                 if teto_da_competencia(c)]
        with ThreadPoolExecutor(_JUNTOS) as ex:
            for comp in meses:
                pessoas = faltam(con, comp)
                while pessoas and time.monotonic() < ate:
                    lote, pessoas = pessoas[:80], pessoas[80:]
                    lidos = list(ex.map(lambda p: ler(int(comp[:4]), int(comp[5:7]), p[1], p[0]), lote))
                    linhas = [(_FONTE, comp, mat, nome, "", json.dumps(v, ensure_ascii=False), "{}")
                              for (nome, mat), v in zip(lote, lidos) if v]
                    with con:
                        con.executemany("INSERT INTO folha_verbas VALUES (?,?,?,?,?,?,?)", linhas)
                    res["lidos"] += len(linhas)
                    res["sem_resposta"] += len(lote) - len(linhas)
                    if not linhas:                                  # um lote inteiro sem resposta: a fonte caiu
                        return {**res, "ok": False, "erro": "a consulta por pessoa parou de responder"}
                res["faltam"] += len(pessoas)
    finally:
        con.close()
    return res


if __name__ == "__main__":
    print(json.dumps(coletar(), ensure_ascii=False))
