# -*- coding: utf-8 -*-
"""TAC × favorecimento — o que o papel do D.O. não mostra, as bases da casa cruzam.

Universo: os fornecedores pagos por Termo de Ajuste de Contas (`doerj_tac`, PDF integral do DOERJ). Para
cada um, resolve o CNPJ (registro do TCE-RJ; depois `socios_fornecedor`) e procura SINAIS POSITIVOS:

  doacao_eleitoral        a empresa (CNPJ) consta como doadora em `doacoes_eleitorais` — lícito, mas
                          relevante quando o candidato tem cargo no Estado; grau 🟡, 🔴 se ≥ R$ 50 mil
  doacao_socio            SÓCIO da empresa é doador (nome 3+ tokens corroborado pelos 6 dígitos do CPF
                          mascarado — regra do lex_conflito); 🟡, 🔴 se ≥ R$ 50 mil no conjunto
  agente_publico_no_qsa   sócio que é agente público (`agente_publico_societario`) — 🔴 se o órgão é da
                          saúde estadual (SES/FSERJ), 🟡 nos demais
  socio_comum             sócio presente em 2+ fornecedores de TAC (`socios_fornecedor`) — rede, 🟡
  capital_infimo          capital social < 1% da soma de TAC no período (`empresas_cadastro`) — 🟡
  fachada                 `fantasma_score`/`verificacao_sede_real` acusam fachada/fantasma — 🔴
  emergencia_recorrente   o mesmo fornecedor tem 3+ compras diretas por emergência (`compras_diretas_tcerj`) — 🟡

HONESTIDADE: CNPJ não resolvido = "não localizado", nunca "limpo"; ausência de sinal não é atestado.
Indício ≠ acusação; cada sinal carrega a evidência para conferência humana. Materializa `doerj_tac_sinal`.

    python -m tools.doerj_tac_favorecimento            # materializa + ranking
    python -m tools.doerj_tac_favorecimento --resumo   # só imprime
"""
from __future__ import annotations

import logging
import argparse
import json
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
from compliance_agent.database.datas_iso import expr_iso  # noqa: E402
from compliance_agent.dominio.pagamento import ob_paga_sql  # noqa: E402
from compliance_agent.nome_empresa import nome_empresa  # noqa: E402
from compliance_agent.reporting.intel_base import moeda  # noqa: E402

DB = _REPO / "data" / "compliance.db"
_STOP = {"LTDA", "ME", "EPP", "SA", "EIRELI", "EMPRESA", "DE", "DO", "DA", "DOS", "DAS", "E", "COMERCIO", "SERVICOS",
         "SERVICO", "CIA", "COMPANHIA", "GRUPO", "INDUSTRIA", "CONSTRUCOES", "CONSTRUTORA", "EMPRESARIAIS", "LTDA."}
DOACAO_FORTE = 50_000.0
ORGAOS_SAUDE = ("SAUDE", "SAÚDE", "FSERJ", "FUNDACAO SAUDE", "FUNDAÇÃO SAÚDE")


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", unicodedata.normalize("NFKD", (s or "").upper())
                           .encode("ascii", "ignore").decode()).split())


def tokens(nome: str, n: int = 2) -> list[str]:
    """Os N primeiros tokens distintivos (sem forma jurídica) — a chave de casamento por nome."""
    return [t for t in norm(nome).split() if len(t) >= 3 and t not in _STOP][:n]


def _like(col: str, toks: list[str]) -> str:
    return " AND ".join(f"{col} LIKE '%{t}%'" for t in toks) or "0"


def _parecidos(a: str, b: str) -> bool:
    """Para o credor pago no PRÓPRIO processo: tolera abreviação e erro de digitação, não outra empresa."""
    return bool(a and b) and (SequenceMatcher(None, a, b).ratio() >= 0.75 or (min(len(a), len(b)) >= 10 and (a in b or b in a)))


def _um_so(c: Counter) -> str | None:
    """O CNPJ mais citado, se todos são da mesma raiz (nome em duas raízes = homônimo: não se escolhe)."""
    return c.most_common(1)[0][0] if len({x[:8] for x in c}) == 1 else None


