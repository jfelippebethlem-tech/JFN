# -*- coding: utf-8 -*-
"""Quem escreve no SQLite não vai à rede com a transação aberta (25/12/2026).

A coleta de aditivos fechava a transação a cada 100 contratos, com rede e pausa entre um e outro: o banco ficava travado
quase o tempo todo e a releitura do PNCP caiu de 435 para 28 itens por minuto. O mesmo desenho estava em 11 laços.
"""
from __future__ import annotations

import ast
import asyncio
import re
import sqlite3
import subprocess
from pathlib import Path

from compliance_agent.collectors import pncp

RAIZ = Path(__file__).resolve().parents[1]
REDE = re.compile(r"\bawait \w|time\.sleep\(|requests\.(get|post)|httpx\.|urlopen|\.goto\(|client\.(get|post)|buscar_negocio")
ESCRITA = re.compile(r"execute(many)?\(\s*f?[\"']+\s*(INSERT|UPDATE|DELETE|REPLACE)|_(gravar|upsert|salvar)\w*\(con", re.I)
# conferidos à mão: juntam tudo antes de gravar, ou o gravador chamado fecha a própria transação
CONFERIDOS = {("compliance_agent/collectors/compras_itens.py", "coletar"), ("compliance_agent/collectors/folha_estado.py", "coletar"),
              ("compliance_agent/collectors/folha_estado.py", "_completar_cpf"), ("tools/lex_execucao.py", "_gravar")}


def _culpados(fonte: str) -> list[str]:
    """Funções com laço que escreve e usa a rede, mas só fecha a transação em lote ou depois do laço."""
    achados, linhas = [], fonte.split("\n")
    for fn in ast.walk(ast.parse(fonte)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for laco in ast.walk(fn):
            if not isinstance(laco, (ast.For, ast.While, ast.AsyncFor)):
                continue
            corpo = "\n".join(linhas[laco.lineno - 1:laco.end_lineno])
            if not (ESCRITA.search(corpo) and REDE.search(corpo)) or "with con" in corpo:
                continue
            em_lote = {id(c) for i in ast.walk(laco) if isinstance(i, ast.If) and re.search(r"% .*== 0", ast.unparse(i.test))
                       for c in ast.walk(i)}
            commits = [c for c in ast.walk(laco) if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "commit"]
            if all(id(c) in em_lote for c in commits):
                achados.append(fn.name)
    return achados


def test_o_detector_acusa_o_desenho_antigo_e_aceita_o_novo():
    antigo = ("async def f(con):\n for x in y:\n  r = await rede(x)\n  con.execute('INSERT INTO t VALUES (1)')\n"
              "  if n % 100 == 0:\n   con.commit()\n")
    assert _culpados(antigo) == ["f"]
    assert _culpados(antigo.replace("  if n % 100 == 0:\n   con", "  con")) == []


def test_nenhum_laco_escreve_e_vai_a_rede_com_a_transacao_aberta():
    arqs = subprocess.run(["git", "ls-files", "compliance_agent/*.py", "tools/*.py"], cwd=RAIZ, capture_output=True, text=True,
                          check=True).stdout.split()
    assert len(arqs) > 300
    maus = {(a, f) for a in arqs if (RAIZ / a).is_file() and "psycopg" not in (t := (RAIZ / a).read_text()) for f in _culpados(t)}
    assert maus - CONFERIDOS == set()


def test_aditivos_do_estado_chamam_a_rede_com_o_banco_livre(monkeypatch):
    from compliance_agent.pcrj.gastos_db import init_schema
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_schema(con)
    for k in range(1, 6):
        con.execute("INSERT INTO pcrj_contratos (numero_controle_pncp, orgao_cnpj, valor_inicial) VALUES (?,?,1)",
                    (f"42498600000171-2-00000{k}/2025", "42498600000171"))
    con.commit()
    aberta = []

    async def rede(*a):
        aberta.append(con.in_transaction)
        return True, []
    monkeypatch.setattr(pncp, "_termos_medidos", rede)
    r = asyncio.run(pncp.coletar_contratos_estado(con, so_aditivos=True, pausa=0))
    assert r["aditivos_checados"] == 5 and aberta == [False] * 5
