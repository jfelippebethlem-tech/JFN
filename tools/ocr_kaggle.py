# -*- coding: utf-8 -*-
"""Pré-leitura do OCR (E5) na GPU grátis do Kaggle (dono 18/12/2026: «use todo poder computacional para adiantar o
ocr» · «pode seguir com o kaggle» · «kaggle sempre gratuito»).

O Kaggle NÃO conclui job nenhum: ele só enche o cache de imagem do E5 (`_dedup_imagem`, chave img_sha + motor). O E5
do it-campo roda como sempre; página cujo cache existe não vai à GPU local (regra 4 do E5) e o lateral registra a
procedência por página (`dedup_de: {"cache": "kaggle …"}`). O E6 confere os números no PDF como para qualquer OCR.

Fidelidade (medida 18/12/2026, 20 páginas reais, T4 × RTX 5070): 19 idênticas, 1 com 2 caracteres diferentes em
manuscrito ilegível (razão 0,999). O notebook rasteriza com a MESMA régua (PyMuPDF a `ocr.DPI`, mesmo `sha_imagem`) e lê
pelas MESMAS funções do servidor (`abrir` → `montar` → `reescalar`). Controle: o exportador grava o img_sha da 1ª página
escaneada de cada PDF; se o do Kaggle divergir, `importar` descarta o lote inteiro (cache errado nunca entra).

    python -m tools.ocr_kaggle exportar --pasta DIR [--max-mb 1500] [--max-docs 400]     # no it-campo
    python -m tools.ocr_kaggle importar --resultados resultados.jsonl --manifesto manifesto.json   # no it-campo
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ORIGEM = "kaggle T4"


def _pendentes(con, limite: int) -> list[tuple[int, str, dict]]:
    """Jobs `ocr` em fila pela CAUDA (o inverso da reserva). 18/12/2026, lote 2: exportado do topo, 806 das 821 páginas
    já tinham sido lidas pelo it-campo quando o Kaggle devolveu (ciclo de ~1 h) — o Kaggle adianta o que a GPU local
    só alcançaria em dias."""
    return con.execute("SELECT id, chave, payload FROM jobs WHERE tipo = 'ocr' AND estado = 'fila' "
                       "AND disponivel_em <= now() ORDER BY prioridade DESC, disponivel_em DESC, id DESC LIMIT %s",
                       (limite,)).fetchall()


def em_voo(pasta: Path) -> set[str]:
    """sha dos PDFs que outro lote AINDA em curso já levou (pasta irmã com `pdfs/` — o ciclo apaga o `pdfs/` depois de
    importar). 18/12/2026: várias contas do Kaggle (dono, Mariana, Helena) no mesmo dia — sem isto, duas exportações
    seguidas levavam os mesmos documentos da cauda da fila."""
    out: set[str] = set()
    for m in pasta.parent.glob("*/manifesto.json"):
        if m.parent == pasta or not (m.parent / "pdfs").is_dir():
            continue
        try:
            out |= {str(i["arquivo"]).removesuffix(".pdf") for i in json.loads(m.read_text(encoding="utf-8"))["itens"]}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def exportar(pasta: Path, max_mb: float, max_docs: int, no: str = "itcampo", varrer: int = 3000) -> dict:
    from compliance_agent.aplicacao.estagios import Contexto
    from compliance_agent.aplicacao.estagios import ocr as O
    from compliance_agent.aplicacao.estagios import texto as T
    from compliance_agent.fluxo import fila
    from compliance_agent.sei import pacote as PC
    (pasta / "pdfs").mkdir(parents=True, exist_ok=True)
    cf, con = fila.conectar(), T.conectar(None, None)
    itens, total, vistos, pulados = [], 0, em_voo(pasta), {}
    # 18/12/2026 (piloto): as 203 páginas do topo da fila JÁ estavam no cache (jobs que voltaram depois do OCR) — só
    # exporta página cuja imagem o E5 ainda não leu com este motor
    motor = O.ExecutorPPOCRv6().motor()
    cache = O.CacheImagem(T.raiz_texto() / O.PASTA_DEDUP)
    try:
        for _id, chave, payload in _pendentes(cf, varrer):
            if len(itens) >= max_docs or total >= max_mb * 1e6:
                break
            try:
                processo, doc_id, sha = T.alvo_do(payload, Contexto(no, "ocr", chave, 0, 1))
                pdf = O.localizar_pdf(con, processo, doc_id, sha, payload, no)
                sha = sha or T.sha256_arquivo(pdf)
                if sha in vistos:
                    continue
                e4 = O.e4_do(con, processo, doc_id, sha, pdf, None)
                todas = [p["pagina"] for p in e4["paginas"] if p["perfil"] == T.ESCANEADA]
                hs = O.hashes_imagem(pdf, todas) if todas else {}
                uma: dict[str, int] = {}
                for p in todas:
                    if hs[p] not in uma and cache.obter(hs[p], motor) is None:
                        uma[hs[p]] = p
                pags = sorted(uma.values())
                if not pags:
                    pulados["ja_em_cache"] = pulados.get("ja_em_cache", 0) + 1
                    continue
                controle = hs[pags[0]]
            except (O.ErroPermanente, O.ErroInferencia, OSError, RuntimeError, ValueError, KeyError) as e:
                # o E5 trata o job (PDF ausente, item legado, raster); aqui só não exporta
                pulados[type(e).__name__] = pulados.get(type(e).__name__, 0) + 1
                continue
            vistos.add(sha)
            aberto = PC.documento(pdf)          # pacote ZIP: vai o PDF derivado, que é o que tem as páginas do manifesto
            shutil.copyfile(aberto, pasta / "pdfs" / f"{sha}.pdf")
            total += aberto.stat().st_size
            itens.append({"arquivo": f"{sha}.pdf", "paginas": pags, "controle": {"pagina": pags[0], "img_sha": controle}})
    finally:
        cf.close()
        con.close()
    import uuid
    man = {"lote": uuid.uuid4().hex[:12], "dpi": O.DPI, "itens": itens}
    (pasta / "manifesto.json").write_text(json.dumps(man, ensure_ascii=False), encoding="utf-8")
    return {"docs": len(itens), "paginas": sum(len(i["paginas"]) for i in itens), "mb": round(total / 1e6, 1),
            "pulados": pulados}


def importar(resultados: Path, manifesto: Path, motor_local: str | None = None, raiz: Path | None = None) -> dict:
    """Grava no cache do E5 as leituras do Kaggle. Lote inteiro recusado se UM controle de hash divergir."""
    from compliance_agent.aplicacao.estagios import ocr as O
    from compliance_agent.aplicacao.estagios import texto as T
    man = json.loads(manifesto.read_text(encoding="utf-8"))
    regs = [json.loads(ln) for ln in resultados.read_text(encoding="utf-8").splitlines() if ln.strip()]
    # 18/12/2026: o notebook montou a versão ANTERIOR do dataset (mesmo nome) e leu o lote velho — só vale o do manifesto
    if any(r.get("lote") != man.get("lote") for r in regs):
        return {"recusado": f"resultados de outro lote (manifesto {man.get('lote')}) — nada importado"}
    por = {(r["arquivo"], r["pagina"]): r for r in regs}
    for it in man["itens"]:
        r = por.get((it["arquivo"], it["controle"]["pagina"]))
        if r is not None and r["img_sha"] != it["controle"]["img_sha"]:
            return {"recusado": f"raster divergente em {it['arquivo']} p{it['controle']['pagina']} — nada importado"}
    motor = motor_local or O.ExecutorPPOCRv6().motor()
    cache = O.CacheImagem((raiz or T.raiz_texto()) / O.PASTA_DEDUP)
    n = {"gravadas": 0, "inuteis": 0, "ja_havia": 0}
    for r in regs:
        if cache.obter(r["img_sha"], motor) is not None:
            n["ja_havia"] += 1
            continue
        le = O.Leitura(r["texto"], r.get("linhas") or [], int(r["largura"]), int(r["altura"]))
        if not O.util(le.texto):
            n["inuteis"] += 1                      # vazia: o E5 lê no it-campo (e manda ao 2º motor se preciso)
            continue
        cache.guardar(r["img_sha"], motor, le, f"{ORIGEM} {r.get('motor_kaggle', '')}".strip())
        n["gravadas"] += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.ocr_kaggle")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("exportar")
    e.add_argument("--pasta", required=True, type=Path)
    e.add_argument("--max-mb", type=float, default=1500)
    e.add_argument("--max-docs", type=int, default=400)
    e.add_argument("--varrer", type=int, default=3000, help="jobs da fila examinados no máximo")
    i = sub.add_parser("importar")
    i.add_argument("--resultados", required=True, type=Path)
    i.add_argument("--manifesto", required=True, type=Path)
    a = ap.parse_args(argv)
    from compliance_agent.fluxo.__main__ import resolver_dsn
    resolver_dsn()                      # o mesmo resolvedor do supervisor (ambiente → arquivo → VM-1); nada em disco
    r = exportar(a.pasta, a.max_mb, a.max_docs, varrer=a.varrer) if a.cmd == "exportar" else importar(a.resultados, a.manifesto)
    print(json.dumps(r, ensure_ascii=False))
    return 1 if "recusado" in r else 0


if __name__ == "__main__":
    sys.exit(main())
