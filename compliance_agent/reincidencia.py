"""REINCIDÊNCIA: o mesmo ponto de controle apontado em vários processos do mesmo fornecedor (23/12/2026). Só código, sem IA.

A perícia julga um processo por vez e não vê que o vizinho tem o mesmo problema. Aqui os achados dos laudos vigentes, todos com
citação já conferida no documento, são cruzados por fornecedor (o credor que mais recebeu OB paga no processo) e ponto. Entra o par
que aparece em `MIN_PROCESSOS` ou mais processos e acima do que o acaso daria: a chance binomial de tantos processos com o ponto,
dada a frequência dele nos demais, tem de ficar abaixo de `MAX_ACASO` (são milhares de pares testados; 5% encheria a lista de
coincidências).

Honestidade: é INDÍCIO de padrão. Processos do mesmo contrato podem repetir o mesmo fato, e só se conhece o que já foi periciado.
Achado de mera ressalva não conta. Processo sem credor pessoa jurídica com OB paga fica fora e é contado.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from math import comb

from compliance_agent.laudos_painel import SEM_DERRUBADO

MIN_PROCESSOS, MAX_ACASO = 3, 0.001
RESSALVA = ("Indício de padrão, não prova: processos do mesmo contrato podem repetir o mesmo fato, e só entram os processos já "
            "periciados. Laudo sem conferência é proposta, e o rebaixado na conferência não conta como grave.")
_SQL = """SELECT l.processo, a->>'ponto', max((a->>'grau')::int), count(*)
FROM "{esq}".laudos_v2 l, jsonb_each(l.laudo->'eixos') e,
     jsonb_array_elements(CASE WHEN jsonb_typeof(e.value->'achados') = 'array' THEN e.value->'achados' ELSE '[]'::jsonb END) WITH ORDINALITY x(a, i)
