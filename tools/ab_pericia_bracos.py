# -*- coding: utf-8 -*-
"""A/B por BRAÇO da perícia (E11), fatia a fatia — obrigatório antes de ligar qualquer corte de cota (plano 12/12/2026).

REFERÊNCIA DE GRAÇA: a resposta já gravada da MESMA fatia em `<esquema>.laudo_fatias` (mesma `chave` = mesma entrada:
documentos, fatos, eixos, versão). Só o braço novo gasta a assinatura. Braço `ruido` = o mesmo modelo de novo: é a
régua de quanto duas leituras iguais divergem.

    python -m tools.ab_pericia_bracos selecionar --processo 080001/040636/2026 [--idx 39,247] [--n 12] [--so-volumoso]
    python -m tools.ab_pericia_bracos rodar --braco sonnet --lote 12      # GASTA a assinatura (respeita a trava)
    python -m tools.ab_pericia_bracos relatorio [--detalhe]

Critério (dono 29/11 e 11/12): graus iguais ≥ 95%, ZERO grave perdido (|Δgrau| ≥ 2), achados e prosa ≥ referência.
Estado em `data/ab_pericia_bracos.json`. Nada é gravado no PG.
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
ESTADO = Path(os.environ.get("JFN_AB_ESTADO") or RAIZ / "data" / "ab_pericia_bracos.json")   # uma amostra por arquivo
SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"
# braço → o que muda. `modelo` troca o juiz; `env` liga um interruptor do motor/da perícia só durante a chamada.
BRACOS = {
    "ruido": {},
    "sem_espacado": {"env": {"JFN_PERICIA_SEM_LETRA_ESPACADA": "1"}},
    "lacunas_enxutas": {"env": {"JFN_PERICIA_LACUNAS_ENXUTAS": "1"}},
    "ruido2": {},                                  # 2ª tiragem do mesmo modelo: a largura do ruído entre leituras
    "marca_curta2": {"env": {"JFN_PROMPT_MARCA_CURTA": "pericia_integral"}},
    "sonnet": {"modelo": SONNET},
    "esforco_medium": {"env": {"JFN_CLAUDE_ESFORCO": "pericia_integral=medium"}},
    "esforco_low": {"env": {"JFN_CLAUDE_ESFORCO": "pericia_integral=low"}},
    "indice": {"env": {"JFN_PERICIA_INDICE": "1"}},
    "marca_curta": {"env": {"JFN_PROMPT_MARCA_CURTA": "pericia_integral"}},
    "sem_rodape": {"env": {"JFN_PERICIA_SEM_RODAPE": "1"}},
}


def _ler() -> dict:
    try:
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"itens": []}


def _gravar(d: dict) -> None:
    ESTADO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def resumo(contrib: dict | None) -> dict | None:
    """O que se compara de uma contribuição de fatia (`periciar.interpretar`): graus, pontos decididos, achados, prosa."""
    if not isinstance(contrib, dict):
        return None
    eixos = {n: e for n, e in contrib.items() if isinstance(e, dict)}
    achados = [a for e in eixos.values() for a in (e.get("achados") or [])]
    return {"graus": {n: e.get("grau") for n, e in eixos.items()},
            "pontos": sum(1 for e in eixos.values() for v in (e.get("pontos") or {}).values()
                          if v not in ("indeterminado", "nao_se_aplica", None)),
            "achados": len(achados),
            "prosa": sum(len(str(a.get("descricao") or "")) for a in achados),
            "lacunas": sum(len(e.get("lacunas") or []) for e in eixos.values()),
            "diligencias": sum(len(e.get("diligencias") or []) for e in eixos.values()),
            "descricoes": [str(a.get("descricao") or "")[:300] for a in achados],
            "lacunas_txt": [str(x)[:200] for e in eixos.values() for x in (e.get("lacunas") or [])],
            "diligencias_txt": [str(x)[:200] for e in eixos.values() for x in (e.get("diligencias") or [])]}


def comparar(ref: dict, novo: dict) -> dict:
    """Graus por eixo (sem achado = 0), iguais e GRAVES (|Δ| ≥ 2 — 🔴×⚪)."""
    pares = [(ref["graus"].get(n) or 0, g or 0) for n, g in novo["graus"].items() if n in ref["graus"]]   # None = sem achado
    return {"pares": len(pares), "iguais": sum(a == b for a, b in pares), "graves": sum(abs(a - b) >= 2 for a, b in pares),
            "perdidos": sum(a - b >= 2 for a, b in pares)}


def _entrada(P, processo: str):
    """A MESMA montagem do handler do E11 (`periciar._handler`), sem gravar nada."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import pericia_ficha as PF
    from compliance_agent.aplicacao.estagios import pericia_funil as FUNIL
    fonte = E8.abrir_fonte(os.environ.get(E8.ENV_FONTE))
    try:
        ob, ficha = P.ob_paga_siafe(processo, fonte), PF.ficha(fonte, processo)
        modelo = P.modelo_da_triagem(processo, fonte)
        datas_ob, obs_valores = FUNIL.datas_ob_siafe(processo, fonte), FUNIL.valores_ob_siafe(processo, fonte)
        ob_por_credor = FUNIL.ob_por_credor_siafe(processo, fonte)
    finally:
        fonte.close()
    fatos = P.fatos_pg(processo, None)
    regras = FUNIL.regras_processo(fatos, ob_paga=ob, datas_ob=datas_ob, obs_valores=obs_valores,
                                   ob_por_credor=ob_por_credor, cnpj=None,
                                   contratos_siga=(ficha.get("vigencia") or {}).get("contratos"))
    cap = E8._conectar_captura({})
    try:
        p = P.preparar(processo, fatos, con_cap=cap, textos_lidos={}, origem=P.origem_da_ficha(ficha))
    finally:
        cap.close()
    return p, {"ob_paga": ob, "ficha": ficha, "regras": regras, "sinais": PF.sinais_e10(processo),
               "cerebro": P.contexto_cerebro(processo)}, modelo


