# -*- coding: utf-8 -*-
"""Colhe do ACERVO SEI do Estado (`data/sei_arquivo/<pasta>/texto/*.txt`) os pares código verificador + CRC que
apontam para OUTRO processo — a chave da Conferência de Autenticidade (O3.8 rota d; `sei/conferencia_autenticidade`).
Lê também os textos da esteira neste nó (`data/sei_texto/<pasta>/*.e4.json|.e5.json`): em 24/12/2026 só os da VM-3 tinham
2.589 pares fora da tabela, parada desde 28/11. A primeira vez lê tudo; depois, só o que mudou.
Marca os que apontam para processo RESTRITO (`data/sei_restritos.json`). Grava `data/sei_rj_crc_pares.json`
({verificador: {crc, processo, restrito, achado_em}}, gitignored). Só leitura do acervo; idempotente.
    python -m tools.sei_rj_crc_pares [--pg] [--reconsultar N]
      --pg: carrega no crc_par do PG da captura
      --reconsultar N: pergunta de novo à pesquisa pública por até N processos que ela não achava e reabre a árvore dos que
        abriram ou ganharam par (fluxo/triagem_quarentena.reconsultar_publica)
"""
from __future__ import annotations

import argparse
import json
import re
import time
from collections.abc import Iterator
from pathlib import Path

RAIZ = Path("data/sei_arquivo")
TEXTOS = Path("data/sei_texto")
MARCA_TEXTO = "sei_texto/"
RESTRITOS = Path("data/sei_restritos.json")
SAIDA = Path("data/sei_rj_crc_pares.json")


def _juntar(textos: Iterator[tuple[str, str, str]], restritos: set[str] | None) -> dict:
    """{verificador: par} de (pasta, onde, texto)."""
    from compliance_agent.sei.acervo_texto import pasta_para_numero
    from compliance_agent.sei.conferencia_autenticidade import extrair_pares
    out: dict[str, dict] = {}
    for pasta, onde, txt in textos:
        for par in extrair_pares(txt, re.sub(r"^SEI-", "", pasta_para_numero(pasta))):
            out.setdefault(par.verificador, {"crc": par.crc, "processo": par.processo,
                                             "restrito": re.sub(r"\D", "", par.processo) in (restritos or ()),
                                             "achado_em": onde})
    return out


def colher(raiz: Path = RAIZ, restritos: set[str] | None = None) -> dict:
    def textos():
        for pasta in sorted(p for p in raiz.iterdir() if p.is_dir()) if raiz.is_dir() else ():
            for t in sorted((pasta / "texto").glob("*.txt")):
                try:
                    yield pasta.name, f"{pasta.name}/texto/{t.name}", t.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
    return _juntar(textos(), restritos)


def colher_textos(raiz: Path = TEXTOS, restritos: set[str] | None = None, desde: float = 0.0) -> dict:
    """Os pares dos textos da E4 e da E5 guardados neste nó, dos arquivos gravados a partir de `desde`."""
    def textos():
        for t in sorted(raiz.glob("*/*.e[45].json")):
            try:
                corpo = t.read_bytes() if t.stat().st_mtime >= desde else b""
                lat = json.loads(corpo) if b"CRC" in corpo else {}
            except (OSError, ValueError):                 # sumiu no meio ou gravação incompleta: a próxima noite lê
                continue
            txt = "\n".join(lat.get("compostas") or [p.get("texto") or "" for p in lat.get("paginas") or []
                                                     if isinstance(p, dict)])
            yield t.parent.name, f"{MARCA_TEXTO}{t.parent.name}/{t.name}", txt
    return _juntar(textos(), restritos)


def carregar_pg(pares: dict) -> int:
    """Carrega no `crc_par` (captura_005) do PG da captura — o que os workers do E2/E3 leem. Idempotente."""
    from compliance_agent.aplicacao.estagios import arvore as A
    con = A.conectar(None, None)
    try:
        con.cursor().executemany(
            "INSERT INTO crc_par(verificador, crc, processo, restrito, achado_em) VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (verificador) DO UPDATE SET crc = excluded.crc, processo = excluded.processo, "
            "restrito = crc_par.restrito OR excluded.restrito, achado_em = excluded.achado_em",
            [(v, d["crc"], d["processo"], d["restrito"], d["achado_em"]) for v, d in pares.items()])
        n = con.execute("SELECT count(*) FROM crc_par").fetchone()[0]
    finally:
        con.close()
    print(f"sei_rj_crc_pares: crc_par no PG com {n} par(es)")
    return n


def reconsultar(maximo: int) -> dict:
    import httpx

    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo.triagem_quarentena import reconsultar_publica
    from compliance_agent.sei import pesquisa_publica as PP
    from tools.sei_rj_catalogo import Sessao
    sessao = None

    def consultar(processo: str) -> str:
        nonlocal sessao
        try:
            if sessao is None:
                sessao = Sessao()
                sessao.abrir()
            time.sleep(1.0)
            return PP.consultar(sessao, processo)[0]
        except httpx.HTTPError as e:
            sessao = None
            raise RuntimeError(f"{type(e).__name__}: {str(e)[:160]}") from e
    con = fila.conectar()
    try:
        r = reconsultar_publica(con, maximo, consultar)
    finally:
        con.close()
    print(f"sei_rj_crc_pares: reconsulta {json.dumps(r)}")
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pg", action="store_true")
    ap.add_argument("--reconsultar", type=int, default=0)
    a = ap.parse_args(argv)
    rest = {k for k, v in json.loads(RESTRITOS.read_text(encoding="utf-8")).items()
            if isinstance(v, dict) and str(v.get("status") or "").startswith("RESTRITO")} if RESTRITOS.is_file() else set()
    antes = json.loads(SAIDA.read_text(encoding="utf-8")) if SAIDA.is_file() else {}
    antes = {v: d for v, d in antes.items() if d["achado_em"].startswith(MARCA_TEXTO)}
    # sem par de texto guardado = primeira vez neste nó: lê tudo. Um dia de folga cobre o que foi gravado durante a colheita
    novos = colher_textos(TEXTOS, rest, SAIDA.stat().st_mtime - 86400 if antes else 0.0)
    pares = {**antes, **novos, **colher(RAIZ, rest)}
    tmp = SAIDA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(pares, ensure_ascii=False), encoding="utf-8")
    tmp.replace(SAIDA)
    if a.pg:
        carregar_pg(pares)
    if a.reconsultar:
        reconsultar(a.reconsultar)
    n_r = sum(1 for v in pares.values() if v["restrito"])
    print(f"sei_rj_crc_pares: {len(pares)} par(es) de outro processo; {n_r} apontam para processo restrito "
          f"({len({v['processo'] for v in pares.values() if v['restrito']})} processos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
