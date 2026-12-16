# -*- coding: utf-8 -*-
"""Realinha OB do SIAFE gravada com as colunas deslocadas (contrato `ob_orcamentaria_siafe.status_envio`).

16/12/2026 (medido): a coleta de 07/06/2026 gravou 45 OB da UG 010100 (2017, 2019, 2020, 2023) com cada campo uma
coluna fora do lugar — o número da PD em `status_envio`, o valor por extenso em `nome_credor` e `valor` = 0. R$
6.822.519,07 contabilizados ficavam fora de toda soma de pago. O realinhamento só move o que a própria linha trouxe
(nada é inventado) e só toca a linha que passa em TODAS as conferências do formato; a linha original vai antes para
um arquivo de cópia.
    python -m tools.realinhar_ob_deslocada             # ensaio: conta e mostra
    python -m tools.realinhar_ob_deslocada --aplicar
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DB = RAIZ / "data" / "compliance.db"
COPIAS = RAIZ / "data" / "backups"

DOMINIO_ENVIO = ("Processado e Pago", "Enviado Manualmente", "Erro no Pagamento", "Enviado ao Banco",
                 "Parcialmente Pago", "Aguardando Envio", "Aguardando Geração RE")
# coluna certa ← coluna onde o valor caiu
MAPA = {"credor": "tipo_ob", "nome_credor": "nl", "ug_liquidante": "credor", "status_envio": "ug_liquidante",
        "pd": "status_envio", "tipo_regularizacao": "gd", "qtd_impressoes": "processo", "competencia": "re",
        "vinculacao_pagamento": "pd"}
ESVAZIAR = ("finalidade", "tipo_ob", "nl", "gd", "processo", "re")


def valor_br(t: str) -> float:
    return float(t.replace(".", "").replace(",", "."))


def deslocada(r: dict) -> bool:
    """A linha tem o formato do deslocamento, em TODAS as conferências (controle: uma falha = não toca)."""
    return bool(re.fullmatch(r"\d{4}PD\d+", r["status_envio"] or "")
                and r["ug_liquidante"] in DOMINIO_ENVIO
                and re.fullmatch(r"\d{11}|\d{14}|[A-Z]{2}\d+", r["tipo_ob"] or "")
                and re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{2}", r["nome_credor"] or "")
                and re.fullmatch(r"\d{2}/\d{2}/\d{4}", r["re"] or "")
                and not (r["valor"] or 0))


def realinhar(r: dict) -> dict:
    novo = dict(r)
    for certa, caiu in MAPA.items():
        novo[certa] = r[caiu]
    for c in ESVAZIAR:
        novo[c] = ""
    novo["valor"] = valor_br(r["nome_credor"])
    return novo


def rodar(con: sqlite3.Connection, aplicar: bool, copias: Path = COPIAS) -> dict:
    con.row_factory = sqlite3.Row
    # ob-qualquer-status: reparo de FORMATO da linha (qualquer status), não soma valor pago
    linhas = [dict(x) for x in con.execute("SELECT * FROM ob_orcamentaria_siafe WHERE status_envio GLOB '[0-9][0-9][0-9][0-9]PD*'")]
    boas = [x for x in linhas if deslocada(x)]
    r = {"suspeitas": len(linhas), "realinhaveis": len(boas), "recusadas": [x["numero_ob"] for x in linhas if not deslocada(x)],
         "valor": round(sum(valor_br(x["nome_credor"]) for x in boas), 2), "aplicado": 0}
    if aplicar and boas:
        copias.mkdir(parents=True, exist_ok=True)
        arq = copias / f"ob_deslocadas_{time.strftime('%Y%m%d_%H%M%S')}.json"
        arq.write_text(json.dumps(boas, ensure_ascii=False, indent=1), encoding="utf-8")
        r["copia"] = str(arq)
        campos = list(MAPA) + list(ESVAZIAR) + ["valor"]
        with con:
            for x in boas:
                n = realinhar(x)
                r["aplicado"] += con.execute(
                    f"UPDATE ob_orcamentaria_siafe SET {', '.join(c + ' = ?' for c in campos)} "
                    "WHERE numero_ob = ? AND ug_emitente = ? AND status_envio = ?",
                    [n[c] for c in campos] + [x["numero_ob"], x["ug_emitente"], x["status_envio"]]).rowcount
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)
    con = sqlite3.connect(DB, timeout=60)
    print(json.dumps(rodar(con, a.aplicar), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
