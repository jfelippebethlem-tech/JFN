# -*- coding: utf-8 -*-
"""Reabre o E6 dos documentos «a_conferir» para as passadas novas do recorte (e6-3, dono 29/11/2026: «primeiro confere
o OCR todo»; «leitura na GPU do it-campo e depois uma IA grátis com visão se necessário»).

`a_conferir` é decisão TERMINAL do E6 — o documento não volta sozinho. Esta ferramenta só REABRE os jobs `feito`
(`confirmar_ocr:<processo>|<doc_id>|<sha16>`), zerando as tentativas; quem roda é o supervisor, quando o dono religar.
Medido em 29/11: 1.048 documentos (364 processos; 17.909 números sem nível A).

    python -m tools.reabrir_ocr_a_conferir              # ensaio: só conta
    python -m tools.reabrir_ocr_a_conferir --executar   # reabre
"""
from __future__ import annotations

import argparse
import sys


def chaves(cap) -> list[str]:
    """A chave do job leva o sha do BINÁRIO (entrada do OCR); a conferência guarda o do TEXTO (saída do E5)."""
    return [f"confirmar_ocr:{p}|{d}|{str(s)[:16]}" for p, d, s in cap.execute(
        "SELECT DISTINCT c.processo, c.doc_id, t.entrada_sha FROM ocr_conferencia c JOIN transformacao t ON "
        "t.processo = c.processo AND t.doc_id = c.doc_id AND t.tipo = 'ocr' AND t.saida_sha = c.texto_sha "
        "WHERE c.estado = 'a_conferir' ORDER BY 1, 2")]


def reabrir(con, ks: list[str]) -> int:
    r = con.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = 0, erro_tipo = NULL, erro_resumo = NULL, efeito = NULL, "
        "dono = NULL, prazo = NULL, concluido_em = NULL, disponivel_em = now() "
        "WHERE chave = ANY(%s) AND estado = 'feito' RETURNING chave", (ks,)).fetchall()
    return len(r)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reabrir_ocr_a_conferir")
    ap.add_argument("--executar", action="store_true")
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.fluxo import fila
    cap = E8._conectar_captura({})
    try:
        ks = chaves(cap)
    finally:
        cap.close()
    con = fila.conectar()
    try:
        existentes = con.execute("SELECT estado, count(*) FROM jobs WHERE chave = ANY(%s) GROUP BY estado",
                                 (ks,)).fetchall()
        print(f"documentos a_conferir: {len(ks)}; jobs na fila por estado: {dict(existentes)}")
        if a.executar:
            print(f"reabertos: {reabrir(con, ks)}")
        else:
            print("ensaio: nada reaberto (use --executar)")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