def empresas_dos_tacs(con: sqlite3.Connection, min_tac: int) -> list[dict]:
    """Fornecedores de TAC agrupados por EMPRESA: [{fornecedor, grafias, cnpj, n, soma}], do maior número de TACs ao menor.

    CNPJ só com prova: o nome é igual ao de um credor, contratado ou empresa da base, ou é o do credor pago pela OB no
    processo do TAC. Até 25/12/2026 valia a 1ª empresa com as DUAS primeiras palavras do nome: 147 de 730 CNPJs não eram
    do nome (27 fornecedores com o mesmo), e cada grafia contava como empresa. Nome diferente do credor só vale quando a OB
    paga o MESMO CNPJ em 3+ processos e 80% deles (a Bravo Engenharia é paga, em 190 de 199, no CNPJ da Bravo Assessoria)."""
    por_nome: dict[str, Counter] = defaultdict(Counter)
    for sql in ("SELECT fornecedor, cnpj, count(*) FROM contratos_tcerj GROUP BY 1, 2",
                "SELECT razao, cnpj, count(*) FROM socios_fornecedor GROUP BY 1, 2",
                "SELECT razao_social, cnpj, 1 FROM empresas",
                f"SELECT nome_credor, credor, count(*) FROM ob_orcamentaria_siafe WHERE {ob_paga_sql(con)} GROUP BY 1, 2"):
        try:
            for nome, doc, n in con.execute(sql):
                doc = re.sub(r"\D", "", str(doc or ""))
                if len(doc) == 14 and nome:
                    por_nome[nome_empresa(nome)][doc] += n
        except sqlite3.OperationalError as e:
            if "no such table" not in str(e):
                raise
    grupos: dict[str, dict] = {}
    for f, n, soma in con.execute("SELECT fornecedor, count(*), coalesce(sum(valor), 0) FROM doerj_tac WHERE fornecedor IS NOT NULL "
                                  "GROUP BY 1 ORDER BY 2 DESC"):
        g = grupos.setdefault(nome_empresa(f) or f, {"fornecedor": f, "grafias": [], "n": 0, "soma": 0.0, "publicados": Counter(), "pagos": Counter(), "credores": Counter()})
        g["grafias"].append(f)
        g["n"] += n
        g["soma"] += soma
    for f, doc, n in con.execute("SELECT fornecedor, cnpj, count(*) FROM doerj_tac WHERE fornecedor IS NOT NULL AND length(cnpj) = 14 GROUP BY 1, 2"):
        grupos[nome_empresa(f) or f]["publicados"][doc] += n
    try:
        for f, doc, nome, _ in con.execute("SELECT DISTINCT t.fornecedor, o.credor, o.nome_credor, t.processo FROM doerj_tac t JOIN ob_orcamentaria_siafe o "
                                        "ON o.processo = t.processo WHERE t.fornecedor IS NOT NULL AND length(o.credor) = 14 AND o.credor NOT GLOB '*[^0-9]*' "
                                        f"AND {ob_paga_sql(con, 'o')}"):
            k = nome_empresa(f) or f
            if not re.search(r"\bBANCO\b|CAIXA ECONOMICA", norm(nome)):     # crédito cedido: quem recebe é o banco
                grupos[k]["credores"][doc] += 1
            if _parecidos(k, nome_empresa(nome)):
                grupos[k]["pagos"][doc] += 1
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
    empresas: dict[str, dict] = {}
    for k, g in grupos.items():
        publicados, pagos, credores = g.pop("publicados"), g.pop("pagos"), g.pop("credores")
        dono, n_dono = credores.most_common(1)[0] if credores else (None, 0)
        g["cnpj"] = (_um_so(publicados) or _um_so(por_nome.get(k, Counter())) or _um_so(pagos)
                     or (dono if n_dono >= 3 and n_dono >= 0.8 * sum(credores.values()) else None))
        e = empresas.setdefault(g["cnpj"][:8] if g["cnpj"] else k, {**g, "grafias": [], "n": 0, "soma": 0.0})
        e["grafias"] += g["grafias"]
        e["n"] += g["n"]
        e["soma"] = round(e["soma"] + g["soma"], 2)
    return sorted((e for e in empresas.values() if e["n"] >= min_tac), key=lambda e: -e["n"])


def emergencias_por_empresa(con: sqlite3.Connection) -> dict[str, dict]:
    """Compras diretas por emergência de cada empresa (`nome_empresa`): processos, soma e anos. A tabela tem uma linha por
    ITEM, com o valor do processo repetido em todas (R$ 41 bi somados por linha, R$ 19,7 bi por processo)."""
    out: dict[str, dict] = {}
    for nome, valor, ano in con.execute(
            "SELECT fornecedor, max(valor), max(ano_processo) FROM compras_diretas_tcerj WHERE fornecedor IS NOT NULL AND (afastamento LIKE '%merg%' "
            "OR enquadramento_legal LIKE '%VIII%' OR enquadramento_legal LIKE '%inciso IV%') GROUP BY processo, fornecedor"):
        e = out.setdefault(nome_empresa(nome), {"n": 0, "soma": 0.0, "anos": []})
        e["n"] += 1
        e["soma"] = round(e["soma"] + (valor or 0), 2)
        e["anos"] = sorted({*e["anos"], ano} - {None})
    return out


