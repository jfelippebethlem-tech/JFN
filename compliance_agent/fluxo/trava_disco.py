"""Trava de disco entre nós: pausa um estágio quando o disco de OUTRO nó que ele enche fica sem folga.

15/12/2026: a VM-2 chegou a 90% (3,8 GB/h de PDF do SEI no cache — a captura dela e o espelho das capturas do
it-campo). O governador de cada nó só mede o próprio disco: o it-campo, com 71% livre, seguia capturando e enchendo a
VM-2, onde mora o PG (em 12/12 o disco a 100% derrubou o PG e, com ele, os quatro nós).

Roda no ciclo do líder (planejador.ciclo). Lê o disco livre que cada nó já publica em `nos.psi.disco_livre_pct`:
  · livre < PAUSA_PCT  ⇒ tira o estágio da `liberacao` e guarda a linha em `pausas_disco` (os jobs esperam na fila;
                         nada se perde);
  · livre ≥ VOLTA_PCT  ⇒ devolve a linha guardada (só o que ESTA trava pausou: estágio tirado pelo disjuntor ou pelo
                         dono não volta por aqui);
  · heartbeat velho ou leitura ausente ⇒ não decide (dado velho não pausa nem religa);
  · nó desligado há mais de DESLIGADO_S ⇒ devolve: ele não reserva job, logo não enche o disco, e os outros nós do estágio seguem.
    Se voltar cheio, o primeiro ciclo com leitura fresca pausa de novo. 02/01/2027: o it-campo pausou o E3 com 1,3% livre, foi
    desligado para recriar o disco, e a VM-3 (70 GB livres) passou 13 h sem capturar nada.
A folga entre os dois limites evita liga-desliga a cada ciclo.
"""
from __future__ import annotations

import json

# estágio → nó cujo disco ele enche. 15/12/2026: o E3 era → vm2 (espelho do it-campo); a captura passou a morar no
# it-campo, sem espelho (fluxo.yaml E3) ⇒ o disco que ela enche é o do it-campo (WSL, 1 TB). A pausa feita com «vm2»
# é devolvida pelo mesmo critério, lido agora no it-campo.
TRAVAS = {"E3": "itcampo"}
PAUSA_PCT = 12.0      # livre abaixo disto (uso ≥ 88%) pausa
VOLTA_PCT = 20.0      # livre a partir disto (uso ≤ 80%) devolve
HEARTBEAT_MAX_S = 300
DESLIGADO_S = 1800


def _livre(con, no: str) -> float | None:
    r = con.execute("SELECT (psi->>'disco_livre_pct')::real FROM nos WHERE no = %s "
                    "AND heartbeat_em > now() - make_interval(secs => %s)", (no, HEARTBEAT_MAX_S)).fetchone()
    return None if r is None or r[0] is None else float(r[0])


def _desligado(con, no: str) -> bool:
    return con.execute("SELECT 1 FROM nos WHERE no = %s AND heartbeat_em < now() - make_interval(secs => %s)", (no, DESLIGADO_S)).fetchone() is not None


def ciclo(con) -> dict:
    out: dict = {}
    for estagio, no in TRAVAS.items():
        livre, fora = _livre(con, no), _desligado(con, no)
        if livre is None and not fora:
            continue
        pausado = con.execute("SELECT 1 FROM pausas_disco WHERE estagio = %s", (estagio,)).fetchone()
        if not fora and not pausado and livre < PAUSA_PCT:
            with con.transaction():
                linha = con.execute("DELETE FROM liberacao WHERE estagio = %s RETURNING estagio, liberado_em::text, "
                                    "por, nota", (estagio,)).fetchone()
                if linha is None:          # já fora da liberação por outro motivo: não é desta trava
                    continue
                con.execute("INSERT INTO pausas_disco(estagio, no, livre_pct, linha) VALUES (%s, %s, %s, %s)",
                            (estagio, no, livre, json.dumps(dict(zip(("estagio", "liberado_em", "por", "nota"),
                                                                     linha)))))
            out[estagio] = f"pausado: {no} com {livre:.1f}% livre"
        elif pausado and (fora or livre >= VOLTA_PCT):
            with con.transaction():
                (l,) = con.execute("DELETE FROM pausas_disco WHERE estagio = %s RETURNING linha", (estagio,)).fetchone()
                con.execute("INSERT INTO liberacao(estagio, liberado_em, por, nota) VALUES (%s, %s, %s, %s) "
                            "ON CONFLICT DO NOTHING", (l["estagio"], l["liberado_em"], l["por"], l["nota"]))
            out[estagio] = f"devolvido: {no} " + ("desligado" if fora else f"com {livre:.1f}% livre")
    return out
