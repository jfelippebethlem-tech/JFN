# -*- coding: utf-8 -*-
"""Mapa de perícia por tipo de processo (pedido 47 do dono): que regras e que pontos da perícia valem para cada tipo e o que não tem cobertura.

Sai do código e dos dados, não da memória de ninguém: os pontos vêm de `periciar.EIXOS`; a ligação ponto → regra, de `pericia_retorno.ASSUNTO`; o que
acende, de `sinal_regra` e dos detectores do E10; o tipo, do SIGA, do SIAFE, do Diário Oficial e da nota de empenho lida nos autos e, no que sobra, do que a
ordem bancária diz (`mapa_pericia_sinal`); o valor é só ordem bancária paga (`fatos.ob_paga_por_processo`). Um tipo por processo. Só leitura, sem IA.

    nice -n 15 .venv/bin/python -m tools.mapa_pericia_tipo <nota.md>
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from tools import mapa_pericia_sinal as S  # noqa: E402

SEM_TIPO = "Sem tipo identificado"
INDENIZA = "Indenização e exercício anterior"
_TRANSFERE = {"20", "22", "30", "31", "32", "35", "36", "40", "41", "42", "45", "46", "50", "60", "67", "70", "71", "72", "73", "74", "75", "76", "80"}
_AUXILIO = {"01", "03", "04", "05", "06", "08", "11", "12", "13", "16", "17", "46", "49", "94", "96"}
TIPOS = ("TAC", "Diária", "Folha, encargos e auxílios", "Convênio, parceria e repasse", "Emergencial", "Adesão a ata", "Aditivo e renovação", "Pregão",
         "Outras licitações", "Inexigibilidade", "Dispensa", INDENIZA, S.BOLSA, S.DIVIDA, S.ORGAO, S.UNIDADE, S.TRIBUTO, S.SENTENCA, S.TARIFA, S.TRANSPORTE,
         S.FORNECEDOR, SEM_TIPO)
# Ponto que não tem como ser avaliado no tipo. É JUÍZO, não medida: na dúvida o ponto fica (melhor sobrar cobrança que faltar).
_SEM_DISPUTA = ("C4", "C5", "C7", "J3")
NAO_SE_APLICA = {
    "TAC": ("C4", "C5", "C7", "P3", "P4", "J2", "J5"),
    "Diária": ("C1", "C4", "C5", "C6", "C7", "C8", "P1", "P2", "P3", "P4", "P5", "X1", "X3", "X7", "J1", "J2", "J3", "J5", "J6", "O4", "O8", "S1", "S2", "S3",
               "S5", "S6", "S7"),
    "Folha, encargos e auxílios": ("C1", "C4", "C5", "C6", "C7", "C8", "P1", "P2", "P3", "P4", "P5", "X1", "X3", "X7", "J1", "J2", "J3", "J5", "J6", "O4", "S1", "S2",
                                   "S3", "S5", "S6", "S7"),
    "Convênio, parceria e repasse": ("C6", "P3", "P4", "J3"),
    "Emergencial": ("C7",),
    "Adesão a ata": ("C7", "J2", "J3"),
    "Aditivo e renovação": ("C5", "C7", "J2", "J3"),
    "Pregão": ("J2", "J3"),
    "Outras licitações": ("J2", "J3"),
    "Inexigibilidade": _SEM_DISPUTA,
    "Dispensa": ("J3",),
    S.TARIFA: _SEM_DISPUTA,
    S.TRANSPORTE: _SEM_DISPUTA,
}
NAO_SE_APLICA |= {t: NAO_SE_APLICA[S.FOLHA] for t in S.SEM_CONTRATO if t not in NAO_SE_APLICA}


def pontos() -> dict[str, str]:
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
    return {p["id"]: p["texto"] for e in EIXOS if e["padrao"] for p in e["pontos"]}


def _emergencia(fundamento: str) -> bool:
    return bool(re.search(r"(?<!\d)24(?!\d)", fundamento) and re.search(r"\bIV\b", fundamento) or re.search(r"(?<!\d)75(?!\d)", fundamento) and re.search(r"\bVIII\b", fundamento)
                or "13.979" in fundamento or re.search(r"emergenc", fundamento, re.I))


def tipo(tac: bool = False, naturezas=(), modalidades=(), fundamentos=()) -> str:
    """O tipo do processo. TAC vence tudo; a natureza da despesa só decide o que não é compra; «não aplicável» não é modalidade."""
    mods, nats = " | ".join(m or "" for m in modalidades), [n for n in naturezas if re.fullmatch(r"\d{6}", n or "")]
    if tac or "Ajuste de Contas" in mods:
        return "TAC"
    if nats and all(n[4:] in ("14", "15") for n in nats):
        return "Diária"
    if nats and all(n[1] == "1" or n[2:4] == "90" and n[4:] in _AUXILIO for n in nats):
        return "Folha, encargos e auxílios"
    if nats and all(n[2:4] in _TRANSFERE for n in nats):
        return "Convênio, parceria e repasse"
    if any(_emergencia(f or "") for f in (*fundamentos, *modalidades)):
        return "Emergencial"
    for rx, nome in ((r"Ades[ãa]o", "Adesão a ata"), (r"Aditivo|Renova[çc][ãa]o", "Aditivo e renovação"), (r"Preg[ãa]o", "Pregão"),
                     (r"Concorr[êe]ncia|Tomada de|Convite|Regime|Concurso|RDC", "Outras licitações"), (r"Inexigibilidade|Credenciamento", "Inexigibilidade"),
                     (r"Dispensa|Pequenas Compras", "Dispensa")):
        if re.search(rx, mods, re.I):
            return nome
    if nats and all(n[4:] == "91" for n in nats):
        return S.SENTENCA
    if nats and all(n[4:] in ("91", "92", "93") for n in nats):
        return INDENIZA
    return SEM_TIPO


def classificar(con: sqlite3.Connection, tacs: set[str], cache_ne: dict) -> dict[str, str]:
    """{processo canônico: tipo}. O processo que paga herda natureza e modalidade do processo do empenho que ele liquida."""
    from compliance_agent.dominio.processo_id import chave_processo as chave
    from functools import lru_cache
    ch = lru_cache(maxsize=None)(lambda p: chave(p or "") or "")
    tac = {ch(p) for p in tacs} | {ch(p) for p, in con.execute("SELECT DISTINCT processo FROM doerj_tac")}
    nat, mod, fun, origem = defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set)
    for p, n in con.execute("SELECT DISTINCT processo, natureza FROM ne_siafe"):
        nat[ch(p)].add(n or "")
    for p, m, f in con.execute("SELECT DISTINCT processo, modalidade, fundamento FROM siga_contratos"):
        mod[ch(p)].add(m or "")
        fun[ch(p)].add(f or "")
    for tag, v in cache_ne.items():
        if v.get("mod"):
            mod[ch(tag)].add(v["mod"])
    # ob-qualquer-status: liga o processo que paga ao do empenho; o valor vem de `ob_paga_por_processo`
    for paga, emp, n in con.execute("SELECT DISTINCT o.processo, e.processo, e.natureza FROM ob_orcamentaria_siafe o JOIN nl_siafe n ON n.numero = o.nl AND "
                                    "n.ug_emitente = o.ug_emitente JOIN ne_siafe e ON e.numero = n.ne AND e.ug_emitente = n.ug_emitente"):
        nat[ch(paga)].add(n or "")
        origem[ch(paga)].add(ch(emp))
    out = {}
    for p in (set(nat) | set(mod) | tac | set(origem)) - {""}:
        # a modalidade do próprio processo vence a do processo do empenho
        fonte = [p] if mod[p] - {"", "Solicitação de Compra", "07 - Não Aplicável"} else [p, *sorted(origem[p] - {p})]
        out[p] = tipo(p in tac, sorted(nat[p]), [m for q in fonte for m in sorted(mod[q])], [f for q in fonte for f in sorted(fun[q])])
    return out


def _modalidades_do_siga(con: sqlite3.Connection, ch) -> tuple[dict, dict]:
    """Modalidade e fundamento por processo no SIGA inteiro, nas compras diretas do TCE-RJ e no PNCP. Um contrato pode trazer vários processos no campo."""
    mod, fun = defaultdict(set), defaultdict(set)
    for p, m, e in con.execute("SELECT DISTINCT processo, tipo_aquisicao, emergencial FROM contratos_siga"):
        for k in {ch(x) for x in re.split(r"[,;]", p or "")} - {""}:
            mod[k] |= {m or "", "Emergencial" if str(e) == "1" else ""}
    for p, m, f in con.execute("SELECT DISTINCT processo, afastamento, enquadramento_legal FROM compras_diretas_tcerj"):
        mod[ch(p)].add(m or "")
        fun[ch(p)].add(f or "")
    for p, m, f in con.execute("SELECT DISTINCT processo, modalidade, amparo_legal FROM pncp_certame_datas"):
        mod[ch(p)].add(m or "")
        fun[ch(p)].add(f or "")
    return mod, fun


def ordens_pagas(con: sqlite3.Connection, ch) -> tuple[dict[str, list], dict[str, set[str]]]:
    """({processo: [(classe da OB, valor)]}, {processo: processos de contratação que a OB liquida ou cita}), só OB paga. O processo sem OB própria fica com a do
    empenho dele e, sem empenho, com a que o cita na observação: a mesma ordem de `fatos.ob_paga_por_processo`."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.ob_processo import processo_da_observacao
    jur = {c: str(n or "") for t in ("empresas_min", "empresas_cadastro") for c, n in con.execute(f"SELECT cnpj_basico, natureza_cod FROM {t}")}
    proprias, empenho, citada, liga = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(set)
    for p, cred, nome, ug, fin, vinc, v, nat, pe, obs in con.execute(
            "SELECT o.processo, o.credor, o.nome_credor, o.ug_emitente, o.finalidade, o.vinculacao_pagamento, o.valor, e.natureza, e.processo, (SELECT b.observacao "
            "FROM ordens_bancarias b WHERE b.numero_ob = o.numero_ob AND b.ug_codigo = o.ug_emitente AND abs(b.valor - o.valor) < 0.01 LIMIT 1) "
            "FROM ob_orcamentaria_siafe o LEFT JOIN nl_siafe n ON n.numero = o.nl AND n.ug_emitente = o.ug_emitente "
            f"LEFT JOIN ne_siafe e ON e.numero = n.ne AND e.ug_emitente = n.ug_emitente WHERE {ob_paga_sql(con, 'o')}"):
        x = (S.classe_ob(cred, nome, nat or "", obs or "", ug, fin or "", vinc or "", v or 0.0, jur.get((cred or "")[:8], "")), float(v or 0.0))
        k, ke, kc = ch(p), ch(pe), ch(processo_da_observacao(obs, p)) if obs else ""
        for destino, q in ((proprias, k), (empenho, ke), (citada, kc)):
            if q:
                destino[q].append(x)
        if k:
            liga[k] |= {ke, kc} - {"", k}
    return {**citada, **empenho, **proprias}, liga