def grau_agente(orgao: str | None) -> str:
    """🔴 só para a saúde ESTADUAL (SES/FSERJ — o contratante dos TAC); RioSaúde/Prefeitura é outra esfera → 🟡."""
    o = norm(orgao or "")
    if any(k in o for k in ("PREFEITURA", "RIOSAUDE", "MUNICIP", "CAMARA MUNICIPAL")):
        return "🟡"
    return "🔴" if any(norm(k) in o for k in ORGAOS_SAUDE) else "🟡"


def _doadores_por_nome(con: sqlite3.Connection) -> dict[str, list[tuple]]:
    """Doadores RJ com nome de 3+ tokens → [(candidato, cargo, partido, ano, valor, cpf_meio6)]."""
    out: dict[str, list[tuple]] = defaultdict(list)
    for nome, cand, cargo, part, ano, val, doc in con.execute(
            "SELECT nome_doador, nome_candidato, cargo_candidato, partido, substr(data_doacao,1,4), valor, cpf_cnpj_doador "
            "FROM doacoes_eleitorais WHERE uf='RJ'"):
        n = norm(nome)
        if len(n.split()) >= 3:
            out[n].append((cand, cargo, part, ano, val or 0.0, re.sub(r"\D", "", doc or "")[3:9]))
    return out


_RE_PERIODO = re.compile(r"per[ií]odo de (\d{2}/\d{2}/\d{4}) a (\d{2}/\d{2}/\d{4})", re.I)
JANELA_VENCIDO_DIAS = 45


def _iso(d: str) -> str:
    dd, mm, aa = d.split("/")
    return f"{aa}-{mm}-{dd}"


def periodos_dos_tacs(objetos) -> list[tuple[str, str]]:
    """(ini, fim) ISO dos períodos indenizados que o extrato declara ("no período de dd/mm/aaaa a dd/mm/aaaa")."""
    out = []
    for o in objetos:
        m = _RE_PERIODO.search(o or "")
        if m:
            out.append((_iso(m.group(1)), _iso(m.group(2))))
    return sorted(set(out))


def contrato_vencido_para_tac(contratos: list[tuple[str, str, float]], periodos: list[tuple[str, str]],
                              janela_dias: int = JANELA_VENCIDO_DIAS) -> dict | None:
    """O MECANISMO, datado (10/09/2026 — TUISE × HETO Melchiades: contrato até 13/01/2026, TAC desde 14/01/2026;
    AGILE × SEEDUC idem): o contrato vence e o serviço segue pago por indenização. Casa cada início de período
    de TAC com um contrato TCE-RJ do MESMO fornecedor cujo fim de vigência caiu até `janela_dias` antes.
    `contratos` = (vig_inicio ISO, vig_fim ISO, valor). Grau 🔴 quando não há NENHUM contrato vigente na data do
    TAC (o fornecedor ficou só na indenização); 🟡 quando outro contrato ainda vigia (pode ser outra unidade)."""
    from datetime import date
    if not contratos or not periodos:
        return None
    casos, sem_vigente = [], 0
    for ini, _fim in periodos:
        di = date.fromisoformat(ini)
        for a, b, v in contratos:
            db = date.fromisoformat(b)
            if 0 <= (di - db).days <= janela_dias:
                vigente = any(date.fromisoformat(x) <= di <= date.fromisoformat(y) for x, y, _ in contratos)
                casos.append({"tac_inicio": ini, "contrato_fim": b, "dias": (di - db).days, "valor_contrato": v, "outro_vigente": vigente})
                sem_vigente += 0 if vigente else 1
                break
    if not casos:
        return None
    return {"casos": casos, "grau": "🔴" if sem_vigente else "🟡", "n": len(casos), "sem_vigente": sem_vigente}


MIDIA_CACHE_DIAS = 7
MIDIA_ORCAMENTO_S = 480          # por rodada: a busca externa (~20 s cada) não pode impedir a tabela de sair (parada 5/12→25/12/2026)
_midia_gasto = [0.0]


