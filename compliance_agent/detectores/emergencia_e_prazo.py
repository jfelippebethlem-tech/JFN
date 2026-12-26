# -*- coding: utf-8 -*-
"""Emergência recontratada, emergência que esperou e edital com prazo curto: gravação para a página do processo e o painel.

As réguas moram em `emergencia_prazo` e `prazo_edital_pncp`; aqui só se junta por processo e se grava em achados.db
(`achado_detector`). Os mesmos sinais chegam à perícia pelo E10 (`aplicacao/detectores/emergencia_e_prazo.py`), com estes textos.

    python -m compliance_agent.detectores.emergencia_e_prazo --gravar
"""
from __future__ import annotations

import json
import re
import sqlite3

from compliance_agent import emergencia_prazo, prazo_edital_pncp
from compliance_agent.detectores.base import ResultadoDetector
from compliance_agent.dominio import processo_id as PID
from compliance_agent.reporting.intel_base import reais

ESCOPO = "emergencia_e_prazo"
RECONTRATADA, ESPEROU, PRAZO = "EMG-RECONTRATADA", "EMG-ESPEROU", "EDITAL-PRAZO"
FALTA_DESTAQUE = 2                # 26/12/2026: 39 dos 61 fortes faltavam por um dia só, que uma contagem diferente explica
INOCENTE = {
    RECONTRATADA: "Situação emergencial nova e diferente da primeira, ou licitação em curso parada por decisão de terceiro.",
    ESPEROU: "Processo aberto como licitação e convertido depois em emergência: a data da conversão só está nos autos.",
    PRAZO: "Edital divulgado antes em outro meio, ou reaberto depois de errata: conferir o aviso nos autos.",
}


def _br(iso: str | None) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else "?"


def processo_sei(x: str | None) -> str | None:
    """`SEI-UUUUUU/NNNNNN/AAAA`. O TCE-RJ e o SIGA põem o lote no meio («080002/010448/3/2024»): os autos são os do processo de base."""
    d = re.sub(r"\D", "", x or "")
    return PID.legivel(x) or (PID.legivel(d[:12] + d[-4:]) if len(d) in (17, 18) else None)


def firme(sinal: str, x: dict) -> bool:
    """O que vira INDÍCIO. A espera sem termo de ajuste no meio não distingue a emergência que esperou da licitação convertida."""
    return bool(x["termos"]) if sinal == ESPEROU else x["nivel"] == "forte"


def texto(sinal: str, x: dict) -> str:
    if sinal == RECONTRATADA:
        return (f"{x['empresa']} foi contratada por emergência em {_br(x['contratado'])} ({reais(x['valor'])}) para o mesmo serviço e a mesma unidade "
                f"da emergência de {_br(x['anterior_contratado'])} ({reais(x['anterior_valor'])}, processo {processo_sei(x['anterior']) or x['anterior']}). "
                "Valores contratados, não pagos. O art. 75, VIII, da Lei 14.133/2021 veda recontratar a empresa pela mesma emergência além de um ano (STF, ADI 6.890)."
                + (" A anterior foi pelo art. 24, IV, da Lei 8.666/1993, que o inciso não cita: conferir nos autos se a emergência é a mesma."
                   if x["anterior_lei"].startswith("8.666") else ""))
    if sinal == ESPEROU:
        n = len(x["termos"])
        pago = (f" Enquanto isso, {n} termo(s) de ajuste de contas de {reais(x['valor_termos'])} indenizaram o mesmo serviço na unidade." if n else
                " Não se achou termo de ajuste no intervalo.")
        return (f"O contrato emergencial de {x['empresa']} ({reais(x['valor'])}, valor contratado) saiu em {_br(x['contratado'])}, ao menos "
                f"{x['espera_minima_dias']} dias depois do ano em que o processo foi aberto.{pago}")
    falta = x["minimo"] - x["dias_uteis"]
    return (f"Edital publicado no PNCP em {_br(x['publicacao'])} com propostas até {_br(x['encerramento'])}: {x['dias_uteis']} dias úteis, e a Lei "
            f"{x['lei']} pede {x['minimo']} para {'serviço' if x['natureza'] == 'servico' else 'compra'} (faltam {falta}). Estimado: "
            f"{reais(x['valor_estimado']) if x['valor_estimado'] else 'INDISPONÍVEL'}.")