def pelo_pagamento(con: sqlite3.Connection, tipos: dict[str, str]) -> dict[str, str]:
    """O tipo de quem ficou «sem tipo»: despesa que não é compra, pela OB (a fundação que recebe do fundo tem «dispensa» no SIGA e é repasse); modalidade do próprio
    processo no SIGA; modalidade do contrato que a OB liquida ou cita; tarifa e fornecedor."""
    from functools import lru_cache
    from compliance_agent.dominio.processo_id import chave_processo as chave
    ch = lru_cache(maxsize=None)(lambda p: chave(p or "") or "")
    (mod, fun), (pagas, liga), out = _modalidades_do_siga(con, ch), ordens_pagas(con, ch), dict(tipos)

    def do_contrato(k: str) -> str:
        t = tipo(modalidades=sorted(mod.get(k, ())), fundamentos=sorted(fun.get(k, ())))
        return t if t != SEM_TIPO else tipos.get(k, SEM_TIPO)
    for p in set(pagas) | set(mod):
        if tipos.get(p, SEM_TIPO) != SEM_TIPO or not p:
            continue
        c = S.classe_do_processo(pagas.get(p, []))
        t = c if c and c not in (*S.COMPRA, S.TARIFA) else do_contrato(p)
        if t == SEM_TIPO:                                # duas contratações de modalidade diferente: não se sabe qual
            ditos = {do_contrato(q) for q in liga.get(p, ())} & set(S.COMPRA) - {S.FORNECEDOR, "TAC"}
            t = ditos.pop() if len(ditos) == 1 else c or SEM_TIPO
        if p in pagas or t != SEM_TIPO:
            out[p] = t
    return out