def _midia_adversa_cache(con: sqlite3.Connection, alvo: str) -> dict | None:
    """Varredura de mídia adversa com cache em `midia_adversa_cache` (alvo → json, 7 dias). A fonte é
    externa e lenta (~20 s); sem cache o cruzador levaria 50 min só nisso."""
    from datetime import datetime, timedelta, timezone
    con.execute("CREATE TABLE IF NOT EXISTS midia_adversa_cache (alvo TEXT PRIMARY KEY, json TEXT, em TEXT)")
    row = con.execute("SELECT json, em FROM midia_adversa_cache WHERE alvo=?", (alvo,)).fetchone()
    agora = datetime.now(timezone.utc)
    if row:
        try:
            # vencida, ainda serve quando o orçamento da rodada acabou: a próxima renova
            if (agora - datetime.fromisoformat(row[1]) < timedelta(days=MIDIA_CACHE_DIAS) or _midia_gasto[0] >= MIDIA_ORCAMENTO_S):
                return json.loads(row[0])
        except ValueError:
            logging.getLogger(__name__).debug("doerj_tac_favorecimento.py:154: exceção ignorada (era except-pass mudo)", exc_info=True)
    if _midia_gasto[0] >= MIDIA_ORCAMENTO_S:
        return None
    t0 = time.monotonic()
    try:
        from compliance_agent.enrich.midia_adversa import varrer
        r = varrer(alvo, max_artigos=12)
    except (ImportError, OSError, ValueError):   # fonte externa/JSON: indisponível não derruba o cruzamento
        return None
    finally:
        _midia_gasto[0] += time.monotonic() - t0
    if not r.get("ok"):
        return None
    with con:
        con.execute("INSERT OR REPLACE INTO midia_adversa_cache VALUES (?,?,?)",
                    (alvo, json.dumps(r, ensure_ascii=False), agora.isoformat(timespec="seconds")))
    return r


_STOP_OBJ = {"TEM", "POR", "OBJETO", "INDENIZACAO", "PELA", "PRESTACAO", "SERVICOS", "SERVICO", "PARA", "PERIODO", "CONFORME",
             "SOLICITADO", "COMPROVADO", "ATRAVES", "APRESENTACAO", "NOTAS", "FISCAIS", "DEVIDAMENTE", "ATESTADAS", "CONTRATACAO",
             "EMPRESA", "ESPECIALIZADA", "FORNECIMENTO"}
_UG_DO_ORGAO = {"FUNDACAO SAUDE": "294200", "SECRETARIA DE ESTADO DE SAUDE": "290100", "SECRETARIA DE ESTADO DE EDUCACAO": "180100",
                "SEEDUC": "180100", "CORPO DE BOMBEIROS": "160100"}


def chaves_objeto(objeto: str | None, n: int = 3) -> list[str]:
    """Palavras que dizem O QUE foi pago ("APOIO TECNICO ASSISTENCIAL", "ALIMENTACAO"), sem o boilerplate do extrato
    e sem a unidade ("para UPA…")."""
    t = norm(objeto or "")
    t = re.split(r",|\bPARA (?:O |A )?[A-Z]", t)[0]
    return [w for w in re.findall(r"[A-Z]{4,}", t) if w not in _STOP_OBJ][:n]


def ug_do_orgao(orgao: str | None) -> str | None:
    o = norm(orgao or "")
    for k, ug in _UG_DO_ORGAO.items():
        if k in o:
            return ug
    return None


def previsto_no_pca(con: sqlite3.Connection, orgao: str | None, objeto: str | None) -> dict | None:
    """O serviço pago por TAC consta no Plano de Contratações Anual da unidade (siga_pca_itens)?"""
    ug, ks = ug_do_orgao(orgao), chaves_objeto(objeto)
    if not ug or not ks:
        return None
    try:
        r = con.execute("SELECT count(*), round(sum(vl_total),2), min(descricao), min(ano) FROM siga_pca_itens WHERE ug=? AND "
                        + " AND ".join("descricao LIKE ?" for _ in ks), [ug] + [f"%{k}%" for k in ks]).fetchone()
    except sqlite3.OperationalError:
        return None
    if not r or not r[0]:
        return None
    return {"ug": ug, "chaves": ks, "itens": r[0], "valor": r[1] or 0.0, "exemplo": (r[2] or "")[:120], "ano": r[3]}