def destaque(x: dict) -> bool:
    return x["minimo"] - x["dias_uteis"] >= FALTA_DESTAQUE


def sinais(con: sqlite3.Connection) -> dict[str, list[dict]]:
    """Só o que se liga: recontratada e prazo no nível forte; a espera de 90 dias ou mais, toda."""
    e = emergencia_prazo.apurar(con)
    p = prazo_edital_pncp.apurar(con)["achados"] if con.execute("SELECT 1 FROM sqlite_master WHERE name='pncp_certame_datas'").fetchone() else []
    return {RECONTRATADA: [x for x in e["recontratada"] if x["nivel"] == "forte"], ESPEROU: e["esperou"],
            PRAZO: [x for x in p if x["nivel"] == "forte"]}


def _score(sinal: str, x: dict) -> float:
    if sinal == PRAZO:
        return 0.6 if destaque(x) else 0.35
    return 0.7 if sinal == RECONTRATADA else 0.6 if firme(sinal, x) else 0.35


def resultados(con: sqlite3.Connection, sinal: str, xs: list[dict]) -> list[tuple[str, ResultadoDetector]]:
    """(unidade, resultado), um por processo: os lotes do mesmo processo se somam no texto, e a página acha pelo número com SEI-."""
    por: dict[tuple[str, str], list[dict]] = {}
    for x in xs:
        bruto = x.get("sei_norm") or x.get("processo")          # sem número legível, vai como veio: achado não some calado
        por.setdefault((str(x["unidade"] or "?"), processo_sei(bruto) or str(bruto)), []).append(x)
    out = []
    for (uni, proc), g in por.items():
        r = ResultadoDetector(sinal, proc, score=max(_score(sinal, x) for x in g), status="confirmado", explicacao_inocente=INOCENTE[sinal],
                              motivo_refutacao=" ".join(texto(sinal, x) for x in g[:4]))
        r.valores = {"n": len(g), "valor": round(sum(x.get("valor") or x.get("valor_estimado") or 0 for x in g), 2),
                     **({"destaque": any(destaque(x) for x in g)} if sinal == PRAZO else {}), "itens": g[:4]}
        for x in g:
            if sinal == PRAZO:
                r.add_evidencia(f"PNCP, certame {x['certame']}", f"publicação {x['publicacao']}, encerramento {x['encerramento']}")
            else:
                r.add_evidencia(f"SIGA, contratação {x['contratacao']}", x["objeto"])
                for t in x["termos"][:12]:
                    r.add_evidencia(f"DOERJ, termo {t['numero']} (processo {t['processo']})", f"{t['de']} a {t['ate']}: {reais(t['valor'])}")
        out.append((uni, r))
    return out


def gravar(con: sqlite3.Connection, ca: sqlite3.Connection) -> dict[str, int]:
    from compliance_agent.varredura_orgaos import _persistir, rebaixar_os_que_cairam
    n = {}
    for sinal, xs in sinais(con).items():
        rs = resultados(con, sinal, xs)
        for uni, r in rs:
            _persistir(ca, uni, ESCOPO, [r])
        n[sinal] = len(rs)
        if rs:                                   # nada apurado é fonte ausente, não regra que caiu
            rebaixar_os_que_cairam(ca, sinal, ESCOPO, {(uni, r.processo) for uni, r in rs})
    ca.commit()
    return n


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(emergencia_prazo.DB))
    ap.add_argument("--gravar", action="store_true", help="persiste em achados.db (achado_detector)")
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True, timeout=30)
    try:
        if a.gravar:
            from compliance_agent.varredura_orgaos import abrir_achados
            ca = abrir_achados()
            try:
                n = gravar(con, ca)
            finally:
                ca.close()
            print("emergencia_e_prazo: gravados " + json.dumps(n, ensure_ascii=False))
        else:
            print(json.dumps({s: len(resultados(con, s, xs)) for s, xs in sinais(con).items()}, ensure_ascii=False))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