def cobertura(t: str, tipos: dict[str, str], acesos: dict[str, set[str]], assunto: dict, pts, graves: set[tuple[str, str]]) -> dict[str, dict]:
    """Por ponto: as regras do assunto e em quantos processos do tipo cada uma acende; «calada» = há regra e nenhuma acende no tipo."""
    n = Counter(r for p, rs in acesos.items() if tipos.get(p) == t for r in rs)
    out = {}
    for pt in pts:
        regras = {r: n[r] for r in assunto.get(pt, ())}
        out[pt] = {"estado": "sem regra" if not regras else "acende" if any(regras.values()) else "calada", "regras": regras,
                   "graves_sem_regra": sum(q == pt and tipos.get(p) == t for p, q in graves)}
    return out


def _acesos(con) -> dict[str, set[str]]:
    from compliance_agent.aplicacao.estagios import detectar as D
    from compliance_agent.dominio.processo_id import chave_processo as chave
    esq, out = D.esquema_vigente(), defaultdict(set)
    for d, r in con.execute(f'SELECT DISTINCT processo_dig, regra FROM "{esq}".sinal_regra').fetchall():
        out[chave(d) or d].add(r)
    for p, r in con.execute(
            f'SELECT DISTINCT p.d, e.regra_id FROM "{esq}".execucao_regra e JOIN "{esq}".achado a ON a.execucao_regra_id = e.id CROSS JOIN LATERAL '
            "(SELECT e.processo AS d UNION SELECT x->>'processo' FROM jsonb_array_elements(coalesce(e.resultado->'vinculo_processo'->'processos', '[]'::jsonb)) x) p "
            "WHERE a.status <> 'arquivado' AND a.estado IN ('INDICIO', 'INCERTO')").fetchall():
        if k := chave(p or ""):
            out[k].add(r)
    return out