def sinais_de(con: sqlite3.Connection, cnpj: str | None, fornecedor: str, n_tac: int, soma_tac: float,
              socios_por_nome: dict[str, set[str]], doadores: dict[str, list[tuple]] | None = None,
              periodos_tac: list[tuple[str, str]] | None = None, emergencia: dict | None = None) -> list[dict]:
    out: list[dict] = []
    toks = tokens(fornecedor)
    if cnpj:
        raiz = cnpj[:8]
        # contrato venceu → TAC no mês seguinte (o mecanismo da AGILE e da TUISE)
        if periodos_tac:
            from compliance_agent.vigencia import janelas_contratuais
            linhas = con.execute(
                "SELECT num_contratacao, vig_inicio, vig_fim, valor_contrato FROM contratos_tcerj WHERE replace(replace(replace(cnpj,'.',''),'/',''),'-','')=? "
                "AND vig_inicio LIKE '__/__/____' AND vig_fim LIKE '__/__/____'", (cnpj,)).fetchall()
            real = {n: (a.isoformat(), b.isoformat()) for n, (a, b) in janelas_contratuais(con, [r[0] for r in linhas if r[0]][:900]).items() if a and b}
            ctr = [(*real.get(n, (_iso(a), _iso(b))), float(v or 0)) for n, a, b, v in linhas]
            cv = contrato_vencido_para_tac(ctr, periodos_tac)
            if cv:
                c0 = cv["casos"][0]
                out.append({"sinal": "contrato_vencido_tac", "grau": cv["grau"],
                            "detalhe": f"{cv['n']} período(s) de TAC começam até {JANELA_VENCIDO_DIAS} dias após o fim de um contrato "
                                       f"TCE-RJ do próprio fornecedor (ex.: contrato até {c0['contrato_fim']} → TAC desde {c0['tac_inicio']}, "
                                       f"{c0['dias']} dia(s)); {cv['sem_vigente']} sem nenhum contrato vigente na data — o serviço seguiu por indenização",
                            "evidencia": cv})
        # sócio doador — nome 3+ tokens E os 6 dígitos do meio do CPF (mascarado na Receita) batendo
        if doadores:
            achados = []
            for nome, doc in con.execute("SELECT nome_socio, doc_socio FROM socios_receita WHERE cnpj_basico=?", (raiz,)):
                k = norm(nome)
                if k in doadores:
                    meio = re.sub(r"\D", "", doc or "")
                    ds = [d for d in doadores[k] if d[5] and d[5] == meio]
                    if ds:
                        achados.append((nome, ds))
            if achados:
                total = sum(d[4] for _, ds in achados for d in ds)
                det = "; ".join(f"{nome} → " + ", ".join(sorted({f'{d[0][:28]} ({d[1]}, {d[2]}, {d[3]})' for d in ds}))
                                for nome, ds in achados[:3])
                out.append({"sinal": "doacao_socio", "grau": "🔴" if total >= DOACAO_FORTE else "🟡",
                            "detalhe": f"{len(achados)} sócio(s) doador(es), {moeda(total)} (nome + CPF mascarado): {det}",
                            "evidencia": {"socios": [{"nome": n, "doacoes": [list(d) for d in ds]} for n, ds in achados]}})
        d = con.execute("SELECT nome_candidato, cargo_candidato, partido, substr(data_doacao,1,4), round(sum(valor),2) "
                        "FROM doacoes_eleitorais WHERE replace(replace(replace(cpf_cnpj_doador,'.',''),'/',''),'-','')=? "
                        "GROUP BY 1,2,3,4 ORDER BY 5 DESC LIMIT 8", (cnpj,)).fetchall()
        if d:
            total = sum(x[4] or 0 for x in d)
            out.append({"sinal": "doacao_eleitoral", "grau": "🔴" if total >= DOACAO_FORTE else "🟡",
                        "detalhe": f"doou {moeda(total)} a {len(d)} candidato(s): " +
                                   "; ".join(f"{x[0]} ({x[1]}, {x[2]}, {x[3]}) {moeda(x[4])}" for x in d[:4]),
                        "evidencia": {"doacoes": [list(x) for x in d]}})
        # agente público no QSA: a tabela é casada só pelo NOME — a identidade se decide pela régua única
        # (19/11/2026, `lex_conflito._identidade_socio_folha` → `identidade_pessoa`): só o sócio com CPF
        # conferido na folha acende o sinal; homônimo sai e sem CPF (ALERJ/folha municipal) não é sinal.
        from compliance_agent.lex_conflito import _identidade_socio_folha
        brutos = con.execute("SELECT nome_socio, cargo, vinculo, orgao, origem, doc_socio FROM agente_publico_societario "
                             "WHERE cnpj_basico=? LIMIT 20", (raiz,)).fetchall()
        selos = _identidade_socio_folha(con, [(x[0], x[5]) for x in brutos if x[4] == "folha_estado"])
        a = [x[:5] for x in brutos if selos.get((x[0], x[5]), ("",))[0] == "VERIFICADO"][:6]
        if a:
            grau = "🔴" if any(grau_agente(x[3]) == "🔴" for x in a) else "🟡"
            out.append({"sinal": "agente_publico_no_qsa", "grau": grau,
                        "detalhe": "; ".join(f"{x[0]} — {x[1] or '?'} ({x[2] or '?'}) em {x[3] or '?'} [{x[4]}, CPF conferido]" for x in a[:3]),
                        "evidencia": {"agentes": [list(x) for x in a]}})
        cap = con.execute("SELECT capital_social, porte_txt FROM empresas_cadastro WHERE cnpj_basico=?", (raiz,)).fetchone()
        if cap and cap[0] is not None and soma_tac > 0 and float(cap[0]) < 0.01 * soma_tac:
            out.append({"sinal": "capital_infimo", "grau": "🟡",
                        "detalhe": f"capital social {moeda(cap[0])} ({cap[1] or 'porte ?'}) para {moeda(soma_tac)} em TAC no período "
                                   f"({100 * float(cap[0]) / soma_tac:.2f}%)",
                        "evidencia": {"capital": cap[0], "porte": cap[1], "soma_tac": soma_tac}})
        f = con.execute("SELECT classificacao, score FROM fantasma_score WHERE replace(replace(replace(cnpj,'.',''),'/',''),'-','')=?",
                        (cnpj,)).fetchone()
        v = con.execute("SELECT veredito, score_suspeita FROM verificacao_sede_real WHERE replace(replace(replace(cnpj,'.',''),'/',''),'-','')=?",
                        (cnpj,)).fetchone()
        ruim = [x for x in ((f[0] if f else None), (v[0] if v else None)) if x and re.search(r"fachada|fantasma|inexist", str(x), re.I)]
        if ruim:
            out.append({"sinal": "fachada", "grau": "🔴", "detalhe": f"fantasma_score={f[0] if f else '—'} · sede_real={v[0] if v else '—'}",
                        "evidencia": {"fantasma": list(f) if f else None, "sede": list(v) if v else None}})
        socios = socios_por_nome.get(cnpj) or set()
        comuns = {s: outros for s in socios if len(outros := socios_por_nome["_por_socio"].get(s, set()) - {cnpj}) >= 1}
        if comuns:
            out.append({"sinal": "socio_comum", "grau": "🟡",
                        "detalhe": "; ".join(f"{s[:40]} também em {len(o)} outro(s) fornecedor(es) de TAC" for s, o in list(comuns.items())[:3]),
                        "evidencia": {"socios": {s: sorted(o) for s, o in comuns.items()}}})
    if cnpj or toks:
        # Portal SIGA (tools/siga_contratos): emergência como REGIME — "Dispensa - Especial" é o art. 24 IV/75 VIII
        try:
            sg = con.execute("SELECT count(*), sum(modalidade LIKE 'Dispensa - Especial%'), sum(modalidade LIKE 'Pregão%' OR modalidade LIKE 'Concorr%'), "
                             "round(sum(CASE WHEN modalidade LIKE 'Dispensa - Especial%' THEN valor END),2), count(DISTINCT orgao) FROM siga_contratos WHERE cnpj=?",
                             (cnpj,)).fetchone()
        except sqlite3.OperationalError:
            sg = None
        if sg and sg[0] and (sg[1] or 0) >= 3:
            share = (sg[1] or 0) / sg[0]
            out.append({"sinal": "emergencia_siga", "grau": "🔴" if (sg[1] >= 10 and share >= 0.5) else "🟡",
                        "detalhe": f"{sg[1]} de {sg[0]} contratações no SIGA são 'Dispensa - Especial' (emergência) = {moeda(sg[3] or 0)}, "
                                   f"{sg[2] or 0} por pregão/concorrência, {sg[4]} órgão(s)",
                        "evidencia": {"n": sg[0], "emergencia": sg[1], "competitivas": sg[2], "valor_emergencia": sg[3], "orgaos": sg[4]}})
        # o serviço pago por TAC estava no PCA da unidade: planejamento existiu, licitação não (tools/siga_pca)
        ot = con.execute("SELECT orgao, objeto FROM doerj_tac WHERE fornecedor=? AND objeto IS NOT NULL ORDER BY valor DESC LIMIT 1", (fornecedor,)).fetchone()
        pc = previsto_no_pca(con, ot[0], ot[1]) if ot else None
        if pc:
            out.append({"sinal": "previsto_no_pca", "grau": "🟡",
                        "detalhe": f"o objeto do TAC ({' '.join(pc['chaves'])}) consta no PCA {pc['ano']} da UG {pc['ug']}: {pc['itens']} item(ns) = "
                                   f"{moeda(pc['valor'])} (ex.: {pc['exemplo'][:80]}) — planejado, orçado e pago sem licitação",
                        "evidencia": pc})
        # registro ESTADUAL de sanções (Portal SIGA, tools/siga_sancoes): vigente = 🔴 se veda contratar
        try:
            sc = con.execute("SELECT enquadramento, data_efetivacao, orgao_apenador FROM siga_sancoes WHERE doc=? AND status='Vigente' "
                             f"ORDER BY {expr_iso('data_efetivacao')} DESC LIMIT 3", (cnpj,)).fetchall()
        except sqlite3.OperationalError:
            sc = []
        if sc:
            veda = any(re.search(r"INC\. IV|10\.520|156, INC\. III|8\.429|IMPEDI|INIDON", (e or "").upper()) for e, _, _ in sc)
            out.append({"sinal": "sancao_siga", "grau": "🔴" if veda else "🟡",
                        "detalhe": "; ".join(f"{e[:55]} ({o[:30]}, desde {d})" for e, d, o in sc),
                        "evidencia": {"sancoes": [list(x) for x in sc]}})
        # Cadastro de Empregadores do MTE (trabalho escravo) — fonte pública, tools/lista_suja_mte
        try:
            ls = con.execute("SELECT nome, inclusao FROM lista_suja_mte WHERE cnpj=? OR substr(cnpj,1,8)=? LIMIT 1",
                             (cnpj or "", (cnpj or "")[:8] or "x")).fetchone()
        except sqlite3.OperationalError:
            ls = None
        if ls:
            out.append({"sinal": "lista_suja_mte", "grau": "🔴",
                        "detalhe": f"consta no Cadastro de Empregadores do MTE (trabalho análogo ao de escravo): {ls[0][:60]}, inclusão {ls[1]}",
                        "evidencia": {"nome": ls[0], "inclusao": ls[1]}})
        # mídia adversa (GDELT + Google News RSS, sem chave) com cache de 7 dias por alvo — ~20 s por consulta,
        # por isso só para quem tem 5+ TACs ou R$ 1 mi+ (o resto entra quando vira Lex/dossiê)
        ma = _midia_adversa_cache(con, fornecedor) if (n_tac >= 5 or soma_tac >= 1_000_000) else None
        if ma and ma.get("n_adversos"):
            adv = ma["adversos"][:3]
            out.append({"sinal": "midia_adversa", "grau": "🟡",
                        "detalhe": f"{ma['n_adversos']} notícia(s) com termo de risco: " +
                                   "; ".join(f"{a.get('titulo','')[:70]} ({(a.get('data') or '')[:16]})" for a in adv),
                        "evidencia": {"adversos": adv, "fonte": ma.get("_fonte")}})
    if emergencia and emergencia["n"] >= 3:
        anos = emergencia["anos"] or ["?"]
        out.append({"sinal": "emergencia_recorrente", "grau": "🟡",
                    "detalhe": f"{emergencia['n']} compras diretas por emergência ({anos[0]}→{anos[-1]}) somando {moeda(emergencia['soma'])} — além dos {n_tac} TAC",
                    "evidencia": {"n": emergencia["n"], "soma": emergencia["soma"], "anos": [anos[0], anos[-1]]}})
    return out


