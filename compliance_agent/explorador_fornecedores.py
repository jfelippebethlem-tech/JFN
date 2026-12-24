"""EXPLORADOR DE FORNECEDORES: uma linha por empresa (raiz do CNPJ) com tudo o que a base cruza sobre ela.

Dono, 24/12/2026: «melhore a aba fornecedores, queremos todos os filtros possíveis», «mais inovações, cruzamentos de
dados». A aba só tinha uma caixa de busca. Aqui sai a matriz inteira; o filtro e a combinação são feitos na tela.
Dinheiro = Ordem Bancária paga (`ob_paga_sql`). O que a base não tem fica None (a tela diz «sem dado»), nunca 0 nem «não».
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
# Região Metropolitana do Rio: LC RJ 184/2018, art. 1º §1º (22 municípios); a capital fica à parte
METROPOLITANA = {"BELFORD ROXO", "CACHOEIRAS DE MACACU", "DUQUE DE CAXIAS", "GUAPIMIRIM", "ITABORAI", "ITAGUAI", "JAPERI", "MAGE",
                 "MARICA", "MESQUITA", "NILOPOLIS", "NITEROI", "NOVA IGUACU", "PARACAMBI", "PETROPOLIS", "QUEIMADOS", "RIO BONITO",
                 "SAO GONCALO", "SAO JOAO DE MERITI", "SEROPEDICA", "TANGUA"}
_SEM_LICITAR = re.compile(r"INEXIGIBILIDADE|DISPENSA|INAPLICABILIDADE|13\.979")
_COMPETIU = re.compile(r"PREGAO|CONCORRENCIA|TOMADA DE PRECOS|CONVITE|REGIME DIFERENCIADO")
CAMPOS = ("raiz", "cnpj", "nome", "anos", "governos", "obs", "de", "ate", "ug", "parte_ug", "orgaos", "dezembro", "maior_ob",
          "uf", "cidade", "regiao", "porte", "tipo", "capital", "situacao", "abertura", "dias_1a_ob", "socios", "socio_novo",
          "socio_servidor", "socio_doador", "socio_comum", "vizinhas", "sede", "tacs", "tac_pago", "contratos", "sem_licitar",
          "sancao", "pago_em_sancao", "laudos", "graves", "prefeitura", "cnpjs", "pagadores", "dirigente_servidor")


_SOCIO = re.compile(r"^(SOCIO|TITULAR|SOCIEDADE CONSORCIADA)")   # diretor, presidente e conselheiro dirigem, não são donos


def _n(s) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", str(s or "")) if not unicodedata.combining(c)).upper().split())


def _iso(s) -> str | None:
    d = re.sub(r"\D", "", str(s or ""))[:8]
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if len(d) == 8 and "1900" < d[:4] < "2100" else None


def _regiao(uf: str | None, cidade: str | None) -> str | None:
    if not uf:
        return None
    if uf != "RJ":
        return "Fora do estado"
    c = _n(cidade)
    return "Capital" if c == "RIO DE JANEIRO" else "Região metropolitana" if c in METROPOLITANA else "Interior do estado" if c else None


def _tipo(natureza: str | None) -> str | None:
    if str(natureza or "")[:3] in ("201", "203"):
        return "Estatal"                             # empresa pública e sociedade de economia mista
    return {"2": "Empresa", "3": "Sem fins lucrativos", "1": "Órgão público"}.get(str(natureza or "")[:1], "Outros") if natureza else None


def _pagamentos(con: sqlite3.Connection) -> tuple[dict[str, dict], list[int], list[dict]]:
    from compliance_agent.cruzamentos_intel import _SQL_NAO_PUBLICO
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.recorte import governos
    govs = [g for g in governos() if g["de"] <= date.today().isoformat()]
    ate = [(g.get("ate") or "9999") for g in govs]
    por: dict[str, dict] = {}
    for credor, nome, ug, dia, valor, processo in con.execute(
            "SELECT credor, nome_credor, ug_emitente, data_emissao_iso, valor, processo FROM ob_orcamentaria_siafe "
            f"WHERE {ob_paga_sql(con)} AND length(credor)=14 AND valor>0 AND data_emissao_iso IS NOT NULL AND {_SQL_NAO_PUBLICO}"):
        e = por.setdefault(credor[:8], {"cnpjs": Counter(), "nomes": {}, "ugs": Counter(), "dias": Counter(), "maior": 0.0, "n": 0,
                                        "govs": [0.0] * len(govs), "procs": set()})
        e["cnpjs"][credor] += valor
        e["nomes"][credor] = nome
        e["ugs"][ug] += valor
        e["dias"][dia] += valor
        e["maior"] = max(e["maior"], valor)
        e["n"] += 1
        if processo:
            e["procs"].add(processo)
        g = next((i for i, a in enumerate(ate) if dia <= a), None)
        if g is not None:
            e["govs"][g] += valor
    anos = sorted({int(d[:4]) for e in por.values() for d in e["dias"]})
    return por, anos, [{"id": g["id"], "rotulo": g["rotulo"]} for g in govs]


def _socios(con: sqlite3.Connection, raizes: set[str]) -> dict[str, dict]:
    quadro: dict[str, list] = defaultdict(list)
    onde: dict[tuple, set] = defaultdict(set)
    for r, nome, doc, entrada, qualif in con.execute("SELECT cnpj_basico, nome_norm, doc_socio, data_entrada, qualificacao_txt FROM socios_receita"):
        if r not in raizes:
            continue
        quadro[r]                                    # tem quadro na Receita, ainda que só de dirigentes
        if not _SOCIO.match(_n(qualif)):
            continue
        chave = (_n(nome), re.sub(r"\D", "", doc or ""))
        quadro[r].append((chave, _iso(entrada)))
        if len(chave[1]) >= 6:                       # só o nome é homônimo: exige também os dígitos do documento
            onde[chave].add(r)
    doadores = {(_n(n), d[3:9]) for d, n in con.execute(
        "SELECT cpf_cnpj_doador, nome_doador FROM doacoes_eleitorais WHERE length(cpf_cnpj_doador)=11")}
    return {r: {"n": len(xs), "novo": max((d for _, d in xs if d), default=None),
                "doador": any(k in doadores for k, _ in xs),
                "comum": len(set().union(*(onde.get(k, set()) for k, _ in xs)) - {r})} for r, xs in quadro.items()}


def _sancoes(con: sqlite3.Connection, raizes: set[str]) -> dict[str, list[tuple[bool, str, str]]]:
    """{raiz: [(impede contratar com o Estado do RJ, de, até)]} pela régua da casa (`sancao_abrangencia`): sanção de outro
    ente sem alcance aqui, multa e advertência não são impedimento."""
    from compliance_agent.sancao_abrangencia import classificar_sancao, detalhar
    por: dict[str, list] = defaultdict(list)
    fab, con.row_factory = con.row_factory, sqlite3.Row
    try:
        for (doc,) in con.execute("SELECT DISTINCT cpf_cnpj FROM sancoes_federais WHERE length(cpf_cnpj)=14").fetchall():
            for s in detalhar(doc, con)["sancoes"] if doc[:8] in raizes else ():
                de, ate = (s["vigencia"].split("→") + [""])[:2]
                por[doc[:8]].append((bool(s["veda_alvo"]) and bool(_iso(de)), _iso(de) or "", _iso(ate) or "9999-12-31"))
        for doc, texto, status, dia in con.execute("SELECT doc, enquadramento, status, data_efetivacao FROM siga_sancoes WHERE length(doc)=14").fetchall():
            d = re.sub(r"\D", "", dia or "")
            de = f"{d[4:8]}-{d[2:4]}-{d[:2]}" if len(d) == 8 else ""
            if doc[:8] in raizes:                    # o SIGA não informa o fim: «Decorrido» só diz que já acabou
                por[doc[:8]].append((classificar_sancao(texto, texto)["abrangencia"] != "nenhuma" and status == "Vigente", de,
                                     "9999-12-31" if status == "Vigente" else ""))
    finally:
        con.row_factory = fab
    return por


def _laudos() -> dict[str, bool]:
    """{processo com laudo: achado grave}. O rebaixado ou contestado na conferência não é grave. Sem o banco do motor a exceção sobe: laudo ausente não vira «nenhum laudo»."""
    from compliance_agent import laudos_painel as LP
    from compliance_agent.dominio.processo_id import chave_processo
    return {chave_processo(x["processo"]) or x["processo"]: (x["grau_global"] or 0) >= 2 and x["veredito"] not in LP.CONTRA
            for x in LP.listar()}


def montar(con: sqlite3.Connection, laudos: dict[str, bool], tacs: dict[str, dict], hoje: str) -> dict:
    from compliance_agent.dominio.processo_id import chave_processo
    from compliance_agent.ugs import orgao_atual
    por, anos, govs = _pagamentos(con)
    raizes = set(por)
    cad = {r[0]: r[1:] for r in con.execute("SELECT cnpj_basico, porte_txt, natureza_cod, capital_social, razao_social FROM empresas_cadastro")}
    rec = {r[0]: r[1:] for r in con.execute("SELECT cnpj, situacao, data_abertura FROM empresas WHERE cnpj IS NOT NULL")}
    matriz = {c[:8]: v for c, v in rec.items() if c[8:12] == "0001"}
    ende: dict[str, tuple] = {}
    predio: dict[str, set] = defaultdict(set)
    for cnpj, norm, cidade, uf in con.execute("SELECT cnpj, endereco_norm, municipio, uf FROM endereco_fornecedor"):
        ende[cnpj] = (norm if len(norm or "") > 15 else None, cidade, uf)
        if ende[cnpj][0] and cnpj[:8] in raizes:
            predio[norm].add(cnpj[:8])
    ende_raiz = {c[:8]: v for c, v in ende.items()}
    socios, sancoes = _socios(con, raizes), _sancoes(con, raizes)
    servidor: dict[bool, set[str]] = {True: set(), False: set()}
    for cnpj, qualif in con.execute("SELECT cnpj, qualificacao FROM socios_fornecedor WHERE socio_servidor=1"):
        servidor[bool(_SOCIO.match(_n(qualif)))].add(cnpj[:8])
    sede = {r[0][:8]: r[1] for r in con.execute("SELECT cnpj, veredito FROM verificacao_sede_real WHERE apuravel=1")}
    pref = {r[0]: r[1] for r in con.execute("SELECT substr(credor_documento,1,8), SUM(pago) FROM pcrj_despesa "
                                            "WHERE length(credor_documento)=14 GROUP BY 1")}
    siga: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])
    for cnpj, tipo, valor in con.execute("SELECT cnpj, tipo_aquisicao, valor_contrato FROM contratos_siga "
                                         "WHERE length(cnpj)=14 AND COALESCE(status,'')<>'Cancelado'"):
        t, s = _n(tipo), siga[cnpj[:8]]
        s[0] += 1
        if _SEM_LICITAR.search(t):
            s[1] += float(valor or 0)
        elif _COMPETIU.search(t) or "ADESAO" in t:
            s[2] += float(valor or 0)
    ugs = sorted({x for e in por.values() for u in e["ugs"] for x in (u, orgao_atual(u))})
    n_ug = {u: i for i, u in enumerate(ugs)}
    linhas = []
    for raiz, e in por.items():
        cnpj = e["cnpjs"].most_common(1)[0][0]
        total = sum(e["dias"].values())
        porte, nat, capital, razao = cad.get(raiz, (None,) * 4)
        situacao = (matriz.get(raiz) or rec.get(cnpj) or (None,))[0]
        abertura = matriz.get(raiz, (None, None))[1]       # a data da filial não é a idade da empresa
        norm, cidade, uf = ende.get(cnpj) or ende_raiz.get(raiz) or (None,) * 3
        orgs = Counter()                                    # a UG extinta soma na sucessora: troca de código não é órgão novo
        for u, v in e["ugs"].items():
            orgs[orgao_atual(u)] += v
        ug, v_ug = orgs.most_common(1)[0]
        de, ate, abre = min(e["dias"]), max(e["dias"]), _iso(abertura)
        por_ano = Counter()
        for d, v in e["dias"].items():
            por_ano[int(d[:4])] += v
        s, sig, tac = socios.get(raiz), siga.get(raiz), tacs.get(raiz) or {}
        punida = sancoes.get(raiz, [])
        faixas = [(a, b) for impede, a, b in punida if impede]
        ch = {chave_processo(p) or p for p in e["procs"]} & laudos.keys()
        linhas.append([
            raiz, cnpj, razao or e["nomes"][cnpj], [round(por_ano.get(a, 0), 2) for a in anos], [round(v, 2) for v in e["govs"]],
            e["n"], de, ate, n_ug[ug], round(v_ug / total, 4), len(orgs),
            round(sum(v for d, v in e["dias"].items() if d[5:7] == "12") / total, 4), round(e["maior"], 2),
            uf or None, cidade or None, _regiao(uf, cidade), porte, _tipo(nat), capital,
            _n(situacao).capitalize() or None, abre, (date.fromisoformat(de) - date.fromisoformat(abre)).days if abre else None,
            s and s["n"], s and s["novo"], raiz in servidor[True] if s else None, s and s["doador"], s and s["comum"],
            len(predio[norm] - {raiz}) if norm else None, sede.get(raiz),
            tac.get("tacs", 0), tac.get("pago", 0), sig[0] if sig else None,
            round(sig[1] / (sig[1] + sig[2]), 4) if sig and sig[1] + sig[2] > 0 else None,
            "impedida hoje" if any(a <= hoje <= b for a, b in faixas) else "já foi impedida" if faixas else "outra sanção" if punida else None,
            round(sum(v for d, v in e["dias"].items() if any(a <= d <= b for a, b in faixas)), 2),
            len(ch), sum(laudos[c] for c in ch), round(pref.get(raiz) or 0, 2), len(e["cnpjs"]),
            [[n_ug[u], round(v, 2)] for u, v in e["ugs"].most_common()], raiz in servidor[False] if s else None])
    linhas.sort(key=lambda x: -sum(x[3]))
    return {"ok": True, "campos": CAMPOS, "anos": anos, "governos": govs, "ugs": ugs, "linhas": linhas, "gerado_em": hoje}


def explorador() -> dict:
    from compliance_agent import tac_pago
    from compliance_agent.cruzamentos_intel import _ro
    from compliance_agent.ugs import nome_canonico
    con = _ro(None)
    try:
        d = montar(con, _laudos(), tac_pago.por_empresa(con)["empresas"], date.today().isoformat())
    finally:
        con.close()
    d["ugs"] = [[u, nome_canonico(u) or u] for u in d["ugs"]]
    return d


if __name__ == "__main__":
    r = explorador()
    print(len(r["linhas"]), "empresas ·", len(json.dumps(r, ensure_ascii=False)) // 1000, "KB")
    for i, campo in enumerate(CAMPOS):
        xs = [x[i] for x in r["linhas"]]
        print(f"{campo:15} com dado {sum(x is not None for x in xs):6}  ex.: {next((x for x in xs if x), None)}")
