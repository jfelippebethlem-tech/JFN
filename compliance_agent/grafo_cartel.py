# -*- coding: utf-8 -*-
"""
Onda 3 — Grafo fornecedor↔órgão: indícios de CAPTURA e CARTEL/RODÍZIO a partir das Ordens Bancárias.

Modela o pagamento público como um grafo bipartido **fornecedor — órgão (UG)**, com peso = R$ pago, e extrai
indícios de controle externo (ACFE/OCDE; CADE Lei 12.529; art. 37 CF/88):

  • captura_orgaos()        — UGs cujo pagamento se concentra em pouquíssimos fornecedores (HHI/top-share alto)
  • dependencia_fornecedores() — fornecedores que vivem de um único órgão (dependência → risco de captura)
  • vizinhanca_cartel(cnpj) — ego-rede de um fornecedor: os órgãos que atende e os OUTROS fornecedores que
                              atuam nos MESMOS órgãos (co-ocorrência = possível rodízio/cartel/bid rigging)

FONTE (21/11/2026, revisão crítica D4): peso = OB PAGA do SIAFE (`db.ob_orcamentaria_siafe`, régua única
`cruzamentos_intel._ob_paga`), nunca o espelho TFE (`ordens_bancarias`) — que não publica status e era somado como
"pago". O SIAFE da casa cobre 2021+; 2019–2020 ficam fora do grafo (INDISPONÍVEL, não zero).

PRINCÍPIO (cláusula de honestidade do JFN): tudo aqui é **indício interno a verificar**, jamais acusação.
Concentração tem explicações legítimas (competência institucional, mercado restrito). Cabe diligência, não juízo.

CLI:
    python -m compliance_agent.grafo_cartel --captura 20
    python -m compliance_agent.grafo_cartel --dependencia 20
    python -m compliance_agent.grafo_cartel --vizinhanca 19088605000104
"""
from __future__ import annotations

import argparse
import json
import math
import re

from compliance_agent.duckdb_util import conectar
from compliance_agent.database.models import _resolver_db


# Este SQL roda no DuckDB (conectar()). A forma SQLite `credor NOT GLOB '*[^0-9]*'` não parseia lá (/api/cartel
# dava 500, 21/11/2026) e o glob do DuckDB nega com `[!...]`, não `[^...]` — regex explícita, sem ambiguidade.
_TERCEIRO = "length(credor) IN (11, 14) AND regexp_full_match(credor, '[0-9]+')"
"""Credor TERCEIRO (CNPJ/CPF), o universo do espelho: sem repasse entre unidades nem folha/encargos ('CG…')."""


def _ob_paga_duck(alias: str = "") -> str:
    """A régua `_ob_paga` (texto SQL) para consulta DuckDB sobre o schema `db.` — montada contra o MESMO arquivo
    que `conectar()` anexa (snapshot analítico ou vivo), para a régua só citar coluna/tabela que existe lá."""
    import sqlite3
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.duckdb_util import escolher_db
    alvo, _motivo = escolher_db(None)
    con = sqlite3.connect(f"file:{alvo}?mode=ro", uri=True)
    try:
        return _ob_paga(con, alias).replace("FROM ob_reemitida", "FROM db.ob_reemitida")
    finally:
        con.close()


def _hhi(shares: list[float]) -> float:
    """HHI (0–10000) a partir de frações de mercado (0–1)."""
    return round(sum((s * 100) ** 2 for s in shares), 1)