def materializar(min_tac: int = 3) -> dict:
    con = sqlite3.connect(DB, timeout=120)
    con.execute("PRAGMA busy_timeout=120000")
    # as consultas por CNPJ limpo varriam a tabela inteira a cada fornecedor (0,7 s × 811, sem disputa de disco)
    for t, c in (("contratos_tcerj", "cnpj"), ("doacoes_eleitorais", "cpf_cnpj_doador")):
        con.execute(f"CREATE INDEX IF NOT EXISTS ix_{t}_doc_limpo ON {t}(replace(replace(replace({c},'.',''),'/',''),'-',''))")
    con.commit()
    _midia_gasto[0] = 0.0
    forns = empresas_dos_tacs(con, min_tac)
    emergencias = emergencias_por_empresa(con)
    # rede de sócios só entre os fornecedores de TAC (o que interessa é a ligação entre eles)
    socios_por_nome: dict = defaultdict(set)
    socios_por_nome["_por_socio"] = defaultdict(set)
    cnpjs = [e["cnpj"] for e in forns if e["cnpj"]]
    for cnpj in cnpjs:
        for (s,) in con.execute("SELECT socio_nome_norm FROM socios_fornecedor WHERE replace(replace(replace(cnpj,'.',''),'/',''),'-','')=?", (cnpj,)):
            if s and len(s) > 8:
                socios_por_nome[cnpj].add(s)
                socios_por_nome["_por_socio"][s].add(cnpj)
    # monta em tabela NOVA e troca no fim: o painel lê doerj_tac_sinal ao vivo e a montagem leva ~50 min
    con.executescript("""
        DROP TABLE IF EXISTS doerj_tac_sinal_novo;
        CREATE TABLE doerj_tac_sinal_novo (fornecedor TEXT, cnpj TEXT, n_tac INTEGER, soma_tac REAL, sinal TEXT, grau TEXT,
                                           detalhe TEXT, evidencia TEXT, gerado_em TEXT);
    """)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    doadores = _doadores_por_nome(con)
    n_sin, nao_res, por_sinal = 0, 0, Counter()
    # UMA transação por fornecedor, não uma para o laço inteiro: com a mídia adversa (~20 s por alvo, fonte
    # externa) o laço leva ~50 min, e um `with con:` em volta dele segurava o lock de ESCRITA do banco esse
    # tempo todo — o servidor e os outros crons batiam em 'database is locked' (12/09/2026).
    for e in forns:
        cnpj, n, soma = e["cnpj"], e["n"], e["soma"]
        if not cnpj:
            nao_res += 1
        periodos = periodos_dos_tacs(o for f in e["grafias"] for (o,) in con.execute("SELECT objeto FROM doerj_tac WHERE fornecedor=?", (f,)))
        emergencia = max((emergencias.get(nome_empresa(f), {"n": 0}) for f in e["grafias"]), key=lambda x: x["n"])
        sinais = sinais_de(con, cnpj, e["fornecedor"], n, soma, socios_por_nome, doadores, periodos_tac=periodos, emergencia=emergencia)
        n_sin += len(sinais)                 # por empresa: contado por grafia, o mesmo sinal valia 11
        por_sinal.update(s["sinal"] for s in sinais)
        # uma linha por GRAFIA, com os totais da empresa: o painel e o Lex procuram pelo nome como saiu no Diário
        for f in e["grafias"]:
            with con:
                if cnpj and not sinais:      # linha-âncora: o CNPJ resolvido fica materializado mesmo sem sinal
                    con.execute("INSERT INTO doerj_tac_sinal_novo VALUES (?,?,?,?,?,?,?,?,?)",
                                (f, cnpj, n, soma, "sem_sinal", "⚪", "nenhum cruzamento positivo — não é atestado", "{}", agora))
                for s in sinais:
                    con.execute("INSERT INTO doerj_tac_sinal_novo VALUES (?,?,?,?,?,?,?,?,?)",
                                (f, cnpj, n, soma, s["sinal"], s["grau"], s["detalhe"], json.dumps(s["evidencia"], ensure_ascii=False), agora))
                if not cnpj:
                    con.execute("INSERT INTO doerj_tac_sinal_novo VALUES (?,?,?,?,?,?,?,?,?)",
                                (f, None, n, soma, "cnpj_nao_localizado", "⚪", "nome sem par único nas bases e sem credor pago no processo — sem cruzamento possível",
                                 "{}", agora))
    with con:
        con.executescript("""
            DROP TABLE IF EXISTS doerj_tac_sinal;
            ALTER TABLE doerj_tac_sinal_novo RENAME TO doerj_tac_sinal;
            CREATE INDEX IF NOT EXISTS ix_dts_forn ON doerj_tac_sinal(fornecedor);
        """)
    con.close()
    return {"fornecedores": len(forns), "min_tac": min_tac, "cnpj_resolvido": len(forns) - nao_res, "sinais": n_sin, "por_sinal": dict(por_sinal)}


