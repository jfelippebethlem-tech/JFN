# -*- coding: utf-8 -*-
"""Bancada da perícia (E11) com AMOSTRA CONGELADA — dono 16/12/2026: «faz a bancada do codex e gemini no it-campo».

Por que congelar: a referência gravada em `laudo_fatias` só vale para a MESMA entrada (chave), e os autos mudam todo
dia (16/12: as 21 fatias do A/B do Haiku de 14/12 e as fatias dos 10 processos periciados por último já não batiam —
documento novo capturado, texto refeito). Aqui a entrada de cada fatia (sistema, instruções, documentos, Preparo) é
montada UMA vez e guardada; todo juiz — Claude de referência, Claude de novo (ruído), Codex, Gemini — lê exatamente
os mesmos bytes. Nada é gravado no PG.

    python -m tools.bancada_externa congelar --n 24          # metade de processos com laudo grave (grau 2)
    python -m tools.bancada_externa rodar --juiz codex       # codex | gemini | claude:<modelo>[#tiragem]
    python -m tools.bancada_externa relatorio [--ref claude:claude-sonnet-5-5]

Critério (dono 29/11 e 11/12): graus iguais ≥ 95% e ZERO grave perdido contra a referência, dentro do ruído de duas
tiragens do próprio Claude. Juiz Claude respeita a trava da assinatura (devolve None ⇒ para).
"""
from __future__ import annotations

import argparse
import os
import pickle
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
PASTA = Path(os.environ.get("JFN_BANCADA_PASTA") or RAIZ / "data" / "bancada_externa")
ENV = {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}   # o que o braço `haiku` usou


def _amostra() -> list[dict]:
    arq = PASTA / "amostra.pkl"
    return pickle.loads(arq.read_bytes()) if arq.exists() else []


def _resultados() -> dict:
    arq = PASTA / "resultados.pkl"
    return pickle.loads(arq.read_bytes()) if arq.exists() else {}


def _gravar_resultado(juiz: str, chave: str, valor: dict) -> None:
    """Relê o disco antes de gravar: dois juízes rodam ao mesmo tempo (codex e gemini) no mesmo arquivo."""
    arq = PASTA / "resultados.pkl"
    d = _resultados()
    d.setdefault(juiz, {})[chave] = valor
    tmp = arq.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(d))
    tmp.replace(arq)


def _processos(n_proc: int) -> list[str]:
    """Os periciados por último, metade com laudo vigente grave (grau_global 2): a bancada sem grave engana
    (29/11: Codex 11/13 sem graves, 1/8 nos graves)."""
    from compliance_agent.aplicacao.estagios import periciar as P
    pg = P.conectar(None, None)
    try:
        sql = ("SELECT f.processo FROM laudo_fatias f JOIN laudos_v2 l ON l.processo = f.processo AND l.vigente "
               "WHERE l.grau_global {} 2 GROUP BY f.processo ORDER BY max(f.em) DESC LIMIT %s")
        graves = [r[0] for r in pg.execute(sql.format("="), (n_proc,))]
        outros = [r[0] for r in pg.execute(sql.format("<"), (n_proc,))]
    finally:
        pg.close()
    meio = n_proc // 2
    return graves[:meio] + outros[:n_proc - len(graves[:meio])]