def texto(tipos: dict[str, str], pago: dict[str, float], acesos: dict[str, set[str]], laudos: set[str], graves: set[tuple[str, str]], assunto: dict, tac_regras,
          pts: dict[str, str]) -> str:
    from compliance_agent.reporting.intel_base import moeda
    n, r, lidos = Counter(tipos.values()), Counter(), Counter(tipos.get(p, SEM_TIPO) for p in laudos)
    for p, v in pago.items():
        r[tipos.get(p, SEM_TIPO)] += v
    n[SEM_TIPO] += sum(p not in tipos for p in pago)
    ordem = sorted((t for t in TIPOS if n[t]), key=lambda t: -r[t])
    mapa = {t: cobertura(t, tipos, acesos, assunto, [p for p in pts if p not in NAO_SE_APLICA.get(t, ())], graves) for t in ordem}
    L = ["---", "tipo: nota", "tags: [jfn, pericia, mapa]", f"data: {date.today().isoformat()}", "---", "# Mapa de perícia por tipo de processo", "",
         "> GERADO por `tools/mapa_pericia_tipo.py`, não editar à mão. Regra acesa é indício a conferir, não acusação. Valor é só ordem bancária paga; "
         "não há número de processo nas ordens de antes de 2024.", "",
         "## 1. Tipos, do maior valor pago ao menor", "", "| Tipo | Processos | Pago por OB (R$) | Periciados | Pontos que valem | Com regra que acende | Regra calada | Sem regra |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for t in ordem:
        e = Counter(c["estado"] for c in mapa[t].values())
        L.append(f"| {t} | {_mil(n[t])} | {moeda(r[t])} | {_mil(lidos[t])} | {len(mapa[t])} | {e['acende']} | {e['calada']} | {e['sem regra']} |")
    nunca = [p for p in pts if not assunto.get(p)]
    L += ["", "## 2. Pontos sem regra de código em tipo nenhum (só a perícia olha)", "", *[f"- **{p}**: {pts[p]}." for p in nunca], "",
          "## 3. Por tipo", "", "Cada regra traz em quantos processos do tipo ela acende. «Grave sem regra» = laudos do tipo com achado grave no ponto que nenhuma regra pegou."]
    for t in ordem:
        cs = mapa[t]
        L += ["", f"### {t} (R$ {moeda(r[t])})", ""]
        if t == "TAC":
            m = Counter(x for p, rs in acesos.items() if tipos.get(p) == t for x in rs)
            L += ["Pagamento por termo de ajuste é grave por regra do dono: " + ", ".join(f"`{x}` {_mil(m[x])}" for x in tac_regras) + ".", ""]
        L += ["| Ponto | Regras que acendem | Grave sem regra |", "|---|---|---:|"]
        for p, c in cs.items():
            if c["estado"] == "acende":
                L.append(f"| {p} | {', '.join(f'`{x}` {_mil(q)}' for x, q in sorted(c['regras'].items(), key=lambda y: -y[1]) if q)} | {c['graves_sem_regra']} |")
        for rotulo, est in (("Regra existe e não acende neste tipo", "calada"), ("Sem regra (só a perícia)", "sem regra")):
            ps = sorted((p for p, c in cs.items() if c["estado"] == est), key=lambda p: -cs[p]["graves_sem_regra"])
            L += ["", f"**{rotulo}:** " + (", ".join(p + (f" ({cs[p]['graves_sem_regra']} grave(s))" if cs[p]["graves_sem_regra"] else "") for p in ps) or "nenhum") + "."]
        if t in NAO_SE_APLICA:
            L += ["", f"**Não se aplica:** {', '.join(NAO_SE_APLICA[t])}."]
    sem_ponto = sorted({x for rs in acesos.values() for x in rs} - {x for rs in assunto.values() for x in rs} - set(tac_regras))
    L += ["", "## 4. Limites", "", "- Um tipo por processo, na ordem: " + "; ".join(TIPOS) + ".",
          "- «Não se aplica» é juízo escrito no código (`NAO_SE_APLICA`), a confirmar pelo dono.",
          f"- «{SEM_TIPO}»: nem SIGA, empenho e autos, nem a ordem bancária dizem o que é. Não é o mesmo que irregular.",
          f"- «{S.FORNECEDOR}»: a ordem bancária paga empresa, mas nenhuma base traz a modalidade. É compra e pede perícia.",
          "- Não pedem perícia de contrato: " + "; ".join(S.SEM_CONTRATO) + ".",
          "- O processo sem ordem bancária própria aparece com o que o empenho dele pagou em outros processos, e esse valor também está no processo que pagou: a "
          "soma dos tipos conta as duas pontas e não é o total pago pelo Estado.",
          "- «Aditivo e renovação» só traz o processo que o SIGA cadastra como aditivo; o aditivo costuma correr no processo da própria contratação. A cobertura dele está nos pontos P3, J4 e J5 de cada tipo.",
          "- Regra calada pode ser tipo limpo, falta de texto lido ou regra que não alcança o tipo: o mapa não distingue.",
          f"- Regras acesas que falam da unidade ou do fornecedor, não do processo, e por isso fora dos pontos (S1, S3 e S6 podem ter sinal delas): {', '.join(f'`{x}`' for x in sem_ponto) or 'nenhuma'}."]
    return "\n".join(L) + "\n"


def _mil(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    from compliance_agent import pericia_retorno as R
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.collectors.arquivos import caminho_db, dir_dados
    from compliance_agent.dominio.processo_id import chave_processo as chave
    from compliance_agent.fluxo import fila
    pg = fila.conectar()
    try:
        acesos, tacs = _acesos(pg), {p for p, in pg.execute("SELECT processo FROM public.tac_alvo").fetchall()}
        laudos = {chave(x["processo"]) or x["processo"] for x in R.ler(pg)[0]}
    finally:
        pg.close()
    con = sqlite3.connect(f"file:{caminho_db()}?mode=ro", uri=True, timeout=120)
    try:
        cache = json.loads((dir_dados() / "padroes" / "_cache_ne_carona.json").read_text(encoding="utf-8"))
        tipos = pelo_pagamento(con, classificar(con, tacs, cache))
        pago = defaultdict(float)
        for p, (v, _) in E8.ob_paga_por_processo(con).items():
            pago[chave(p) or p] += v
    finally:
        con.close()
    ret = json.loads((dir_dados() / "pericia_retorno.json").read_text(encoding="utf-8"))
    graves = {(chave(x["processo"]) or x["processo"], x["ponto"]) for x in ret["sem_regra"]}
    Path(args[0]).write_text(texto(tipos, pago, acesos, laudos, graves, R.ASSUNTO, R.TAC, pontos()), encoding="utf-8")
    print(f"mapa_pericia_tipo: {len(tipos)} processos classificados, {len(pago)} com OB paga")
    return 0


if __name__ == "__main__":
    sys.exit(main())
