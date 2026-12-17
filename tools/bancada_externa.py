# -*- coding: utf-8 -*-
"""Bancada da perícia (E11) com AMOSTRA CONGELADA — dono 16/12/2026: «faz a bancada do codex e gemini no it-campo».

Por que congelar: a referência gravada em `laudo_fatias` só vale para a MESMA entrada (chave), e os autos mudam todo
dia (16/12: as 21 fatias do A/B do Haiku de 14/12 e as fatias dos 10 processos periciados por último já não batiam —
documento novo capturado, texto refeito). Aqui a entrada de cada fatia (sistema, instruções, documentos, Preparo) é
montada UMA vez e guardada; todo juiz — Claude de referência, Claude de novo (ruído), Codex, Gemini — lê exatamente
os mesmos bytes. Nada é gravado no PG.

    python -m tools.bancada_externa congelar --n 24          # metade de processos com laudo grave (grau 2)
    python -m tools.bancada_externa rodar --juiz codex       # codex | gemini | claude:<modelo>[#tiragem]
    python -m tools.bancada_externa rodar --juiz claude:claude-sonnet-5-5~enx   # mesmo juiz, documentos enxugados (17/12)
    python -m tools.bancada_externa relatorio [--ref claude:claude-sonnet-5-5]
    python -m tools.bancada_externa rodar --juiz claude:claude-opus-5-5@lote     # Batch API (metade do preço): a 1ª
        chamada envia, as seguintes colhem; `~low` = esforço baixo, `~enx` = documentos enxugados, `#n` = tiragem
        (17/12/2026, dono: «essa semana vc gasta tudo que tiver de api ate 19/12, otimizando as batches»)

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


def enxugar(documentos: list) -> list:
    """17/12/2026 (ideias 1/3/5 da cota, doc `cota-15-ideias-2026-12-16` §6): linha de 15+ caracteres que REPETE — no
    mesmo documento ou em outro da fatia (o 32% medido em 16/12 era ENTRE documentos) — vira marcador — a repetição continua visível (OB em dobro segue
    aparente), só o texto não vai de novo — e espaço/quebra em excesso some. Fatos e linha do processo ficam intactos.
    Só para o braço `~enx` da bancada; a comparação usa o original, então citação que não casa vira achado perdido."""
    import re
    from dataclasses import replace
    from compliance_agent.aplicacao.estagios import periciar as P
    saida, vistas = [], {}          # vistas: linha → (documento, nº) — vale ENTRE os documentos da fatia (rodapé do SEI)
    for d in documentos:
        if d.documento_id in (P.DOC_FATOS, P.DOC_LINHA):
            saida.append(d)
            continue
        linhas = []
        for n, ln in enumerate(re.sub(r"\n{3,}", "\n\n", d.texto).split("\n"), 1):
            ln = re.sub(r"[ \t]{2,}", " ", ln)
            chave = ln.strip()
            marca = None
            if len(chave) >= 15 and chave in vistas:
                doc, num = vistas[chave]
                marca = (f"[↑ repete a linha {num}]" if doc == d.documento_id
                         else f"[↑ igual à linha {num} do documento {doc}]")
            if marca and len(marca) < len(ln):          # marcador maior que a linha não economiza nada
                linhas.append(marca)
            else:
                vistas.setdefault(chave, (d.documento_id, n))
                linhas.append(ln)
        t = "\n".join(linhas)
        saida.append(d if t == d.texto else replace(d, texto=t, paginas=None))
    return saida


# 17/12/2026 (ideia nova da cota): nomes de chave eram 14,6% da saída do Sonnet, campos vazios 3,4%, indentação 3,2%
# (bruto das 24 respostas da referência). Braço `~curto`: o modelo escreve chaves curtas numa linha e omite LISTA vazia;
# a resposta volta aos nomes longos antes do intérprete. Os pontos (decisão por ponto) continuam obrigatórios.
CURTAS = {"grau": "g", "incerto": "inc", "achados": "a", "doc_id": "doc", "citacao": "cit", "descricao": "desc",
          "fundamento": "fund", "ponto": "pt", "hipotese_inocente": "hi", "discriminante": "disc", "forca_prova": "fp",
          "valor_em_risco": "vr", "consequencia": "cons", "lacunas": "l", "diligencias": "dl", "pontos": "p"}
LONGAS = {v: k for k, v in CURTAS.items()}


def sis_curto(sis: str) -> str:
    ini = sis.find('Responda SOMENTE um JSON: {"eixos"')
    fim = sis.find("Se não puder julgar com segurança", ini)
    if ini < 0 or fim < 0:
        raise ValueError("formato da resposta não achado no sistema congelado")
    trecho = sis[ini:fim]
    for longa, curta in CURTAS.items():
        trecho = trecho.replace(f'"{longa}"', f'"{curta}"')
    legenda = ", ".join(f"{c}={l}" for l, c in CURTAS.items())
    trecho += (f"CHAVES CURTAS obrigatórias ({legenda}). JSON numa linha só, sem indentação; lista vazia "
               "(a, l, dl) pode ser omitida — os pontos (p) de TODOS os eixos continuam obrigatórios e o julgamento "
               "é o mesmo do formato longo. ")
    return sis[:ini] + trecho + sis[fim:]


def resposta_longa(texto: str) -> str:
    import json
    import re
    m = re.search(r"\{.*\}", texto or "", re.S)
    if not m:
        return texto
    try:
        o = json.loads(m.group(0))
    except ValueError:
        return texto

    def volta(x):
        if isinstance(x, dict):
            return {LONGAS.get(k, k): volta(v) for k, v in x.items()}
        if isinstance(x, list):
            return [volta(v) for v in x]
        return x
    o = volta(o)
    for eixo in (o.get("eixos") or {}).values():
        if isinstance(eixo, dict):
            for k in ("achados", "lacunas", "diligencias"):
                eixo.setdefault(k, [])
    return json.dumps(o, ensure_ascii=False)


def _juiz(nome: str):
    from compliance_agent.aplicacao.estagios import periciar as P
    if nome.startswith("claude:") and "~curto" in nome:
        from dataclasses import replace
        base = P.juiz_assinatura(None, nome.split(":", 1)[1].split("#")[0].split("~")[0])

        def julgar(sis, instr, documentos):
            r = base(sis_curto(sis), instr, documentos)
            if r is not None and r.texto:
                print(f"   saída curta {len(r.texto)} chars", flush=True)
                r = replace(r, texto=resposta_longa(r.texto))
            return r
        return julgar
    if nome.startswith("claude:") and "~enx" in nome:
        base = P.juiz_assinatura(None, nome.split(":", 1)[1].split("#")[0].split("~")[0])
        return lambda sis, instr, documentos: base(sis, instr, enxugar(documentos))
    if nome.startswith("claude:"):
        return P.juiz_assinatura(None, nome.split(":", 1)[1].split("#")[0])
    from tools.ab_pericia_bracos import juiz_externo
    return juiz_externo(P, nome)


def _modelo_e_esforco(juiz: str) -> tuple[str, str]:
    base = juiz.split(":", 1)[1]
    return base.split("@")[0].split("#")[0].split("~")[0], ("low" if "~low" in juiz else "high")


def rodar_lote(juiz: str, lote: int) -> int:
    """Juiz pela Batch API: colhe o que terminou, grava como os outros juízes e envia num lote só o que falta. O
    estado (fatia → lote, id, máscara) fica em `lote-<juiz>.json` na pasta da bancada; fatia sem resposta volta a ir."""
    import hashlib
    import json
    import re
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_api as A
    from tools.ab_pericia_bracos import resumo
    os.environ.update(ENV)
    aut = os.environ.get("JFN_PERICIA_SO_API") or os.environ.get("JFN_LLM_AUTORIZACAO_PAGA") or ""
    if not aut:
        print("parado: sem id de autorização do livro (JFN_PERICIA_SO_API)")
        return 1
    os.environ["JFN_LLM_AUTORIZACAO_PAGA"] = aut
    modelo, esforco = _modelo_e_esforco(juiz)
    arq = PASTA / f"lote-{re.sub(r'[^A-Za-z0-9._-]', '_', juiz)}.json"
    est = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
    amostra = {it["chave"]: it for it in _amostra()}
    feitos = _resultados().get(juiz, {})
    for lid in sorted({v["lote"] for ch, v in est.items() if ch not in feitos}):
        r = A.colher_lote(lid)
        if r is None:
            print(f"lote {lid}: em curso")
            continue
        for ch, v in list(est.items()):
            if v["lote"] != lid or ch in feitos:
                continue
            texto = r.get(v["cid"])
            if not texto:                       # recusa, corte ou erro: volta a ir no próximo lote
                est.pop(ch)
                continue
            it = amostra[ch]
            texto = P.M.desmascarar(texto, v["mapa"] or {})
            novo = resumo(P.interpretar(texto, it["p"], it["f"], ob_paga=it["ob_paga"]))
            _gravar_resultado(juiz, ch, {"resumo": novo, "motor": f"{A._sem_opus(modelo)}@api-lote", "bruto": texto,
                                         "segundos": None})
            print(f"{it['processo']} fatia {it['idx']}: {'INVÁLIDA' if novo is None else novo['graus']}", flush=True)
    feitos = _resultados().get(juiz, {})
    novos = [it for ch, it in amostra.items() if ch not in feitos and ch not in est][:lote]
    if novos:
        envio = []
        for it in novos:
            docs = enxugar(it["f"].documentos) if "~enx" in juiz else it["f"].documentos
            s, pr, mapa = P.texto_para_api(it["sis"], it["instr"], docs)
            cid = "bx-" + hashlib.sha256(f"{juiz}|{it['chave']}".encode()).hexdigest()[:40]
            envio.append((it["chave"], cid, s, pr, mapa))
        sistemas = {s for _, _, s, _, _ in envio}
        if len(sistemas) == 1:
            sistema, itens = sistemas.pop(), [(c, pr) for _, c, _, pr, _ in envio]
        else:
            sistema, itens = "", [(c, f"{s}\n\n{pr}") for _, c, s, pr, _ in envio]
        lid = A.enviar_lote(P.TAREFA, itens, sistema=sistema, modelo=modelo, max_tokens=P.MAX_TOKENS_LOTE,
                            effort=esforco)
        if lid is None:
            print(f"parado: lote não enviado — {A.ultimo_motivo}")
        else:
            for ch, c, _, _, mapa in envio:
                est[ch] = {"lote": lid, "cid": c, "mapa": mapa}
            print(f"lote {lid}: {len(envio)} fatia(s) · {modelo} · esforço {esforco}")
    arq.write_text(json.dumps(est, ensure_ascii=False), encoding="utf-8")
    return 0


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
        return rodar_lote(a.juiz, a.lote) if "@lote" in a.juiz else rodar(a.juiz, a.lote)
    return relatorio(a.ref)


if __name__ == "__main__":
    sys.exit(main())