def congelar(n: int, por_processo: int = 3) -> int:
    from tools.ab_pericia_bracos import _entrada
    from compliance_agent.aplicacao.estagios import periciar as P
    os.environ.update(ENV)
    PASTA.mkdir(parents=True, exist_ok=True)
    itens = _amostra()
    ja = {i["chave"] for i in itens}
    for proc in _processos(max(2, -(-n // por_processo) + 2)):
        if len(itens) >= n:
            break
        p, extra, modelo = _entrada(P, proc)
        if not p.fatias:
            continue
        passo = max(1, len(p.fatias) // por_processo)
        for f in p.fatias[::passo][:por_processo]:
            if f.chave in ja or len(itens) >= n:
                continue
            sis, instr = P.montar_prompt(p, f, **extra)
            itens.append({"processo": proc, "idx": f.idx, "chave": f.chave, "modelo_producao": modelo,
                          "sis": sis, "instr": instr, "p": p, "f": f, "ob_paga": extra["ob_paga"]})
        (PASTA / "amostra.pkl").write_bytes(pickle.dumps(itens))
        print(f"{proc}: {len(p.fatias)} fatia(s); amostra {len(itens)}", flush=True)
    return 0


def _juiz(nome: str):
    from compliance_agent.aplicacao.estagios import periciar as P
    if nome.startswith("claude:"):
        return P.juiz_assinatura(None, nome.split(":", 1)[1].split("#")[0])
    from tools.ab_pericia_bracos import juiz_externo
    return juiz_externo(P, nome)


def rodar(juiz: str, lote: int) -> int:
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import periciar as P
    from tools.ab_pericia_bracos import resumo
    os.environ.update(ENV)
    julgar, feitos = _juiz(juiz), 0
    for it in _amostra():
        if feitos >= lote:
            break
        if it["chave"] in _resultados().get(juiz, {}):
            continue
        ini = time.monotonic()
        r = julgar(it["sis"], it["instr"], it["f"].documentos)
        if r is None or not (r.texto or "").strip():
            # 16/12/2026: o Gemini Plus bateu o limite («Limite atingido») e as 11 respostas vazias viraram «inválidas»
            # — resposta vazia é juiz fora do ar, nunca veredito: para sem gravar
            print("parado: o juiz não respondeu (trava da assinatura, limite do plano ou fora do ar)")
            break
        novo = resumo(P.interpretar(r.texto, it["p"], it["f"], ob_paga=it["ob_paga"]))
        _gravar_resultado(juiz, it["chave"], {"resumo": novo, "motor": r.motor, "bruto": r.texto or "",
                                              "segundos": round(time.monotonic() - ini, 1)})
        feitos += 1
        print(f"{it['processo']} fatia {it['idx']}: {'INVÁLIDA' if novo is None else novo['graus']} "
              f"({time.monotonic() - ini:.0f}s)", flush=True)
    return 0


def relatorio(ref: str) -> int:
    from tools.ab_pericia_bracos import comparar
    res, am = _resultados(), _amostra()
    base = res.get(ref, {})
    print(f"amostra {len(am)} fatia(s) de {len({i['processo'] for i in am})} processo(s); referência {ref}: "
          f"{len(base)} julgada(s)")
    for juiz, por in sorted(res.items()):
        if juiz == ref:
            continue
        soma = {"pares": 0, "iguais": 0, "graves": 0, "perdidos": 0}
        inval, n, ach = 0, 0, [0, 0]
        for ch, v in por.items():
            b = base.get(ch, {}).get("resumo")
            if b is None:
                continue
            if v["resumo"] is None:
                inval += 1
                continue
            n += 1
            for k, x in comparar(b, v["resumo"]).items():
                soma[k] += x
            ach[0] += b["achados"]
            ach[1] += v["resumo"]["achados"]
        g = 100 * soma["iguais"] / soma["pares"] if soma["pares"] else 0
        print(f"== {juiz}: {n} fatia(s) comparável(is), {inval} inválida(s) · graus iguais {soma['iguais']}/"
              f"{soma['pares']} ({g:.0f}%) · |Δ|≥2 {soma['graves']} · graves PERDIDOS {soma['perdidos']} · "
              f"achados {ach[1]} × ref {ach[0]}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("congelar")
    c.add_argument("--n", type=int, default=24)
    r = sp.add_parser("rodar")
    r.add_argument("--juiz", required=True)
    r.add_argument("--lote", type=int, default=100)
    t = sp.add_parser("relatorio")
    t.add_argument("--ref", default="claude:claude-sonnet-5-5")
    a = ap.parse_args(argv)
    if a.cmd == "congelar":
        return congelar(a.n)
    if a.cmd == "rodar":
        return rodar(a.juiz, a.lote)
    return relatorio(a.ref)


if __name__ == "__main__":
    sys.exit(main())
