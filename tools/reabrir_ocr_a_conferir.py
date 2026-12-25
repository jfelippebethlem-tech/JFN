# -*- coding: utf-8 -*-
"""Reabre o E6 dos documentos «a_conferir» para as passadas novas do recorte (e6-3, dono 29/11/2026: «primeiro confere
o OCR todo»; «leitura na GPU do it-campo e depois uma IA grátis com visão se necessário»).

`a_conferir` é decisão TERMINAL do E6 — o documento não volta sozinho. Esta ferramenta só REABRE os jobs `feito`
(`confirmar_ocr:<processo>|<doc_id>|<sha16>`), zerando as tentativas; quem roda é o supervisor, quando o dono religar.
Medido em 29/11: 1.048 documentos (364 processos; 17.909 números sem nível A).

24/12/2026: agora é rotina. `--regra-nova` reabre só quem foi decidido por regra ANTERIOR (`confirmar_ocr.REGRA`): uma
chance por mudança de regra, nunca em laço, e o E6 lê só o que falta (`leituras_guardadas`).

    python -m tools.reabrir_ocr_a_conferir              # ensaio: só conta
    python -m tools.reabrir_ocr_a_conferir --executar   # reabre
"""
from __future__ import annotations

import argparse
import sys


def chaves(cap, regra: str | None = None, menos: str | None = None) -> list[str]:
    """A chave do job leva o sha do BINÁRIO (entrada do OCR); a conferência guarda o do TEXTO (saída do E5). `menos`: a
    regra que fica de fora."""
    return [f"confirmar_ocr:{p}|{d}|{str(s)[:16]}" for p, d, s in cap.execute(
        "SELECT DISTINCT c.processo, c.doc_id, t.entrada_sha FROM ocr_conferencia c JOIN transformacao t ON "
        "t.processo = c.processo AND t.doc_id = c.doc_id AND t.tipo = 'ocr' AND t.saida_sha = c.texto_sha "
        "WHERE c.estado = 'a_conferir' AND (%s::text IS NULL OR c.fontes->>'regra' IS DISTINCT FROM %s) "
        "AND (%s::text IS NULL OR c.fontes->>'regra' IS DISTINCT FROM %s) ORDER BY 1, 2", (regra, regra, menos, menos))]


def itcampo_vivo(con) -> bool:
    from compliance_agent.fluxo import fila
    return con.execute("SELECT 1 FROM nos WHERE no = 'itcampo' AND heartbeat_em > now() - make_interval(secs => %s)",
                       (fila.NO_SEM_HEARTBEAT_S,)).fetchone() is not None


def reabrir(con, ks: list[str], so_no: str | None = None, so_esperados: bool = False) -> int:
    """`so_esperados`: só documento de processo com a leitura (`fatos`) na fila — cota não vai para quem ninguém espera.
    `so_no`: restringe os jobs reabertos a UM nó pelo `payload->'nos'` (o mesmo filtro da reserva; a `volta` do
    estágio segue valendo se o nó cair). ATENÇÃO (30/11/2026): usei `--so-no vm2` achando que só a VM-2 tinha a visão —
    era o contrário, o it-campo tinha visão E a 3ª leitura na GPU; desfeito na hora. Antes de restringir, conferir os
    leitores no AMBIENTE REAL do supervisor de cada nó (`/proc/<pid>/environ`)."""
    nos = "" if not so_no else ", payload = jsonb_set(payload, '{nos}', to_jsonb(ARRAY[%s]::text[])), no_preferido = %s"
    r = con.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = 0, erro_tipo = NULL, erro_resumo = NULL, efeito = NULL, "
        "dono = NULL, prazo = NULL, concluido_em = NULL, disponivel_em = now()" + nos +
        " WHERE chave = ANY(%s) AND estado = 'feito'" + (
            " AND payload->>'processo' IN (SELECT payload->>'processo' FROM jobs WHERE tipo = 'fatos' AND estado = 'fila')"
            if so_esperados else "") + " RETURNING chave", ((so_no, so_no, ks) if so_no else (ks,))).fetchall()
    return len(r)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reabrir_ocr_a_conferir")
    ap.add_argument("--executar", action="store_true")
    ap.add_argument("--regra-nova", action="store_true", help="só os decididos por regra anterior à de hoje")
    ap.add_argument("--so-no", help="reabre restrito a este nó (conferir antes os leitores no ambiente real do supervisor)")
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import confirmar_ocr as E6
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.fluxo import fila
    con = fila.conectar()
    try:
        cap = E8._conectar_captura({})
        try:       # sem o it-campo, o que só espera a 4ª leitura fica fora: reaberto, seguraria a leitura (E8) do processo à toa
            ks = chaves(cap, E6.REGRA if a.regra_nova else None, None if itcampo_vivo(con) else E6.SEM_4A)
        finally:
            cap.close()
        existentes = con.execute("SELECT estado, count(*) FROM jobs WHERE chave = ANY(%s) GROUP BY estado",
                                 (ks,)).fetchall()
        print(f"documentos a_conferir: {len(ks)}; jobs na fila por estado: {dict(existentes)}")
        if a.executar:
            print(f"reabertos: {reabrir(con, ks, a.so_no, a.regra_nova)}" + (f" (só no nó {a.so_no})" if a.so_no else ""))
        else:
            print("ensaio: nada reaberto (use --executar)")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
