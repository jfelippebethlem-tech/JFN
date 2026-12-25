"""Laudos já prontos em que o serviço sem contrato pago por TAC ficou abaixo de grave (24/12/2026, dono: «sempre é grave pagar
por tac»): sobe por REGRA, sem IA e sem cota. Cada um ganha versão nova (a anterior fica guardada), com o grau que o modelo
tinha dado e o motivo em cada achado, e o caso é avisado como em qualquer laudo novo.

    python -m tools.regra_tac_laudos              # ensaio: lista o que mudaria
    python -m tools.regra_tac_laudos --executar
"""
from __future__ import annotations

import argparse
import copy
import os

from compliance_agent.aplicacao.estagios import periciar as E11


def laudo_com_regra(laudo: dict) -> tuple[dict, int] | None:
    """(laudo novo, achados que subiram) ou None. `chave_lida` = a chave da leitura: sem ela a perícia não se reconheceria
    como já feita e releria tudo."""
    novo = copy.deepcopy(laudo)
    if not (n := E11.aplicar_regra_do_tac(novo["eixos"])):
        return None
    novo["chave_lida"] = laudo.get("chave_lida") or laudo["chave"]
    novo["chave"] = E11._sha(f"{laudo['chave']}|tac-sempre-grave")
    novo["grau_global"] = E11.grau_global(novo["eixos"])
    if novo["grau_global"] is not None and novo["grau_global"] > 0:
        novo["estado_global"] = E11.PROPOSTA
    novo["e12"] = E11.motivos_e12(novo)
    return novo, n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executar", action="store_true")
    a = ap.parse_args(argv)
    os.environ[E11.ENV_TAC_REGRA] = "1"
    from compliance_agent.fluxo import fila
    con = E11.conectar()
    fluxo = fila.conectar() if a.executar else None
    subiram = mudaram = 0
    try:
        for (laudo,) in con.execute("SELECT laudo FROM laudos_v2 WHERE vigente ORDER BY processo").fetchall():
            if (r := laudo_com_regra(laudo)) is None:
                continue
            novo, n = r
            mudaram += 1
            subiram += (laudo["grau_global"] or 0) < novo["grau_global"] if novo["grau_global"] is not None else 0
            print(f"{laudo['processo']}: {n} achado(s), nota {laudo['grau_global']} → {novo['grau_global']}")
            for nome, e in novo["eixos"].items():
                for x, antes in zip(e["achados"], laudo["eixos"][nome]["achados"], strict=True):
                    if x.get("grau") != antes.get("grau"):
                        print(f"    {nome} {x['ponto']}: {x['descricao'][:300]}")
            if a.executar:
                g = E11.gravar_laudo(con, novo)
                for e in E11.eventos_do_laudo(laudo["processo"], {"nova_versao": g["nova"]}):
                    fila.emitir(fluxo, e["fonte"], e["tipo"], e["chave"], {"regra": "tac-sempre-grave", "versao": g["versao"]})
    finally:
        con.close()
        if fluxo is not None:
            fluxo.close()
    print(f"regra_tac_laudos: {mudaram} laudos com achado que sobe, {subiram} passam a grave"
          + ("" if a.executar else " (ensaio: nada gravado)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