def _pago_por_par(con) -> list[tuple]:
    """(ug, credor, nome, total pago, 1ª emissão, última emissão) de cada par UG × credor TERCEIRO: a varredura da OB inteira
    que a captura e a dependência usam. O nome é o da OB mais recente: com um nome qualquer (`ANY_VALUE`) o mesmo credor era
    fundo municipal numa rodada e fornecedor na outra, e entrava ou saía da lista por acaso. 25/12/2026: cada uma varria a base a cada hora (44 s e 15 s) sobre a cópia analítica, que só
    muda de madrugada. Agora fica guardada ao lado da cópia e vale enquanto o arquivo e a régua forem os mesmos."""
    import logging
    import os
    from pathlib import Path
    dia = "(substr(data_emissao,7,4) || '-' || substr(data_emissao,4,2) || '-' || substr(data_emissao,1,2))"
    sql = f"""
        SELECT ug_emitente, credor, arg_max(nome_credor, {dia} || nome_credor), SUM(valor), MIN({dia}), MAX({dia})
        FROM db.ob_orcamentaria_siafe WHERE {_ob_paga_duck()} AND valor > 0 AND {_TERCEIRO}
        GROUP BY ug_emitente, credor ORDER BY ug_emitente, credor"""
    from compliance_agent.duckdb_util import escolher_db
    # o caminho vem do que ESTÁ anexado, não do que se pediria; o banco vivo muda a toda hora e não se guarda
    anexado = con.execute("SELECT path FROM duckdb_databases() WHERE database_name='db'").fetchone()[0]
    alvo, motivo = escolher_db(None)
    guarda = chave = None
    if anexado and motivo.startswith("snapshot") and os.path.realpath(anexado) == os.path.realpath(alvo):
        st = os.stat(alvo)
        chave = [st.st_mtime_ns, st.st_size, sql]
        guarda = Path(alvo).parent / "cache" / "cartel_pago_por_par.json"
        try:
            d = json.loads(guarda.read_text(encoding="utf-8"))
            if d["chave"] == chave:
                return [tuple(r) for r in d["pares"]]
        except (OSError, ValueError, KeyError):
            logging.getLogger(__name__).debug("sem agregado guardado; varrendo a OB", exc_info=True)
    pares = [(ug, c, n, float(t), ini, fim) for ug, c, n, t, ini, fim in con.execute(sql).fetchall()]
    if guarda:
        try:
            guarda.parent.mkdir(exist_ok=True)
            tmp = guarda.with_suffix(f".tmp-{os.getpid()}")
            tmp.write_text(json.dumps({"chave": chave, "pares": pares}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, guarda)
        except OSError as exc:
            logging.getLogger(__name__).warning("agregado do cartel não foi guardado: %s", exc)
    return pares


def captura_orgaos(min_fornecedores: int = 5, min_total: float = 1_000_000,
                   limite: int = 30) -> list[dict]:
    """UGs com pagamento concentrado: top-fornecedor com fatia alta apesar de haver vários fornecedores.
    Filtra UGs pequenas (poucos fornecedores/valor baixo) onde concentração é trivial."""
    con = conectar()
    try:
        por_ug: dict[str, list[tuple]] = {}
        for ug, credor, nome, tot, _ini, _fim in _pago_por_par(con):
            por_ug.setdefault(ug, []).append((tot, nome, credor))
        rows = []
        for ug, forn in por_ug.items():
            total = math.fsum(f[0] for f in forn)
            if len(forn) >= min_fornecedores and total >= min_total:
                rows.append((ug, len(forn), total, *max(forn, key=lambda f: f[0])))
        rows.sort(key=lambda r: (-(r[3] / r[2]), -r[2]))
        # exclui UGs cujo "top fornecedor" é entidade intra-gov/tributo (Min. Fazenda, Estado, INSS…):
        # 99% indo a um repasse obrigatório NÃO é captura/cartel — é falso-positivo estrutural.
        from compliance_agent.entidades_gov import eh_nao_fornecedor
        from compliance_agent import ugs as _ugs
        out = []
        for ug, nf, total, topv, topn, topc in rows[:limite * 3 + 10]:
            if eh_nao_fornecedor(topn):
                continue
            out.append({
                "ug": ug, "ug_nome": _ugs.nome_canonico(str(ug), fallback=""), "n_fornecedores": nf,
                "total": total, "top_share": round(topv / total * 100, 1),
                "top_fornecedor": topn, "top_cnpj": topc,
            })
            if len(out) >= limite:
                break
        return out
    finally:
        con.close()


def dependencia_fornecedores(min_total: float = 1_000_000, limite: int = 30) -> list[dict]:
    """Fornecedores cujo faturamento público vem quase todo de UM órgão (dependência → risco de captura)."""
    con = conectar()
    try:
        # órgão que trocou de código é um só (dono, 24/12/2026): soma a UG extinta na sucessora antes de medir a dependência
        from compliance_agent.ugs import somar_por_orgao
        por_credor: dict[str, dict] = {}
        for ug, c, n, tot, primeira, ultima in _pago_por_par(con):
            e = por_credor.setdefault(c, {"nome": (ultima or "", n or ""), "pago": {}, "de": {}})
            e["nome"] = max(e["nome"], (ultima or "", n or ""))
            e["pago"][ug], e["de"][ug] = tot, primeira
        rows = []
        for c, e in por_credor.items():
            total = math.fsum(e["pago"].values())
            if total < min_total:
                continue
            orgs = somar_por_orgao(e["pago"], e["de"])
            top = max(orgs, key=orgs.get)
            rows.append((c, e["nome"][1], len(orgs), total, orgs[top], top))
        rows.sort(key=lambda r: (-(r[4] / r[3]), -r[3]))
        # exclui não-fornecedores (intra-gov/tributo) — não são "dependentes" de captura
        from compliance_agent.entidades_gov import eh_nao_fornecedor
        out = [{
            "cnpj": c, "nome": n, "n_orgaos": nu, "total": t,
            "dependencia_top": round(tv / t * 100, 1), "top_ug": tu,
        } for c, n, nu, t, tv, tu in rows if not eh_nao_fornecedor(n)]
        return out[:limite]
    finally:
        con.close()


def _norm_nome(s: str | None) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", s)).strip()


def socios_compartilhados(cnpjs: list[str], max_consultas: int = 20) -> dict:
    """Sócios EM COMUM entre fornecedores que se apresentam como CONCORRENTES = indício de concorrência
    FICTÍCIA / cartel (Art. 90 Lei 8.666 · 337-F CP · Art. 36 Lei 12.529-CADE). Aprofundamento 'c/ QSA' da
    Onda 3: pega o QSA de cada CNPJ (registry provider) e cruza por sócio.

    Identidade (19/11/2026, régua `identidade_pessoa.chave_qsa`): sócio em comum = MESMO nome E mesmo
    documento da Receita (CPF mascarado ou CNPJ). Antes casava só pelo nome (o `doc2cnpjs` era montado e
    nunca usado). Mesmo nome com documento diferente é homônimo; sem documento em algum dos lados é
    INDETERMINADO e não acende `red_flag`. INDÍCIO a conferir, NUNCA acusação."""
    from compliance_agent import identidade_pessoa as ip
    from compliance_agent.providers import lookup
    pessoa2cnpjs: dict[tuple, set] = {}
    exib: dict[tuple, str] = {}
    consultados, falhas = [], []
    for c in list(dict.fromkeys(re.sub(r"\D", "", x or "") for x in cnpjs if x))[:max_consultas]:
        r = lookup("registry", cnpj=c)
        if not r.ok or not r.dados:
            falhas.append(c); continue
        consultados.append(c)
        for s in (r.dados.get("socios") or []):
            k = ip.chave_qsa(s.get("nome"), s.get("doc"))
            if len(k[0]) > 5:
                pessoa2cnpjs.setdefault(k, set()).add(c)
                exib.setdefault(k, _norm_nome(s.get("nome")))
    compart, indet = [], []
    for k, cs in pessoa2cnpjs.items():
        if not k[1]:
            continue
        if len(cs) >= 2:
            compart.append({"socio": exib[k], "cnpjs": sorted(cs), "n": len(cs), "selo": ip.VERIFICADO,
                            "motivo": "mesmo nome e mesmo documento da Receita nos dois QSAs"})
    por_nome: dict[str, list] = {}
    for k, cs in pessoa2cnpjs.items():
        por_nome.setdefault(k[0], []).append((k[1], cs))
    homonimos = 0
    for nome, lst in por_nome.items():
        todos = set().union(*(cs for _, cs in lst))
        docs = {d for d, _ in lst if d}
        if len(todos) >= 2 and any(not d for d, _ in lst):
            indet.append({"socio": exib[(nome, lst[0][0])], "cnpjs": sorted(todos), "n": len(todos),
                          "selo": ip.INDETERMINADO, "motivo": "só o nome coincide — QSA sem documento de um dos lados"})
        elif len(docs) >= 2 and len(todos) >= 2:
            homonimos += 1
    compart.sort(key=lambda x: -x["n"])
    return {"n_consultados": len(consultados), "n_falhas": len(falhas),
            "socios_compartilhados": compart, "n_socios_comuns": len(compart),
            "indeterminados": indet, "homonimos_separados": homonimos,
            "red_flag": bool(compart),
            "nota": "Sócio em comum entre concorrentes = indício de concorrência fictícia (Art. 90); conferir. "
                    "Mesma pessoa = mesmo nome E mesmo documento da Receita; só o nome é indeterminado."}


# ------------------------------------------------------------- concentração COLAPSADA por grupo econômico
_NOTA_GRUPO = (
    "Concentração colapsada por GRUPO econômico (CNPJs ligados por sócio em comum, dedup por raiz). "
    "Muitos CNPJs que parecem concorrentes mas são UM grupo = diversidade fictícia / possível fracionamento "
    "ou concorrência simulada (Art. 90 Lei 8.666 · 337-F CP · Art. 36 Lei 12.529-CADE). Indício a corroborar "
    "com editais/licitantes (SEI/PNCP); QSA mascarado/indisponível ≠ afastado. Nunca acusação.")


def _uniao_por_socio(cnpjs: list[str], socios: dict[str, set]) -> dict[str, str]:
    """Union-find: une CNPJs (por RAIZ-8) que partilham ≥1 sócio (`socio_nome_norm`). Matriz/filial (mesma
    raiz) já caem juntos. Retorna {cnpj14: grupo_id}, grupo_id = menor raiz do componente (determinístico)."""
    pai: dict[str, str] = {}

    def find(x: str) -> str:
        pai.setdefault(x, x)
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            pai[max(ra, rb)] = min(ra, rb)  # liga sempre para a menor raiz → id estável

    raiz = {c: c[:8] for c in cnpjs}
    for c in cnpjs:
        find(raiz[c])
    socio2raiz: dict[str, set] = {}
    for c in cnpjs:
        for s in socios.get(c, ()):  # socio_nome_norm já normalizado
            if s:
                socio2raiz.setdefault(s, set()).add(raiz[c])
    for rs in socio2raiz.values():
        ordenadas = sorted(rs)
        for r in ordenadas[1:]:
            union(ordenadas[0], r)
    return {c: find(raiz[c]) for c in cnpjs}


def _metrica_grupos(totais: dict[str, float], nomes: dict[str, str], gid: dict[str, str]) -> dict:
    """Agrega R$ por grupo e mede a concentração (HHI por grupo vs por CNPJ; grupo multi-raiz dominante)."""
    grupos: dict[str, dict] = {}
    for c, t in totais.items():
        g = gid.get(c, c[:8])
        e = grupos.setdefault(g, {"grupo": g, "cnpjs": [], "raizes": set(), "total": 0.0,
                                  "top_nome": "", "top_val": -1.0})
        e["cnpjs"].append(c)
        e["raizes"].add(c[:8])
        e["total"] += t
        if t > e["top_val"]:
            e["top_val"], e["top_nome"] = t, nomes.get(c, "")
    grand = sum(totais.values()) or 1.0
    lst = [{"grupo": e["grupo"], "n_cnpjs": len(e["cnpjs"]), "n_raizes": len(e["raizes"]),
            "total": round(e["total"], 2), "share": round(e["total"] / grand * 100, 2),
            "top_nome": e["top_nome"], "cnpjs": sorted(e["cnpjs"])} for e in grupos.values()]
    lst.sort(key=lambda x: -x["total"])
    hhi_grupo = _hhi([x["total"] / grand for x in lst])
    hhi_cnpj = _hhi([t / grand for t in totais.values()])
    multi = [x for x in lst if x["n_raizes"] >= 2]
    maior_multi = max(multi, key=lambda x: x["total"], default=None)
    return {"n_cnpjs": len(totais), "n_grupos": len(lst), "n_grupos_multi": len(multi),
            "hhi_cnpj": hhi_cnpj, "hhi_grupo": hhi_grupo, "delta_hhi": round(hhi_grupo - hhi_cnpj, 1),
            "top_grupo_share": lst[0]["share"] if lst else 0.0,
            "maior_grupo_multi": maior_multi, "grupos": lst}


def concentracao_por_grupo(ug: str, *, top_n: int = 200, min_share_grupo: float = 15.0) -> dict:
    """Concentração de uma UG COLAPSADA por grupo econômico — DELEGA a `osint/grupo_economico`.

    ESTA FUNÇÃO ERA UMA SEGUNDA IMPLEMENTAÇÃO, e era a pior das duas. Medido na SECID (UG 660100),
    o caso emblemático da casa:

                              |  osint/grupo_economico  |  esta função, antes
      HHI por CNPJ            |         0,1062          |       0,1020
      HHI por GRUPO           |         0,4064          |       0,3254
      share do maior grupo    |         62,1%           |       53,27%

    Subestimava a concentração em 8,8 pontos de share — e é o delta que constitui o achado. Três
    causas, todas no código: (a) unia por `socio_nome_norm`, nome puro, que a régua da casa avalia em
    força 0,10; (b) media sobre `ordens_bancarias`, o espelho TFE, contra a regra absoluta nº 2 do
    projeto ("OB/pagamento → SEMPRE SIAFE direto"); (c) não tinha guarda de fan-out, de modo que um
    sócio serial ou um homônimo podia fundir meio acervo num grupo só.

    O CONTRATO DE RETORNO É PRESERVADO byte a byte — inclusive a escala 0-10000 do HHI —, porque o
    detector J1 (peso 0,9) e a §1-H do relatório de órgão o consomem. `tests/
    test_grupo_economico_paridade.py` trava cada campo. O que se acrescenta é `cobertura_qsa`, que a
    antiga não tinha: fornecedor sem QSA conta como grupo de si mesmo, então **o delta é PISO**.

    `top_n` deixou de ter efeito (a medição nova não amostra os maiores — usa a UG inteira) e
    permanece na assinatura só para não quebrar chamador existente.
    """
    import sqlite3 as _sq

    from compliance_agent import ugs as _ugs
    from compliance_agent.osint.grupo_economico import concentracao_da_ug, montar_grupos

    con = _sq.connect(f"file:{_resolver_db()}?mode=ro", uri=True)
    try:
        base = concentracao_da_ug(con, str(ug), grupos=montar_grupos(con))
    finally:
        con.close()

    nome_ug = _ugs.nome_canonico(str(ug), fallback="") or ""
    if base.get("estado") != "medido":
        return {"ug": str(ug), "ug_nome": nome_ug, "indicio": False,
                "n_cnpjs": 0, "n_grupos": 0, "n_grupos_multi": 0,
                "hhi_cnpj": 0.0, "hhi_grupo": 0.0, "delta_hhi": 0.0, "top_grupo_share": 0.0,
                "maior_grupo_multi": None, "grupos": [],
                "cobertura_qsa": base.get("cobertura_qsa"),
                "nota": base.get("motivo") or _NOTA_GRUPO}

    # escala: a nova mede HHI em 0-1; esta função sempre devolveu 0-10000, e os renders assumem isso
    def _e(v) -> float:
        return round(float(v or 0.0) * 10000, 1)

    grupos = []
    for g in base.get("maiores_grupos") or []:
        cnpjs = g.get("cnpjs") or []
        grupos.append({
            "grupo": g.get("grupo"),
            "n_cnpjs": g.get("n_cnpj") or len(cnpjs),
            "n_raizes": len({c[:8] for c in cnpjs}) or 1,
            "total": g.get("valor"),
            "share": round(float(g.get("fracao") or 0.0) * 100, 2),
            "top_nome": (g.get("unido_por") or [""])[0],
            "cnpjs": sorted(cnpjs),
            "unido_por": g.get("unido_por") or [],
        })
    multi = [x for x in grupos if (x["n_cnpjs"] or 0) >= 2]
    maior_multi = max(multi, key=lambda x: x["total"] or 0, default=None)
    top_share = grupos[0]["share"] if grupos else 0.0
    return {
        "ug": str(ug), "ug_nome": nome_ug,
        "indicio": bool(maior_multi and (maior_multi["share"] or 0) >= min_share_grupo),
        "n_cnpjs": base.get("n_cnpj", 0), "n_grupos": base.get("n_grupo", 0),
        "n_grupos_multi": len(multi),
        "hhi_cnpj": _e(base.get("hhi_por_cnpj")), "hhi_grupo": _e(base.get("hhi_por_grupo")),
        "delta_hhi": _e(base.get("delta_hhi")),
        "top_grupo_share": top_share,
        "maior_grupo_multi": maior_multi, "grupos": grupos,
        "cobertura_qsa": base.get("cobertura_qsa"),
        "total_pago": base.get("total_pago"),
        "nota": _NOTA_GRUPO + " " + (base.get("ressalva") or ""),
    }


def co_disputas(cnpjs: list[str]) -> dict[str, int] | None:
    """{certame: nº de itens} em que ≥2 RAÍZES distintas da lista deram proposta para o MESMO item (`proposta_item`).

    Itens diferentes do mesmo certame não contam: ali não concorreram. None = sem a base de propostas (não medido);
    {} = nada nas propostas LIDAS, que são uma parte dos certames — não prova que nunca disputaram."""
    import sqlite3 as _sq
    alvo = sorted({c for c in cnpjs if c})
    if len({c[:8] for c in alvo}) < 2:
        return None                         # sem duas empresas para comparar: não medido, nunca «não disputaram»
    try:
        con = _sq.connect(f"file:{_resolver_db()}?mode=ro", uri=True)
        try:
            linhas = con.execute(
                "SELECT certame, item FROM proposta_item WHERE fornecedor_cnpj IN (" + ",".join("?" * len(alvo)) + ") "  # noqa: S608
                "GROUP BY certame, item HAVING COUNT(DISTINCT substr(fornecedor_cnpj,1,8)) >= 2", alvo).fetchall()
        finally:
            con.close()
    except _sq.Error:
        return None
    out: dict[str, int] = {}
    for certame, _item in linhas:
        out[certame] = out.get(certame, 0) + 1
    return out


def cartel_com_qsa(cnpj: str, limite: int = 15, max_ubiquidade: int = 40) -> dict:
    """Onda 3 completa: ego-rede de cartel (vizinhanca_cartel) + cruzamento de QSA entre o alvo e os
    vizinhos co-ocorrentes (socios_compartilhados). Indício de rodízio COM concorrência fictícia."""
    viz = vizinhanca_cartel(cnpj, limite=limite, max_ubiquidade=max_ubiquidade)
    cnpjs = [cnpj] + [v["cnpj"] for v in viz.get("vizinhos", [])]
    qsa = socios_compartilhados(cnpjs)
    return {"cnpj": re.sub(r"\D", "", cnpj or ""), "vizinhanca": viz, "qsa_cruzado": qsa}


def vizinhanca_cartel(cnpj: str, limite: int = 15, max_ubiquidade: int = 40) -> dict:
    """Ego-rede de um fornecedor: os órgãos que atende e os OUTROS fornecedores nos MESMOS órgãos.

    EXCLUI fornecedores **ubíquos** (ativos em mais de `max_ubiquidade` órgãos — utilities/tributos/Light/
    Águas/telefonia, que aparecem em quase todo órgão e geram co-ocorrência espúria). O que sobra são players
    que partilham um conjunto ESTREITO de órgãos com o alvo — aí sim co-ocorrência é indício de rodízio/cartel."""
    from compliance_agent import ugs as _ugs
    cnpj = re.sub(r"\D", "", cnpj or "")
    con = conectar()
    try:
        paga, terceiro_o = _ob_paga_duck(), _TERCEIRO.replace("credor", "o.credor")
        ugs = con.execute(f"""
            SELECT ug_emitente ug_codigo, '' ug_nome, SUM(valor) tot,
                   MIN(substr(data_emissao,7,4) || '-' || substr(data_emissao,4,2) || '-' || substr(data_emissao,1,2)) primeira
            FROM db.ob_orcamentaria_siafe WHERE {paga} AND credor = ? AND valor > 0
            GROUP BY ug_emitente ORDER BY tot DESC
        """, [cnpj]).fetchall()
        if not ugs:
            return {"cnpj": cnpj, "orgaos": [], "vizinhos": [], "n_orgaos": 0}
        ug_codes = [u[0] for u in ugs]
        ph = ",".join("?" * len(ug_codes))
        # co-ocorrência nos mesmos órgãos, EXCLUINDO fornecedores ubíquos (footprint total grande). O órgão que trocou de código
        # conta uma vez, pela regra com data: quem recebia dos dois antes da fusão tinha dois órgãos
        brutas = con.execute(f"""
            SELECT o.credor, ANY_VALUE(o.nome_credor) nome, o.ug_emitente, SUM(o.valor) tot,
                   MIN(substr(o.data_emissao,7,4) || '-' || substr(o.data_emissao,4,2) || '-' || substr(o.data_emissao,1,2)) primeira
            FROM db.ob_orcamentaria_siafe o
            WHERE {_ob_paga_duck("o")} AND o.valor > 0 AND {terceiro_o} AND o.credor != ?
                  AND o.credor IN (SELECT credor FROM db.ob_orcamentaria_siafe WHERE ug_emitente IN ({ph}))
            GROUP BY o.credor, o.ug_emitente
        """, [cnpj] + ug_codes).fetchall()
        por_credor: dict[str, dict] = {}
        for c, n, ug, tot, primeira in brutas:
            e = por_credor.setdefault(c, {"nome": n, "pago": {}, "de": {}})
            e["pago"][ug], e["de"][ug] = float(tot), primeira
        alvo_ugs, viz = set(ug_codes), []
        for c, e in por_credor.items():
            comuns = _ugs.somar_por_orgao({u: v for u, v in e["pago"].items() if u in alvo_ugs}, e["de"])
            pegada = len(_ugs.somar_por_orgao(e["pago"], e["de"]))
            if comuns and pegada <= max_ubiquidade:
                viz.append((c, e["nome"], len(comuns), sum(comuns.values()), pegada))
        viz = sorted(viz, key=lambda v: (-v[2], -v[3]))[:limite]
        return {
            "cnpj": cnpj,
            "n_orgaos": len(_ugs.somar_por_orgao({u: float(t) for u, _, t, _ in ugs}, {u: d for u, _, _, d in ugs})),
            "orgaos": [{"ug": u, "ug_nome": _ugs.nome_canonico(str(u), fallback="") or n, "total": float(t)}
                       for u, n, t, _ in ugs[:limite]],
            "fonte": "SIAFE (OB paga, régua _ob_paga)",
            "vizinhos": [{"cnpj": c, "nome": n, "orgaos_comuns": k, "valor_nos_orgaos": float(v),
                          "footprint_total": ft}
                         for c, n, k, v, ft in viz],
        }
    finally:
        con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Grafo fornecedor↔órgão — indícios de captura/cartel (Onda 3).")
    ap.add_argument("--captura", type=int, metavar="N", help="top N UGs por concentração")
    ap.add_argument("--dependencia", type=int, metavar="N", help="top N fornecedores dependentes de 1 órgão")
    ap.add_argument("--vizinhanca", type=str, metavar="CNPJ", help="ego-rede de cartel de um CNPJ")
    a = ap.parse_args()
    if a.captura:
        print(json.dumps(captura_orgaos(limite=a.captura), ensure_ascii=False, indent=2, default=str))
    if a.dependencia:
        print(json.dumps(dependencia_fornecedores(limite=a.dependencia), ensure_ascii=False, indent=2, default=str))
    if a.vizinhanca:
        print(json.dumps(vizinhanca_cartel(a.vizinhanca), ensure_ascii=False, indent=2, default=str))
