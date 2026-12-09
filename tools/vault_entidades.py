# -*- coding: utf-8 -*-
"""Fichas de FORNECEDOR e de ÓRGÃO no vault, para o segundo cérebro correlacionar tudo (dono 30/11/2026: «lembre de
colocar cada caso, cada fornecedor, órgão, achado nosso etc, no second brain — assim conseguiremos correlacionar
tudo»).

O jfn-brain já indexa o vault inteiro e extrai CNPJ, processo SEI e UG de cada nota (`brain_entity`). Faltava a ficha
da ENTIDADE: o CNPJ chegava sem nome e os achados do motor (`compliance_agent/achados`, regras determinísticas, OB
pela `_ob_paga`) não chegavam ao cérebro. Uma ficha por CNPJ e por UG citado nas pastas de investigação do vault
(casos, hipóteses, perícias por agente, processos, requerimentos, relatórios), com:
  · nome, identificador no frontmatter (`cnpj:`/`ug:` — é dali que o cérebro tira a entidade);
  · onde a entidade aparece no acervo ([[links]] para as notas, que viram arestas do grafo);
  · os achados do motor com estado (VERIFICADO/PARCIAL/INDÍCIO…) e valor — o texto é o da regra, nada escrito à mão.

Sem LLM. Só lê o compliance.db. Incremental: ficha gerada hoje não é refeita (`--refazer` força).

    python -m tools.vault_entidades                 # tudo (fornecedores e depois órgãos)
    python -m tools.vault_entidades --so fornecedor --limite 20
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

VAULT = Path.home() / "vault"
DESTINO = VAULT / "entidades"
PASTAS = ("casos", "hipoteses", "jfn/pericias-agente", "processos", "requerimentos", "relatorios")
_CNPJ = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
_FM_CNPJ = re.compile(r"^cnpj:\s*[\"']?(\d{14})[\"']?\s*$", re.M)
_UG = re.compile(r"\bUG[\s/:]*(\d{6})\b")
_FM_UG = re.compile(r"^ug:\s*[\"']?(\d{6})[\"']?\s*$", re.M)


def _dig(s: str) -> str:
    return re.sub(r"\D", "", s)


def _fmt_cnpj(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def _brl(v) -> str:
    try:
        return "R$ " + f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "INDISPONÍVEL"


def universo(raiz: Path | None = None) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """CNPJ → notas que o citam; UG → notas que a citam (caminho relativo ao vault, sem .md)."""
    raiz = raiz or VAULT
    cn, ug = collections.defaultdict(set), collections.defaultdict(set)
    for pasta in PASTAS:
        for p in sorted((raiz / pasta).rglob("*.md")):
            t = p.read_text(encoding="utf-8", errors="replace")
            ref = str(p.relative_to(raiz))[:-3]
            for c in {_dig(x) for x in _CNPJ.findall(t)} | set(_FM_CNPJ.findall(t)):
                cn[c].add(ref)
            for u in set(_UG.findall(t)) | set(_FM_UG.findall(t)):
                ug[u].add(ref)
    return ({k: sorted(v) for k, v in cn.items()}, {k: sorted(v) for k, v in ug.items()})


def _nome_seguro(nome: str) -> str:
    return re.sub(r"[\[\]|#^:\"]", " ", nome or "").strip()


def ficha(entidade: str, ident: str, r: dict, notas: list[str], hoje: str) -> str:
    nome = _nome_seguro(r.get("nome") or "") or "NOME INDISPONÍVEL"
    chave = (f'cnpj: "{ident}"' if entidade == "fornecedor" else f'ug: "{ident}"')
    rotulo = _fmt_cnpj(ident) if entidade == "fornecedor" else f"UG {ident}"
    linhas = ["---", "tipo: entidade", f"entidade: {entidade}", chave, f'nome: "{nome}"', f"atualizado: {hoje}",
              f"tags: [entidade/{entidade}]", "gerado_por: tools/vault_entidades.py", "---", "",
              f"# {nome}", "", f"**{('Fornecedor' if entidade == 'fornecedor' else 'Órgão')}** · {rotulo}", "",
              "> Ficha gerada pelo sistema (não editar à mão: é refeita). Achado é **indício a verificar**, não "
              "acusação; o estado de cada número vem da própria regra. Valor pago = Ordem Bancária paga no SIAFE "
              "(`_ob_paga`).", "", "## Onde aparece no acervo", ""]
    linhas += [f"- [[{n}]]" for n in notas] or ["- (nenhuma nota)"]
    linhas += ["", "## Achados do motor (regras determinísticas)", ""]
    ach = r.get("achados") or []
    if not ach:
        linhas.append("- Nenhum achado das regras para esta entidade na base atual.")
    for a in ach:
        texto = (a.get("frase") or a.get("texto") or "").replace("\n", " ").strip()
        valor = f" · {_brl(a['valor'])}" if a.get("valor") else ""
        linhas.append(f"- **{a.get('titulo') or a.get('regra')}** ({a.get('estado') or 'sem estado'}{valor}) — {texto}")
    janela = f"de {r['de']} a {r.get('ate')}" if r.get("de") else f"toda a base até {r.get('ate')}"
    linhas += ["", f"_Método: {r.get('metodo') or 'compliance_agent/achados'} · {janela}._",
               ""]
    return "\n".join(linhas)


_DATAS = (re.compile(r"^atualizado: .*$", re.M), re.compile(r"até \d\d/\d\d/\d{4}"), re.compile(r"até \d{4}-\d\d-\d\d"))


def sem_datas(texto: str) -> str:
    """A ficha sem as marcas de data que mudam todo dia — o que sobra é o conteúdo."""
    for rx in _DATAS:
        texto = rx.sub("<data>", texto)
    return texto


def gerar(so: str = "", limite: int = 0, refazer: bool = False, con=None, achados_fn=None) -> dict:
    from compliance_agent.cruzamentos_intel import _ro
    from compliance_agent import achados as A
    achados_fn = achados_fn or A.achados
    con = con or _ro(None)
    casos = A._casos_por_cnpj()
    cn, ug = universo()
    hoje = date.today().isoformat()
    feitos = {"fornecedor": 0, "orgao": 0, "pulados": 0, "sem_mudanca": 0, "erros": []}
    # 9/12/2026: a ficha cujo conteúdo não mudou (só as datas) NÃO é reescrita — 433 de 528 eram, todo dia, e cada uma
    # refazia o embedding do segundo cérebro na VM-2. A data em que foi conferida fica aqui, para o pulo do mesmo dia.
    estado = DESTINO / ".conferidas.json"
    try:
        conferidas = json.loads(estado.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        conferidas = {}
    for entidade, mapa, pasta in (("fornecedor", cn, "fornecedores"), ("orgao", ug, "orgaos")):
        if so and so != entidade:
            continue
        (DESTINO / pasta).mkdir(parents=True, exist_ok=True)
        n = 0
        for ident, notas in sorted(mapa.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            if limite and n >= limite:
                break
            arq = DESTINO / pasta / f"{ident}.md"
            if not refazer and arq.exists() and (conferidas.get(f"{pasta}/{ident}") == hoje or f"atualizado: {hoje}"
                                                 in arq.read_text(encoding="utf-8", errors="replace")):
                feitos["pulados"] += 1
                continue
            if entidade == "fornecedor" and len(ident) != 14:
                continue
            try:
                r = achados_fn(con, entidade, ident, casos=casos)
            except (sqlite3.Error, ValueError, KeyError, TypeError, ArithmeticError) as e:   # entidade com defeito: registra e segue
                feitos["erros"].append(f"{entidade} {ident}: {type(e).__name__}: {str(e)[:120]}")
                continue
            texto = ficha(entidade, ident, r, notas, hoje)
            conferidas[f"{pasta}/{ident}"] = hoje
            n += 1
            if arq.exists() and sem_datas(arq.read_text(encoding="utf-8", errors="replace")) == sem_datas(texto):
                feitos["sem_mudanca"] += 1
                continue
            arq.write_text(texto, encoding="utf-8")
            feitos[entidade] += 1
    estado.write_text(json.dumps(conferidas, sort_keys=True), encoding="utf-8")
    return feitos


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vault_entidades")
    ap.add_argument("--so", choices=("fornecedor", "orgao"), default="")
    ap.add_argument("--limite", type=int, default=0)
    ap.add_argument("--refazer", action="store_true")
    a = ap.parse_args(argv)
    t0 = time.time()
    r = gerar(a.so, a.limite, a.refazer)
    print(f"fichas: {r['fornecedor']} fornecedor(es), {r['orgao']} órgão(s); {r['pulados']} já de hoje; {r['sem_mudanca']} sem mudança (não reescritas); "
          f"{len(r['erros'])} erro(s) em {time.time() - t0:.0f} s")
    for e in r["erros"][:20]:
        print("  ", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