def selecionar(processo: str, idx: list[int], n: int, so_volumoso: bool) -> int:
    from compliance_agent.aplicacao.estagios import periciar as P
    p, _extra, modelo = _entrada(P, processo)
    pg = P.conectar(None, None)
    d = _ler()
    ja = {(i["processo"], i["chave"]) for i in d["itens"]}
    novos = 0
    try:
        for f in p.fatias:
            if novos >= n and f.idx not in idx:
                continue
            if idx and f.idx not in idx and novos >= n - len(idx):
                continue
            salvo = P.fatia_salva(pg, f.chave)
            if salvo is None or (processo, f.chave) in ja or (so_volumoso and not P.fatia_so_volumoso(p, f)):
                continue                      # sem referência gravada com a MESMA entrada: não é comparável
            motor = pg.execute("SELECT motor FROM laudo_fatias WHERE chave = %s", (f.chave,)).fetchone()[0]
            d["itens"].append({"processo": processo, "idx": f.idx, "chave": f.chave, "modelo_triagem": modelo,
                               "motor_ref": motor, "volumoso": P.fatia_so_volumoso(p, f), "ref": resumo(salvo),
                               "bracos": {}})
            novos += 1
    finally:
        pg.close()
    _gravar(d)
    print(f"{processo}: {len(p.fatias)} fatia(s) remontada(s), {novos} selecionada(s) com referência gravada")
    return 0


def _tokens_desde(pos: int) -> list[dict]:
    from tools.ab_pericia_funil import _tokens_desde as t
    return t(pos)


def peso(tokens: list[dict]) -> float:
    from tools.gasto_assinatura import PESO
    total = 0.0
    for t in tokens:
        ent, sai, grava, rele = PESO["opus" if "opus" in t["modelo"] else "sonnet" if "sonnet" in t["modelo"] else "haiku"]
        total += (t["in"] * ent + t["cw"] * grava + t["cr"] * rele + t["out"] * sai) / 1e6
    return round(total, 4)


