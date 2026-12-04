# -*- coding: utf-8 -*-
"""CLI do motor de fluxo.

    python -m compliance_agent.fluxo supervisor --no vm1 [--uma-volta] [--isolamento auto|systemd|subprocesso]
    python -m compliance_agent.fluxo saude [--esperados vm1,vm2,itcampo]   # padrão: os nós do yaml
    python -m compliance_agent.fluxo eco <chave>        # enfileira um job E0 de teste (prova ponta a ponta)
    python -m compliance_agent.fluxo agenda sincronizar  # fluxo.agenda ← config/fluxo.yaml (linha nova: ativo=false)
    python -m compliance_agent.fluxo ritmo medir|status  # assinatura: mede e publica em fluxo.metricas / o que o motor lê
    python -m compliance_agent.fluxo interruptor status|definir <chave> <valor> [--no X] [--motivo ...]|limpar <chave> [--no X]
O schema: `python -m compliance_agent.fluxo.schema verificar|aplicar`.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from compliance_agent.fluxo import fila, planejador
from compliance_agent.fluxo.supervisor import Supervisor


def resolver_dsn(log=logging.getLogger("fluxo.boot")) -> str | None:
    """O9.0: o supervisor ACHA o DSN do PG pelo resolvedor de credenciais (ambiente → arquivos locais → VM-1 por
    ssh), nunca por cópia entre máquinas (regra do dono). O valor fica SÓ na memória: no `os.environ` deste processo,
    herdado pelos filhos (dsn_vigente lê o ambiente primeiro). Devolve ONDE achou (nunca o valor) ou None."""
    import os

    from compliance_agent import credenciais
    from compliance_agent.evidencias import ENV_DSN, dsn_vigente
    if dsn_vigente():
        return "ambiente/arquivo local"
    v = credenciais.obter(ENV_DSN)
    if not v:
        log.error("DSN do PG não encontrado em nenhuma máquina (%s)", ENV_DSN)
        return None
    os.environ[ENV_DSN] = v
    onde = credenciais.onde(ENV_DSN)
    log.info("DSN do PG pelo resolvedor de credenciais: %s (nada gravado em disco)", onde)
    return onde


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m compliance_agent.fluxo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("supervisor")
    s.add_argument("--no", required=True)
    s.add_argument("--uma-volta", action="store_true", help="uma volta, espera os filhos dela e sai")
    s.add_argument("--isolamento", default="auto", choices=("auto", "systemd", "subprocesso"))
    h = sub.add_parser("saude")
    h.add_argument("--esperados", default="")
    e = sub.add_parser("eco")
    e.add_argument("chave")
    ag = sub.add_parser("agenda")
    ag_sub = ag.add_subparsers(dest="acao", required=True)
    sinc = ag_sub.add_parser("sincronizar", help="grava a agenda do yaml; linha nova entra DESLIGADA (O9.0 religa)")
    sinc.add_argument("--grafo", default=None, help="caminho do fluxo.yaml (padrão: config/fluxo.yaml)")
    rt = sub.add_parser("ritmo", help="ritmo da assinatura no PG (fluxo/ritmo.py)")
    rt.add_argument("acao", choices=("medir", "status"))
    rt.add_argument("--no", default="vm1")
    # dono 4/12/2026: «crie interruptores pros nossos setups» (fluxo/interruptores.py; o supervisor relê a cada 60 s)
    it = sub.add_parser("interruptor", help="interruptores dos setups no PG (fluxo/interruptores.py)")
    it_sub = it.add_subparsers(dest="acao", required=True)
    it_sub.add_parser("status", help="o que está definido, o efetivo por nó e o que cada supervisor aplicou")
    itd = it_sub.add_parser("definir")
    itd.add_argument("chave")
    itd.add_argument("valor")
    itd.add_argument("--no", default=None, help="só neste nó (sem: todos os nós)")
    itd.add_argument("--motivo", default=None)
    itd.add_argument("--por", default=None, help="quem definiu (padrão: usuário@máquina)")
    itl = it_sub.add_parser("limpar")
    itl.add_argument("chave")
    itl.add_argument("--no", default=None)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if a.cmd == "supervisor":
        if resolver_dsn() is None:
            return 2
        sup = Supervisor(no=a.no, isolamento=a.isolamento)
        if a.uma_volta:
            r = sup.uma_volta()
            r["drenados"] = sup.drenar()
            sup.fechar()
            print(json.dumps(r, ensure_ascii=False, default=str))
            return 0
        sup.rodar()
        return 0
    con = fila.conectar()
    try:
        if a.cmd == "saude":
            from compliance_agent.fluxo import grafo
            g = grafo.carregar()
            r = planejador.saude(con, tuple(n for n in a.esperados.split(",") if n) or tuple(g.nos),
                                 g.grafo_planejador(), g.terminais(), g.dividas())
        elif a.cmd == "agenda":
            from compliance_agent.fluxo import grafo
            r = {"esquema": fila.esquema_vigente(),
                 **planejador.sincronizar_agenda(con, (g := grafo.carregar(a.grafo)).agenda_linhas() + g.agenda_nativa())}
        elif a.cmd == "ritmo":
            from compliance_agent.fluxo import ritmo
            if a.acao == "medir":
                r = ritmo.medir_e_publicar(con, a.no)
            else:
                m, idade = ritmo.ler(con)
                r = {"medicao": m, "idade_s": idade,
                     "motivo_por_tarefa": {t: ritmo.motivo(con, t) for t in ("triagem", "conferencia_opus", "canario")}}
        elif a.cmd == "interruptor":
            from compliance_agent.fluxo import grafo, interruptores
            try:
                if a.acao == "definir":
                    import getpass
                    import socket
                    por = a.por or f"{getpass.getuser()}@{socket.gethostname()}"
                    r = {"definido": a.chave, "no": a.no or "todos",
                         "valor": interruptores.definir(con, a.chave, a.valor, no=a.no, por=por, motivo=a.motivo),
                         "vale_em": f"até {interruptores.RELER_S:.0f} s (próxima releitura do supervisor)"}
                elif a.acao == "limpar":
                    r = {"limpo": a.chave, "no": a.no or "todos", "linhas": interruptores.limpar(con, a.chave, no=a.no)}
                else:
                    r = interruptores.status(con, tuple(grafo.carregar().nos))
            except ValueError as exc:
                print(json.dumps({"erro": str(exc)}, ensure_ascii=False), file=sys.stderr)
                return 2
        else:
            r = {"id": fila.enfileirar(con, "eco", f"eco:{a.chave}", {"origem": "cli"})}
    finally:
        con.close()
    print(json.dumps(r, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
