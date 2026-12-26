"""obra_dentro_da_manutencao — obra ou reforma paga como manutenção predial, dentro da «verba variável» da nota mensal.

Origem (26/12/2026, processos de TAC da Fundação Saúde): Gomes & Pinho no HEER e no Rio Imagem, CWR no HEGV, JESBAN no HECC e RC no HTO
Baixada. A mensalidade tem uma parte fixa (equipe) e uma verba variável para conserto do mês; a obra entra nessa verba, sem projeto, sem
licitação própria e fatiada para caber no mês.

Sinais, todos do texto do processo:
  verba        a verba variável com BDI passa de 50% da nota (a conta equipe + verba = total tem de fechar no próprio documento)
  dividido     «o orçamento foi dividido em medições»
  percentuais  «cobrado nesta medição 45% do valor total», e se os percentuais seguidos fecham 100%
  sem_local    folha de serviço com o local em «?????»
  consigo      o preço «estimado» é o da própria contratada, sob outro nome do mesmo CNPJ

Grau: serviço fatiado (dividido ou percentuais) junto de outro sinal → forte; fatiado sozinho, dois outros sinais ou verba a partir de 75%
→ médio. Verba entre 50% e 75% sozinha não é achado: o contrato 390/2022 já nascia com 56%.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as P
from compliance_agent.padroes._comum import con_ro

ID = "obra_dentro_da_manutencao"
VERBA_SINAL, VERBA_EXTREMA = 0.50, 0.75

RX_OBJETO = re.compile(r"manuten\S*.{0,60}(?:predia|edifica|instala[çc])|(?:predia|edifica).{0,40}manuten|conserva\S+\s+predial", re.I | re.S)
_N = r"(\d{1,3}(?:\.\d{3})+,\d{2})"
_RX_VERBA_TOTAL = re.compile(rf"verba\s+vari[áa]vel\s*(?:\+|c/|com)\s*BDI\s*(?:R\$)?\s*{_N}\s*(total\s+mensal(?:\s+geral)?)?\s*(?:R\$)?\s*{_N}", re.I)
_RX_NOTA = re.compile(rf"VALOR\s+FIXO\s+DE\s+M[ÃA]O\s+DE\s+OBRA\W{{0,4}}(?:R\$)?\s*{_N}.{{0,900}}?TOTAL\s+(?:D[AO]\s+)?MEDI[ÇC][ÃA]O(?:\s+DO\s+M[ÊE]S)?\W{{0,4}}(?:R\$)?\s*{_N}",
                      re.I | re.S)
_RX_MDO = re.compile(rf"TOTAL\s+CONTRATADO\s+MDO\s*(?:R\$)?\s*{_N}", re.I)
_RX_NUM = re.compile(_N)
_RX_DIVIDIDO = re.compile(r"(?:or[çc]amento|servi[çc]os?|valor|obra)\b[^.;]{0,60}\bdividid[oa]s?\s+em\s+(?:\w+\s+)?medi[çc]", re.I)
_RX_PCT = re.compile(r"cobrad[oa]\s+(?:n?a\s+|nesta\s+)medi[çc][ãa]o(?:\s+de\s+[a-zç]+)?\s*(?:de\s+)?(\d{1,3})\s?%\s+do\s+valor", re.I)
_RX_SEM_LOCAL = re.compile(r"(?:manuten[çc][ãa]o|reforma|pintura|sala|setor|local)[^?.;]{0,40}\?{5,}", re.I)
_RX_COMPARA = re.compile(r"TOTAL\s+CONTRATADO\b.{0,200}?TOTAL\s+ESTIMADO\b", re.I | re.S)
_GENERICAS = {"CONSTRUCOES", "CONSTRUTORA", "ENGENHARIA", "SERVICOS", "COMERCIO", "MANUTENCAO", "PREDIAL", "REFORMAS", "EMPRESA", "GRUPO",
              "EMPREENDIMENTOS", "SOLUCOES", "LTDA", "EIRELI", "BRASIL", "RIO"}


def _verba(t: str):
    """(início, fim, verba, total) quando equipe + verba = total no próprio documento."""
    for m in _RX_VERBA_TOTAL.finditer(t):
        verba, total = P.num(m.group(1)), P.num(m.group(3))
        antes = [P.num(x) for x in _RX_NUM.findall(t[max(0, m.start() - 400):m.start()])]
        if 0 < verba < total and (m.group(2) or any(abs(total - verba - x) < 0.03 for x in antes)):
            yield m.start(), m.end(), verba, total
    for m in _RX_NOTA.finditer(t):
        equipe, total = P.num(m.group(1)), P.num(m.group(2))
        if 0 < equipe < total:
            yield m.start(), m.end(), round(total - equipe, 2), total
    for m in _RX_MDO.finditer(t):
        equipe, a, b = P.num(m.group(1)), max(0, m.start() - 200), m.end() + 200
        ns = [P.num(x) for x in _RX_NUM.findall(t[a:b])]
        total = next((x for x in sorted(ns, reverse=True) if any(abs(equipe + y - x) < 0.03 and y > 0 for y in ns)), None)
        if total and equipe:
            yield m.start(), b, round(total - equipe, 2), total


def de_pesquisa(titulo) -> bool:
    """Planilha juntada como pesquisa de preço: é de outro processo ou de outra empresa, e a verba dela não é a desta nota."""
    return bool(re.search(r"\bpesquisa|\bproposta|cota[çc]|mapa\s+de\s+pre[çc]o", str(titulo or ""), re.I))


def _marca(nome: str) -> str | None:
    """A palavra que distingue a empresa, sem espaço nem hífen («ENGE-WALL» = «ENGEWALL»)."""
    ps = [p for p in re.findall(r"[A-Z0-9]{4,}", re.sub(r"(?<=\w)-(?=\w)", "", P.norm(nome).upper())) if p not in _GENERICAS]
    return ps[0] if ps else None


def sinais(texto: str, nomes=()) -> list[dict]:
    """Sinais do documento. `nomes`: os nomes que o CNPJ pago já teve nas ordens bancárias."""
    out = []
    vs = [(v / tt, a, b, v, tt) for a, b, v, tt in _verba(texto) if v / tt > VERBA_SINAL]
    if vs:
        r, a, b, v, tt = max(vs)
        out.append({"tipo": "verba", "razao": round(r, 4), "verba": v, "total": tt, "trecho": P.trecho(texto, a, b, 0)})
    if m := _RX_DIVIDIDO.search(texto):
        out.append({"tipo": "dividido", "trecho": P.trecho(texto, m.start(), m.end())})
    ps = [m for m in _RX_PCT.finditer(texto) if 0 < int(m.group(1)) < 100]
    if ps:
        seq = [[ps[0]]]
        for m in ps[1:]:
            seq[-1].append(m) if m.start() - seq[-1][-1].end() < 120 else seq.append([m])
        melhor = max(seq, key=lambda s: (sum(int(x.group(1)) for x in s) == 100, len(s)))
        pct = [int(x.group(1)) for x in melhor]
        out.append({"tipo": "percentuais", "percentuais": pct, "fecha_100": sum(pct) == 100,
                    "trecho": P.trecho(texto, melhor[0].start(), melhor[-1].end(), 40)})
    if m := _RX_SEM_LOCAL.search(texto):
        out.append({"tipo": "sem_local", "trecho": P.trecho(texto, m.start(), m.end(), 40)})
    marcas = {x for n in nomes if (x := _marca(n))}
    if len(marcas) > 1 and (m := _RX_COMPARA.search(texto)):
        colado = re.sub(r"[^A-Z0-9]", "", P.norm(texto).upper())
        achadas = sorted(x for x in marcas if x in colado)
        if len(achadas) > 1:
            out.append({"tipo": "consigo", "nomes": achadas, "trecho": P.trecho(texto, m.start(), m.end())})
    return out


def grau(ss: list[dict]) -> str | None:
    tipos = {s["tipo"] for s in ss}
    fatiado = tipos & {"dividido", "percentuais"}
    if fatiado and tipos - fatiado:
        return "forte"
    if fatiado or len(tipos) > 1 or any(s.get("razao", 0) >= VERBA_EXTREMA for s in ss):
        return "medio"
    return None


_DIZ = {"verba": "a verba variável passa da metade da nota", "dividido": "o orçamento foi dividido em medições",
        "percentuais": "o mesmo serviço é cobrado em percentuais, mês a mês", "sem_local": "há folha de serviço sem o local",
        "consigo": "o preço estimado é o da própria contratada, com outro nome do mesmo CNPJ"}


def universo(con) -> list[str]:
    """Processos cujo objeto (ficha do SEI ou extrato de TAC) é manutenção predial."""
    fontes = ("SELECT numero_sei, coalesce(objeto,'') || ' ' || coalesce(resumo,'') FROM sei_ficha",
              "SELECT processo, coalesce(objeto,'') FROM doerj_tac WHERE processo IS NOT NULL")
    return sorted({P.tag_de(p) for q in fontes for p, t in con.execute(q) if p and RX_OBJETO.search(t)})


def _nomes_pagos(con, obs: list[dict]) -> set[str]:
    raizes = {str(o["credor"])[:8] for o in obs if len(str(o.get("credor") or "")) == 14}
    # ob-qualquer-status: só os nomes que a empresa já teve no SIAFE; não soma pagamento
    return {n for r in raizes for (n,) in con.execute(
        "SELECT DISTINCT nome_credor FROM ob_orcamentaria_siafe WHERE credor BETWEEN ? AND ?", (r + "0" * 6, r + "9" * 6)) if n}


def varrer(limite: int | None = None) -> dict:
    con = con_ro()
    try:
        tags = universo(con)
        pastas = P.pastas(tags)[: limite or None]
        obs = P.obs_pagas(con, [P.processo(p.name) for p in pastas])
        achados, cob = [], {"processos_do_objeto": len(tags), "no_acervo": len(pastas), "documentos_lidos": 0}
        for pasta in pastas:
            man, proc = P.manifesto(pasta), P.processo(pasta.name)
            if not man:
                continue
            nomes, por_tipo = _nomes_pagos(con, obs.get(proc, [])), {}
            for d in P.docs(man):
                t = P.ler(pasta, man, d)
                cob["documentos_lidos"] += 1
                for s in sinais(t, nomes):
                    if s["tipo"] == "verba" and de_pesquisa(d.get("titulo")):
                        continue
                    ja = por_tipo.get(s["tipo"])
                    if not ja or s.get("razao", 0) > ja.get("razao", 0) or s.get("fecha_100", False) > ja.get("fecha_100", False):
                        por_tipo[s["tipo"]] = {**s, "doc": P.numero_doc(d)}
            ss = list(por_tipo.values())
            if g := grau(ss):
                achados.append({"processo": proc, "grau": g, "sinais": [s["tipo"] for s in ss],
                                "prova": " | ".join(f"{s['doc']}: “{s['trecho']}”" for s in ss)[:1500],
                                "porque": "Obra ou reforma dentro da manutenção mensal: " + "; ".join(_DIZ[s["tipo"]] for s in ss) + "."})
    finally:
        con.close()
    P.completar_com_ob(achados)
    return P.resultado(ID, len(pastas), cob, achados, "texto do processo no SEI; ordens bancárias do SIAFE")