def rodar(braco: str, lote: int) -> int:
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_motor as M
    cfg = BRACOS[braco]
    d = _ler()
    feitos, cache = 0, {}
    antes = {k: os.environ.get(k) for k in cfg.get("env", {})}
    os.environ.update(cfg.get("env", {}))
    try:
        for it in d["itens"]:
            if feitos >= lote:
                break
            if braco in it["bracos"]:
                continue
            m = M.motivo_desligado(tarefa=P.TAREFA)
            if m:
                print(f"parado pela trava da assinatura: {m}")
                break
            if it["processo"] not in cache:
                cache = {it["processo"]: _entrada(P, it["processo"])}        # um processo por vez na memória
            p, extra, _modelo = cache[it["processo"]]
            f = next((x for x in p.fatias if x.chave == it["chave"]), None)
            if f is None:
                it["bracos"][braco] = {"erro": "fatia mudou desde a seleção (entrada diferente)"}
                continue
            modelo = cfg.get("modelo") or it["motor_ref"].split("@")[0]
            sis, instr = P.montar_prompt(p, f, **extra)
            pos = M._log_arq().stat().st_size if M._log_arq().exists() else 0
            ini = time.monotonic()
            r = P.juiz_assinatura(None, modelo)(sis, instr, f.documentos)
            if r is None:
                print("sem cota (juiz devolveu None)")
                break
            novo = resumo(P.interpretar(r.texto, p, f, ob_paga=extra["ob_paga"]))
            tokens = _tokens_desde(pos)
            it["bracos"][braco] = ({"erro": "resposta inválida", "tokens": tokens} if novo is None else
                                   {**novo, "motor": r.motor, "segundos": round(time.monotonic() - ini, 1),
                                    "tokens": tokens, "peso": peso(tokens), **comparar(it["ref"], novo)})
            feitos += 1
            _gravar(d)
            b = it["bracos"][braco]
            print(f"{it['processo']} fatia {it['idx']}: ref {it['ref']['achados']} achado(s) × {braco} "
                  f"{b.get('achados')} · graus iguais {b.get('iguais')}/{b.get('pares')} · peso {b.get('peso')}")
    finally:
        for k, v in antes.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return relatorio(False)


def relatorio(detalhe: bool) -> int:
    d = _ler()
    print(f"{len(d['itens'])} fatia(s) selecionada(s)")
    for braco in BRACOS:
        its = [(i, i["bracos"][braco]) for i in d["itens"] if braco in i["bracos"] and "erro" not in i["bracos"][braco]]
        erros = sum(1 for i in d["itens"] if "erro" in i["bracos"].get(braco, {}))
        if not its and not erros:
            continue
        pares, iguais = sum(b["pares"] for _, b in its), sum(b["iguais"] for _, b in its)
        print(f"\n== {braco}: {len(its)} fatia(s), {erros} erro(s)")
        print(f"   graus iguais {iguais}/{pares} ({100 * iguais / pares:.0f}%)" if pares else "   sem grau comparável",
              f"· graves {sum(b['graves'] for _, b in its)} · graves PERDIDOS {sum(b['perdidos'] for _, b in its)}")
        for campo in ("achados", "pontos", "prosa", "lacunas", "diligencias"):
            print(f"   {campo}: ref {sum(i['ref'].get(campo, 0) for i, _ in its)} × braço "
                  f"{sum(b.get(campo, 0) for _, b in its)}")
        sai = [sum(t["out"] for t in b["tokens"]) for _, b in its]
        print(f"   tokens de saída do braço: {sum(sai)} ({sum(sai) // max(len(sai), 1)}/fatia)")
        print(f"   peso do braço: {sum(b['peso'] for _, b in its):.3f}")
        if detalhe:
            for i, b in its:
                print(f"   -- {i['processo']} fatia {i['idx']} ({i['motor_ref']} → {b['motor']})")
                for rot, lista in (("ref", i["ref"]["descricoes"]), (braco, b["descricoes"])):
                    for t in lista:
                        print(f"      [{rot}] {t}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selecionar")
    s.add_argument("--processo", required=True)
    s.add_argument("--idx", default="")
    s.add_argument("--n", type=int, default=12)
    s.add_argument("--so-volumoso", action="store_true")
    r = sub.add_parser("rodar")
    r.add_argument("--braco", required=True, choices=sorted(BRACOS))
    r.add_argument("--lote", type=int, default=12)
    t = sub.add_parser("relatorio")
    t.add_argument("--detalhe", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "selecionar":
        return selecionar(a.processo, [int(x) for x in a.idx.split(",") if x.strip()], a.n, a.so_volumoso)
    if a.cmd == "rodar":
        return rodar(a.braco, a.lote)
    return relatorio(a.detalhe)


if __name__ == "__main__":
    sys.exit(main())
