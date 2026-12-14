# -*- coding: utf-8 -*-
"""A/B da perícia (E11) por PROCESSO — para cortes que mudam a própria divisão em fatias (13/12/2026: fatia maior).

O `ab_pericia_bracos` compara fatia com fatia de MESMA entrada; quando o braço muda o fatiamento, não há par. Aqui a
unidade é o processo: o laudo agregado (`periciar.agregar`) de cada braço, eixo a eixo.

BASE = braço `ruido`: as MESMAS fatias de 22k julgadas de novo agora, com a configuração vigente (13/12: laudos
inteiros julgados depois de todos os interruptores ligarem eram só 1–3 — a produção ficou retida). Quando as fatias
de 22k já estão gravadas depois de `CORTE_CONFIG` (`ref`, de graça), a diferença `ruido` × `ref` é a régua de quanto
duas leituras do mesmo processo divergem. Processo com documento reaproveitado de outro processo fica fora.

    python -m tools.ab_pericia_processo selecionar --n 8 [--min-fatias 8 --max-fatias 30]
    python -m tools.ab_pericia_processo rodar --braco maior [--lote 4]     # GASTA a assinatura (respeita a trava)
    python -m tools.ab_pericia_processo relatorio

Critério (o mesmo do A/B por fatia, dono 29/11 e 11/12): graus iguais ≥ 95% (eixo a eixo), ZERO grave perdido
(|Δgrau| ≥ 2 para baixo), achados ≥ ruído − max(1, 10%), peso menor que o da referência. Nada é gravado no PG.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
ESTADO = Path(os.environ.get("JFN_AB_ESTADO") or RAIZ / "data" / "ab_pericia_processo.json")
CORTE_CONFIG = "2026-12-12 23:00+00"          # interruptores da perícia vigentes ligados até 12/12 22:50 UTC
# `maior2` = fatia de 60k com o teto de fatos proporcional (13/12: `maior` perdeu 29% dos achados com 6k de fatos)
BRACOS = {"maior": {"JFN_PERICIA_FATIA_MAIOR": "1"}, "maior2": {"JFN_PERICIA_FATIA_MAIOR": "1"},
          "ruido": {"JFN_PERICIA_FATIA_MAIOR": "0"}}
DECIDIDOS = ("conforme", "desconforme", "nao_se_aplica")


def _ler() -> dict:
    try:
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"itens": []}


def _gravar(d: dict) -> None:
    ESTADO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def resumo(eixos: dict) -> dict:
    """O que se compara do laudo agregado: grau por eixo, achados (e os de grau ≥ 2), pontos decididos, lacunas."""
    ach = [a for e in eixos.values() for a in e.get("achados") or []]
    return {"graus": {n: e.get("grau") for n, e in eixos.items()},
            "achados": len(ach), "achados_g2": sum((a.get("grau") or 0) >= 2 for a in ach),
            "pontos": sum(v in DECIDIDOS for e in eixos.values() for v in (e.get("pontos") or {}).values()),
            "lacunas": sum(len(e.get("lacunas") or []) + len(e.get("diligencias") or []) for e in eixos.values())}


def comparar(ref: dict, novo: dict) -> dict:
    pares = [(ref["graus"].get(n) or 0, g or 0) for n, g in novo["graus"].items() if n in ref["graus"]]
    return {"pares": len(pares), "iguais": sum(a == b for a, b in pares),
            "perdidos": sum(a - b >= 2 for a, b in pares), "ganhos": sum(b - a >= 2 for a, b in pares)}


def _com_env(env: dict):
    antes = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    return antes


def _restaurar(antes: dict) -> None:
    for k, v in antes.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def selecionar(n: int, min_fatias: int, max_fatias: int) -> int:
    from tools.ab_pericia_bracos import _entrada
    from compliance_agent.aplicacao.estagios import periciar as P
    pg = P.conectar(None, None)
    d = _ler()
    ja = {i["processo"] for i in d["itens"]}
    antes = _com_env(BRACOS["ruido"])
    try:
        cands = [r[0] for r in pg.execute(
            "SELECT processo FROM laudos_v2 WHERE vigente AND criado_em > %s AND laudo->>'modelo' LIKE %s "
            "AND (laudo->'cobertura'->>'fatias')::int BETWEEN %s AND %s "
            "AND coalesce(jsonb_array_length(laudo->'cobertura'->'docs_reaproveitados'), 0) = 0 "
            "ORDER BY random()", ("2026-11-24", "claude-sonnet%", min_fatias, max_fatias))]
        for proc in cands:
            if sum(1 for i in d["itens"] if i["processo"] not in ja) >= n:
                break
            if proc in ja:
                continue
            p, extra, modelo = _entrada(P, proc)
            if p.reusos or p.fora_da_porta or not p.fatias:
                continue
            contribs = []
            for f in p.fatias:
                r = pg.execute("SELECT resposta, motor FROM laudo_fatias WHERE chave = %s AND em > %s",
                               (f.chave, CORTE_CONFIG)).fetchone()
                if r is None:
                    break
                contribs.append(r[0])
            ref = (resumo(P.agregar(p, [c for c in contribs if isinstance(c, dict)], cnpj_resolvido=True))
                   if len(contribs) == len(p.fatias) else None)
            d["itens"].append({"processo": proc, "modelo": modelo, "fatias_ref": len(p.fatias),
                               "chars": p.cobertura.get("chars_enviados"), "ref": ref, "bracos": {}})
            _gravar(d)
            print(f"{proc}: {len(p.fatias)} fatia(s), ref gravada {'sim' if ref else 'não'}")
    finally:
        _restaurar(antes)
        pg.close()
    print(f"{len(d['itens'])} processo(s) na amostra")
    return 0


def rodar(braco: str, lote: int) -> int:
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from tools.ab_pericia_bracos import _entrada, _tokens_desde, peso
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_motor as M
    os.environ.setdefault(M.ENV_ESCOPO, M.ESCOPO_AB)     # a trava de ritmo cede só com a autorização do dono em data/
    d = _ler()
    feitos = 0
    antes = _com_env(BRACOS[braco])
    try:
        for it in d["itens"]:
            if feitos >= lote:
                break
            if braco in it["bracos"]:
                continue
            p, extra, _m = _entrada(P, it["processo"])
            contribs, invalidas, tokens = [], 0, []
            ini = time.monotonic()
            for f in p.fatias:                           # o processo inteiro ou nada (parcial não se compara)
                m = M.motivo_desligado(tarefa=P.TAREFA)
                if m:
                    print(f"parado pela trava da assinatura: {m} — {it['processo']} fica para depois")
                    return relatorio()
                sis, instr = P.montar_prompt(p, f, **extra)
                pos = M._log_arq().stat().st_size if M._log_arq().exists() else 0
                r = P.juiz_assinatura(None, it["modelo"].split("@")[0])(sis, instr, f.documentos)
                if r is None:
                    print(f"sem cota (juiz devolveu None) — {it['processo']} fica para depois")
                    return relatorio()
                tokens += _tokens_desde(pos)
                c = P.interpretar(r.texto, p, f, ob_paga=extra["ob_paga"])
                if c is None:
                    invalidas += 1
                else:
                    contribs.append(c)
            novo = resumo(P.agregar(p, contribs, cnpj_resolvido=True))
            it["bracos"][braco] = {**novo, "fatias": len(p.fatias),
                                   "invalidas": invalidas, "tokens": tokens, "peso": peso(tokens),
                                   "segundos": round(time.monotonic() - ini, 1)}
            feitos += 1
            _gravar(d)
            b = it["bracos"][braco]
            print(f"{it['processo']}: {braco} {b['fatias']} fatia(s) · achados {b['achados']} · graus {b['graus']} · "
                  f"peso {b['peso']}")
    finally:
        _restaurar(antes)
    return relatorio()


def _somar(pares: list[tuple[dict, dict]]) -> dict:
    """(base, braço) por processo → totais e concordância eixo a eixo."""
    t = {k: 0 for k in ("pares", "iguais", "perdidos", "ganhos", "achados", "achados_g2", "pontos", "lacunas",
                        "b_achados", "b_achados_g2", "b_pontos", "b_lacunas")}
    for base, b in pares:
        for k, v in comparar(base, b).items():
            t[k] += v
        for k in ("achados", "achados_g2", "pontos", "lacunas"):
            t[k] += b[k]
            t["b_" + k] += base[k]
    return t


def relatorio() -> int:
    """`maior` × `ruido` (mesmo processo, ambos julgados agora) e, onde há, `ruido` × `ref` gravada (a régua)."""
    its = _ler()["itens"]
    print(f"{len(its)} processo(s) na amostra")
    for i in its:
        b = i["bracos"]
        print(f"  {i['processo']}: fatias 22k {i['fatias_ref']} · " + " · ".join(
            f"{k} {v.get('fatias')} fat./{v.get('achados')} ach./peso {v.get('peso')}" for k, v in b.items()))
    for nome, base, braco in (("maior × ruido", "ruido", "maior"), ("maior2 × ruido", "ruido", "maior2"),
                              ("ruido × ref gravada (régua)", "ref", "ruido")):
        pares = [((i["ref"] if base == "ref" else i["bracos"][base]), i["bracos"][braco]) for i in its
                 if braco in i["bracos"] and (i["ref"] if base == "ref" else i["bracos"].get(base))]
        if not pares:
            continue
        t = _somar(pares)
        print(f"== {nome}: {len(pares)} processo(s)")
        print(f"   graus iguais {t['iguais']}/{t['pares']} · graves perdidos {t['perdidos']} · ganhos {t['ganhos']}")
        print(f"   achados {t['achados']} × {t['b_achados']} · grau≥2 {t['achados_g2']} × {t['b_achados_g2']} · "
              f"pontos decididos {t['pontos']} × {t['b_pontos']} · lacunas+diligências {t['lacunas']} × {t['b_lacunas']}")
    for braco in ("maior", "maior2"):
        xs = [i for i in its if braco in i["bracos"] and "ruido" in i["bracos"]]
        if xs:
            pm, pr = (sum(i["bracos"][k]["peso"] for i in xs) for k in (braco, "ruido"))
            fm, fr = (sum(i["bracos"][k]["fatias"] for i in xs) for k in (braco, "ruido"))
            print(f"== custo {braco}: fatias {fm} × {fr} · peso {pm:.3f} × {pr:.3f} "
                  f"({100 * (pm / pr - 1) if pr else 0:+.1f}%)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selecionar")
    s.add_argument("--n", type=int, default=8)
    s.add_argument("--min-fatias", type=int, default=8)
    s.add_argument("--max-fatias", type=int, default=30)
    r = sub.add_parser("rodar")
    r.add_argument("--braco", required=True, choices=sorted(BRACOS))
    r.add_argument("--lote", type=int, default=4)
    sub.add_parser("relatorio")
    a = ap.parse_args(argv)
    if a.cmd == "selecionar":
        return selecionar(a.n, a.min_fatias, a.max_fatias)
    if a.cmd == "rodar":
        return rodar(a.braco, a.lote)
    return relatorio()


if __name__ == "__main__":
    raise SystemExit(main())
