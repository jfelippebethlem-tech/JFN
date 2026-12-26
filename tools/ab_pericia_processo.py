# -*- coding: utf-8 -*-
"""A/B da perícia pelo LAUDO INTEIRO (26/12/2026) — para mudança que mexe na divisão das partes ou tira pergunta delas.

O `ab_pericia_bracos` compara parte com parte; aqui a parte do braço novo pode não existir no atual. Cada braço lê o
processo todo na ordem da produção (Sonnet, com a régua e os avisos de lacuna esgotada) e compara o laudo.

    python -m tools.ab_pericia_processo amostra --processos a,b,c [--partes 24]   # sem IA: monta e mede
    python -m tools.ab_pericia_processo rodar --braco atual                       # só diz o que faria
    python -m tools.ab_pericia_processo rodar --braco atual --gastar --max-chamadas 96   # GASTA a assinatura
    python -m tools.ab_pericia_processo relatorio

`--partes N` sorteia N partes soltas: o 1º passo da proposta 2, só para medir a saída (sem a chamada do fim).
Nada é gravado no banco. Fora da comparação: a releitura do Opus (conta-se só quantas partes subiriam).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
ESTADO = Path(os.environ.get("JFN_AB_ESTADO") or RAIZ / "data" / "ab_pericia_processo.json")
_CONF_FIM = {"conferencias": "parte"}
_CHEIAS = {"env": {"JFN_PERICIA_PARTES_CHEIAS": "1"}}
BRACOS = {"atual": {}, "atual2": {}, "conf_fim": _CONF_FIM, "conf_fim2": _CONF_FIM, "cheias": _CHEIAS, "cheias2": _CHEIAS}
# as que comparam peças de partes diferentes: vigência, porte, líquido × atestado, ordem dos atos, lastro do empenho
DO_PROCESSO = (1, 2, 3, 7, 10)
TETO_FATOS_FIM, TETO_ACHADOS_FIM = 24_000, 8_000
_TIPOS_FIM = ("ob", "nf", "ne", "contrato", "aditivo", "ressalva", "valor")


def regua(texto: str, quais: str) -> str:
    """`parte` = a régua sem as conferências do processo; `processo` = só elas, com a severidade."""
    fica = []
    for ln in texto.splitlines():
        m = re.match(r"(\d+)\. ", ln)
        if m and (int(m[1]) in DO_PROCESSO) != (quais == "processo"):
            continue
        fica.append(ln.replace("(faça as seis antes", "(faça todas antes"))
    return "\n".join(fica)


def _cortar(linhas: list[str], teto: int) -> str:
    out, total = [], 0
    for i, ln in enumerate(linhas):
        if total + len(ln) + 1 > teto:
            return "\n".join(out + [f"(e mais {len(linhas) - i} que não couberam)"])
        out.append(ln)
        total += len(ln) + 1
    return "\n".join(out)


def fatia_do_fim(P, p, fatos: list[dict], contribs: list[dict]):
    """A chamada única do fim: linha do tempo, fatos verificados e o que as partes já acharam. Nenhum documento."""
    from compliance_agent.adaptadores.llm import prompt_seguro as PS
    vistos, unicos = set(), []
    for f in fatos:
        k = (f.get("tipo"), f.get("valor"), f.get("citacao"))
        if f.get("tipo") != "data" and k not in vistos:
            vistos.add(k)
            unicos.append(f)
    unicos.sort(key=lambda f: _TIPOS_FIM.index(f["tipo"]) if f["tipo"] in _TIPOS_FIM else len(_TIPOS_FIM))
    achados = [f"- grau {a.get('grau')} {a.get('ponto')} [{a.get('doc_id')}] {str(a.get('descricao') or '')[:200]}"
               for c in contribs for e in c.values() if isinstance(e, dict) for a in e.get("achados") or []]
    blocos = [(P.DOC_LINHA, "\n".join(P.linha_enviada(fatos)[0])),
              (P.DOC_FATOS, "FATOS VERIFICADOS do processo inteiro:\n" + _cortar(
                  [f"- [{f.get('doc_id')}] {f['tipo']}: {f.get('valor') or ''} — {f.get('descricao') or ''} «{f.get('citacao')}»"
                   for f in unicos], TETO_FATOS_FIM)),
              ("achados_das_partes", "ACHADOS JÁ FEITOS nas partes:\n" + _cortar(achados, TETO_ACHADOS_FIM))]
    mapa: dict = {}
    docs = []
    for nome, texto in blocos:
        texto, mapa = P._mascarar_fatos(p.processo, texto, mapa)
        docs.append(PS.Documento(documento_id=nome, texto=texto, origem="metadados"))
    return P.Fatia(idx=len(p.fatias), chave="fim", mapa=mapa, documentos=docs, doc_ids=[], fatos_fora=0)


NOTA_FIM = ("\n\nCONFERÊNCIA DO PROCESSO INTEIRO: as partes já foram lidas. Aqui vão a linha do tempo, os fatos verificados "
            "de todas elas e os achados já feitos. Faça só as conferências abaixo, não repita achado já feito e cite sempre "
            "o documento de origem (o código entre colchetes) com a citação literal do fato. Eixo sem achado novo: grau 0.\n")


def _ler() -> dict:
    return json.loads(ESTADO.read_text(encoding="utf-8")) if ESTADO.exists() else {"itens": []}


def _gravar(d: dict) -> None:
    ESTADO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _com_env(cfg: dict, fn):
    env = cfg.get("env", {})
    antes = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        return fn()
    finally:
        for k, v in antes.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def env_de_producao() -> dict[str, str]:
    """Os interruptores da perícia como estão no banco: valem para todos os braços e ficam gravados na amostra (se a
    produção mudar no meio, os braços continuam comparáveis). API paga nunca: SO_API vazio («0» seria lido como autorização)."""
    from compliance_agent.fluxo import fila, interruptores as I
    con = fila.conectar()
    try:
        ls = I.linhas(con)
    finally:
        con.close()
    env = {c.env: I.resolver(k, "", ls, {})[0] or "0" for k, c in I.CHAVES.items() if c.env.startswith("JFN_PERICIA_")}
    return {**env, "JFN_PERICIA_SO_API": "", "JFN_PERICIA_API_LOTE": "0"}


def amostra(processos: list[str], n_partes: int, semente: int) -> int:
    from compliance_agent.aplicacao.estagios import periciar as P
    from tools import ab_pericia_bracos as AB
    d = _ler()
    if d["itens"]:
        print(f"{ESTADO} já tem amostra; use outro JFN_AB_ESTADO")
        return 2
    d["env"] = env_de_producao()
    os.environ.update(d["env"])
    for proc in processos:
        p, _, _ = AB._entrada(P, proc)
        cheias = _com_env(_CHEIAS, lambda: AB._entrada(P, proc)[0])
        d["itens"].append({"processo": proc, "partes": [f.idx for f in p.fatias], "soltas": bool(n_partes),
                           "n_atual": len(p.fatias), "n_cheias": len(cheias.fatias), "bracos": {}})
        print(f"{proc}: {len(p.fatias)} parte(s) hoje, {len(cheias.fatias)} completando", flush=True)
    if n_partes:
        todas = [(i, x) for i, it in enumerate(d["itens"]) for x in it["partes"]]
        sorte = random.Random(semente).sample(todas, min(n_partes, len(todas)))
        for i, it in enumerate(d["itens"]):
            it["partes"] = sorted(x for j, x in sorte if j == i)
        d["itens"] = [it for it in d["itens"] if it["partes"]]
    d["semente"] = semente
    _gravar(d)
    print(f"gravada em {ESTADO}")
    return 0


def ler_processo(P, it: dict, cfg: dict, p, extra: dict, fatos: list[dict], juiz, texto_regua: str, salvas=()) -> dict | None:
    """Um braço num processo. None = o juiz parou por falta de cota: o braço não vale e recomeça do zero depois."""
    contribs, invalidas, sobem = [], [], 0
    quais = cfg.get("conferencias")
    da_parte = "\n\n" + (regua(texto_regua, quais) if quais else texto_regua)
    fatias = [f for f in p.fatias if f.idx in it["partes"]] if it["soltas"] else p.fatias
    for f in fatias:
        # partes soltas: as anteriores são as gravadas em produção, iguais nos dois braços
        antes = [c for i, c in salvas if i < f.idx] if it["soltas"] else contribs
        sis, instr = P.montar_prompt(p, f, **extra, esgotados=P.esgotados(antes), repetidos=P.pontos_repetidos(antes))
        r = juiz(sis, instr + da_parte, f.documentos)
        if r is None:
            return None
        c = P.interpretar(r.texto, p, f, ob_paga=extra["ob_paga"])
        if c is None:
            invalidas.append(f)
            continue
        sobem += bool(P.sobe_ao_revisor(c))
        P.aplicar_regra_do_tac(c)
        contribs.append(c)
    if quais and not it["soltas"]:
        f = fatia_do_fim(P, p, fatos, contribs)
        sis, instr = P.montar_prompt(p, f, **extra)
        r = juiz(sis, instr + NOTA_FIM + regua(texto_regua, "processo"), f.documentos)
        if r is None:
            return None
        c = P.interpretar(r.texto, p, f, ob_paga=extra["ob_paga"])
        if c is None:
            invalidas.append(f)
        else:
            sobem += bool(P.sobe_ao_revisor(c))
            P.aplicar_regra_do_tac(c)
            contribs.append(c)
    eixos = P.agregar(p, contribs, cnpj_resolvido=True)
    achados = [{"eixo": n, **{k: a.get(k) for k in ("grau", "ponto", "doc_id", "citacao", "descricao")}}
               for c in contribs for n, e in c.items() if isinstance(e, dict) for a in e.get("achados") or []]
    return {"grau_global": P.grau_global(eixos), "graus": {n: e.get("grau") for n, e in eixos.items()}, "achados": achados,
            "chamadas": len(contribs) + len(invalidas), "invalidas": len(invalidas), "sobem_ao_opus": sobem}


def juiz_com_teto(juiz, it: dict, braco: str, d: dict, teto: int, tokens_desde):
    """Cada resposta é gravada na hora (texto, motor e tokens) e nunca é paga duas vezes; ao chegar em `teto` chamadas
    na AMOSTRA inteira (todos os braços, todas as execuções) nada mais sai. A tentativa conta antes de sair."""
    guardadas = it.setdefault("respostas", {}).setdefault(braco, {})
    vez = iter(range(10_000))

    def julgar(sis, instr, docs):
        from types import SimpleNamespace
        k = str(next(vez))
        if k in guardadas:
            return SimpleNamespace(**{n: guardadas[k][n] for n in ("texto", "motor")})
        if d.get("chamadas", 0) >= teto:
            print(f"teto de {teto} chamada(s) atingido: nada mais é enviado")
            return None
        d["chamadas"] = d.get("chamadas", 0) + 1
        _gravar(d)
        ler = tokens_desde()
        r = juiz(sis, instr, docs)
        tokens = ler()
        if r is not None:
            guardadas[k] = {"texto": r.texto, "motor": r.motor, "tokens": tokens}
        _gravar(d)
        print(f"  chamada {d['chamadas']}/{teto} {it['processo']} {braco}[{k}]: {'sem resposta' if r is None else r.motor}, "
              f"{len(r.texto or '') if r else 0} letras, tokens {tokens}", flush=True)
        return r
    return julgar


def rodar(braco: str, gastar: bool, teto: int = 0) -> int:
    d = _ler()
    faltam = [it for it in d["itens"] if braco not in it["bracos"]]
    n = sum(len(it["partes"]) if it["soltas"] else it["n_cheias" if "cheias" in braco else "n_atual"]
            + ("conf_fim" in braco) for it in faltam)
    print(f"{braco}: {len(faltam)} processo(s), {n} chamada(s) do Sonnet")
    if not gastar or not faltam:
        return 0
    if teto <= 0:
        print("--gastar exige --max-chamadas")
        return 2
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_motor as M
    from tools import ab_pericia_bracos as AB
    os.environ.update(d["env"])
    texto_regua = P.ARQ_CALIBRAGEM.read_text(encoding="utf-8").strip()
    def tokens_desde():
        arq = M._log_arq()
        pos = arq.stat().st_size if arq.exists() else 0
        return lambda: AB._tokens_desde(pos)
    for it in faltam:
        if m := M.motivo_desligado(tarefa=P.TAREFA):
            print(f"parado pela trava da assinatura: {m}")
            return 75

        def um():
            p, extra, _ = AB._entrada(P, it["processo"])
            salvas = []
            if it["soltas"]:
                pg = P.conectar(None, None)
                try:
                    salvas = [(f.idx, c) for f in p.fatias if (c := P.fatia_salva(pg, f.chave)) is not None]
                finally:
                    pg.close()
            return ler_processo(P, it, BRACOS[braco], p, extra, P.fatos_pg(it["processo"], None),
                                juiz_com_teto(P.juiz_assinatura(None, P.MODELO_SIMPLES, so_api=False), it, braco, d, teto, tokens_desde),
                                texto_regua, salvas)
        r = _com_env(BRACOS[braco], um)
        if r is None:
            print("parou no meio: as respostas já pagas ficam guardadas e a próxima execução continua delas")
            return 75
        tokens = [t for x in it["respostas"][braco].values() for t in x["tokens"]]
        it["bracos"][braco] = {**r, "saida": sum(t["out"] for t in tokens), "peso": AB.peso(tokens)}
        _gravar(d)
        print(f"{it['processo']} {braco}: grau {r['grau_global']}, {len(r['achados'])} achado(s), saída "
              f"{it['bracos'][braco]['saida']}, peso {it['bracos'][braco]['peso']}", flush=True)
    return 0


def _mesmo(a: dict, b: dict) -> bool:
    """O mesmo fato: mesmo documento e citação que se sobrepõe."""
    x, y = (re.sub(r"\W+", " ", str(k.get("citacao") or "")).lower().strip() for k in (a, b))
    return a["doc_id"] == b["doc_id"] and bool(x and y) and (x in y or y in x)


def graves_sumidos(ref: dict, novo: dict) -> list[dict]:
    """Grau 2 da referência sem o mesmo fato com grau 2 no novo: lista para LER caso a caso, não veredito."""
    return [a for a in ref["achados"] if a["grau"] == 2
            and not any(b["grau"] == 2 and _mesmo(a, b) for b in novo["achados"])]


def relatorio() -> int:
    d = _ler()
    for novo in ("atual2", "conf_fim", "conf_fim2", "cheias", "cheias2"):
        its = [it["bracos"] for it in d["itens"] if "atual" in it["bracos"] and novo in it["bracos"]]
        if not its:
            continue
        def soma(b, f):
            return sum(f(x[b]) for x in its)
        print(f"\n== {novo} × atual, {len(its)} processo(s)")
        for nome, f in (("saída", lambda r: r["saida"]), ("peso", lambda r: r["peso"]), ("achados", lambda r: len(r["achados"])),
                        ("graves", lambda r: sum(a["grau"] == 2 for a in r["achados"])),
                        ("sobem ao Opus", lambda r: r["sobem_ao_opus"]), ("inválidas", lambda r: r["invalidas"])):
            print(f"   {nome}: {soma('atual', f):.2f} → {soma(novo, f):.2f}")
        print(f"   grau global igual: {sum(x['atual']['grau_global'] == x[novo]['grau_global'] for x in its)}/{len(its)}")
        for x in its:
            for a in graves_sumidos(x["atual"], x[novo]):
                print(f"   [ler] {a['eixo']} {a['ponto']} [{a['doc_id']}] {str(a['descricao'])[:160]}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("amostra")
    a.add_argument("--processos", required=True)
    a.add_argument("--partes", type=int, default=0)
    a.add_argument("--semente", type=int, default=26)
    r = sp.add_parser("rodar")
    r.add_argument("--braco", required=True, choices=list(BRACOS))
    r.add_argument("--gastar", action="store_true")
    r.add_argument("--max-chamadas", type=int, default=0, help="teto da amostra inteira, somando as já feitas")
    sp.add_parser("relatorio")
    x = ap.parse_args()
    if x.cmd == "amostra":
        return amostra(x.processos.split(","), x.partes, x.semente)
    return rodar(x.braco, x.gastar, x.max_chamadas) if x.cmd == "rodar" else relatorio()


if __name__ == "__main__":
    raise SystemExit(main())