WHERE l.vigente AND a->>'estado' = 'VERIFICADO' AND coalesce(a->>'ponto', '') <> '' AND coalesce(a->>'consequencia', 'ressalva') <> 'ressalva'""" + SEM_DERRUBADO + " GROUP BY 1, 2"
_SQL_LIDOS = "SELECT processo FROM \"{esq}\".laudos_v2 WHERE vigente AND coalesce((cobertura->>'docs_julgados')::int, 0) > 0"


def chance_do_acaso(k: int, n: int, p: float) -> float:
    """P(X ≥ k) com X ~ Binomial(n, p)."""
    return min(1.0, sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def cruzar(achados: list[tuple[str, str, int, int]], credor: dict[str, dict],
           vereditos: dict[str, tuple[str, str]] | None = None) -> list[dict]:
    """`achados` = (processo, ponto, maior grau, nº); `credor` = {processo: {cnpj, nome, pago}} de TODO processo periciado;
    `vereditos` = {processo: (veredito, justificativa)} da conferência."""
    from compliance_agent.laudos_painel import CONTRA
    ver = {p: v for p, (v, _m) in (vereditos or {}).items()}
    do_forn: dict[str, set[str]] = defaultdict(set)
    for p, x in credor.items():
        do_forn[x["cnpj"]].add(p)
    com: dict[str, set[str]] = defaultdict(set)
    par: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for p, ponto, grau, _n in achados:
        if p in credor:
            com[ponto].add(p)
            par[credor[p]["cnpj"], ponto][p] = int(grau or 0)
    out = []
    for (cnpj, ponto), ps in par.items():
        n, k = len(do_forn[cnpj]), len(ps)
        fora = len(credor) - n                            # a frequência é medida nos OUTROS fornecedores
        if k < MIN_PROCESSOS or not fora:
            continue
        base = (len(com[ponto]) - k + 1) / (fora + 2)     # suavizada: ponto raro não vira chance zero
        acaso = chance_do_acaso(k, n, base)
        if acaso > MAX_ACASO:
            continue
        out.append({"cnpj": cnpj, "fornecedor": credor[next(iter(ps))]["nome"], "ponto": ponto, "processos": k, "periciados": n,
                    "taxa": round(k / n, 4), "taxa_geral": round(base, 4), "acaso": acaso, 
                    "graves": sum(g >= 2 and ver.get(p) not in CONTRA for p, g in ps.items()), "rebaixados": sum(ver.get(p) in CONTRA for p in ps),
                    "pago": round(sum(credor[p]["pago"] for p in ps), 2),
                    "lista": sorted(({"processo": p, "grau": g, "pago": round(credor[p]["pago"], 2), "veredito": ver.get(p)} for p, g in ps.items()),
                                    key=lambda x: (-x["grau"], -x["pago"]))})
    return sorted(out, key=lambda x: (x["acaso"], -x["pago"]))


def credores(fonte: sqlite3.Connection, processos: set[str]) -> dict[str, dict]:
    """O credor pessoa jurídica, que não seja ente público, com mais OB PAGA em cada processo (SIAFE, régua da casa)."""
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.entidades_gov import eh_nao_fornecedor
    from compliance_agent.processo_da_ob import coluna
    soma: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    nomes: dict[str, str] = {}
    for proc, cred, nome, v in fonte.execute(f"SELECT {coluna(fonte)}, credor, max(nome_credor), sum(valor) FROM ob_orcamentaria_siafe "
                                             f"WHERE processo <> '' AND {ob_paga_sql(fonte)} GROUP BY 1, 2"):
        k, d = PID.chave_processo(proc), re.sub(r"\D", "", cred or "")
        if k in processos and len(d) == 14 and not eh_nao_fornecedor(nome or ""):
            soma[k][d] += float(v or 0)
            nomes[d] = nome or d
    return {p: {"cnpj": (d := max(x, key=lambda c: x[c])), "nome": nomes[d], "pago": x[d]} for p, x in soma.items()}


def listar() -> dict:
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.laudos_painel import _conectar, chaves_derrubadas, vereditos
    from compliance_agent.rotina_base import DATA
    con, esq = _conectar()
    try:
        achados = con.execute(_SQL.format(esq=esq), (chaves_derrubadas(con, esq),)).fetchall()
        lidos = {PID.chave_processo(r[0]) or r[0] for r in con.execute(_SQL_LIDOS.format(esq=esq)).fetchall()}
        ver = {PID.chave_processo(p) or p: v for p, v in vereditos(con, esq).items()}
    finally:
        con.close()
    fonte = sqlite3.connect(f"file:{DATA / 'compliance.db'}?mode=ro", uri=True, timeout=30)
    try:
        cred = credores(fonte, lidos)
    finally:
        fonte.close()
    textos = {p["id"]: (p["texto"], e["nome"]) for e in EIXOS for p in e["pontos"]}
    itens = [{**x, "ponto_texto": textos.get(x["ponto"], (x["ponto"], ""))[0], "eixo": textos.get(x["ponto"], ("", ""))[1]}
             for x in cruzar([(PID.chave_processo(p) or p, pt, g, n) for p, pt, g, n in achados], cred, ver)]
    return {"ok": True, "estado": "PENDENTE", "itens": itens, "total": len(itens), "fornecedores": len({x["cnpj"] for x in itens}),
            "processos_periciados": len(lidos), "processos_com_fornecedor": len(cred), "sem_fornecedor": len(lidos) - len(cred),
            "ressalva": RESSALVA, "fonte": "laudos vigentes do motor (PostgreSQL) × OB paga no SIAFE (compliance.db)"}


def do_fornecedor(cnpj: str, tudo: dict | None = None) -> dict:
    """O mesmo resultado só com a empresa pedida (raiz do CNPJ: matriz e filiais). `itens` vazio = nada acima do acaso no que
    já foi periciado, não «sem problema»."""
    raiz, r = re.sub(r"\D", "", cnpj or "")[:8], tudo or listar()
    itens = [x for x in r["itens"] if len(raiz) == 8 and x["cnpj"][:8] == raiz]
    return {**r, "itens": itens, "total": len(itens), "fornecedores": len({x["cnpj"] for x in itens})}


def em_texto(r: dict, limite: int = 8) -> str:
    """Resposta curta para conversa. Pura."""
    from compliance_agent.reporting.intel_base import moeda
    if not r["itens"]:
        return ("Nenhum problema repetido acima do acaso nos processos já periciados desta busca. Isso não quer dizer que não haja: "
                f"só {r['processos_com_fornecedor']} processos periciados têm fornecedor identificado.")
    linhas = [f"• {x['fornecedor']} (CNPJ {x['cnpj']}): regra não atendida «{x['ponto_texto']}» em {x['processos']} de {x['periciados']} processos "
              f"periciados; nos demais fornecedores, {100 * x['taxa_geral']:.0f}%. Pago nesses processos: R$ {moeda(x['pago'])}."
              for x in r["itens"][:limite]]
    resto = len(r["itens"]) - limite
    return "\n".join([*linhas, *([f"… e mais {resto} no painel, aba «Quem repete»."] if resto > 0 else []), r["ressalva"]])