def resumo(top: int = 20) -> list[dict]:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
    # a tabela repete os sinais em cada grafia do nome: sem o DISTINCT, 11 grafias com 1 sinal passavam à frente de 6 sinais (25/12/2026)
    rows = con.execute(
        "SELECT min(fornecedor), cnpj, max(n_tac), max(soma_tac), group_concat(grau || ' ' || sinal, ' · '), "
        "sum(grau='🔴') vermelhos, count(*) n FROM (SELECT min(fornecedor) fornecedor, cnpj, max(n_tac) n_tac, max(soma_tac) soma_tac, sinal, "
        "min(grau) grau FROM doerj_tac_sinal WHERE sinal NOT IN ('cnpj_nao_localizado','sem_sinal') GROUP BY coalesce(cnpj, fornecedor), sinal) "
        "GROUP BY coalesce(cnpj, fornecedor) ORDER BY vermelhos DESC, n DESC, max(soma_tac) DESC LIMIT ?", (top,)).fetchall()
    con.close()
    return [dict(zip(("fornecedor", "cnpj", "n_tac", "soma_tac", "sinais", "vermelhos", "n"), r)) for r in rows]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--resumo", action="store_true")
    ap.add_argument("--min-tac", type=int, default=3)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    if not a.resumo:
        print(json.dumps(materializar(a.min_tac), ensure_ascii=False))
    for r in resumo(a.top):
        print(f"{r['vermelhos']}🔴 {r['n']} sinal | {r['n_tac']:3} TAC {moeda(r['soma_tac'] or 0):>16} | {r['fornecedor'][:40]:40} | {r['sinais']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
