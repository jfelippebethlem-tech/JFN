# -*- coding: utf-8 -*-
"""Mapa de perícia por tipo de processo (pedido 47 do dono): que regras e que pontos da perícia valem para cada tipo e o que não tem cobertura.

Sai do código e dos dados, não da memória de ninguém: os pontos vêm de `periciar.EIXOS`; a ligação ponto → regra, de `pericia_retorno.ASSUNTO`; o que
acende, de `sinal_regra` e dos detectores do E10; o tipo, do SIGA, do SIAFE, do Diário Oficial e da nota de empenho lida nos autos; o valor é só ordem
bancária paga (`fatos.ob_paga_por_processo`). Um tipo por processo, na ordem de `TIPOS`. Só leitura, sem IA.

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
SEM_TIPO = "Sem tipo identificado"
INDENIZA = "Indenização, exercício anterior e sentença"
_TRANSFERE = {"20", "22", "30", "31", "32", "35", "36", "40", "41", "42", "45", "46", "50", "60", "67", "70", "71", "72", "73", "74", "75", "76", "80"}
_AUXILIO = {"01", "03", "04", "05", "06", "08", "11", "12", "13", "16", "17", "46", "49", "94", "96"}
TIPOS = ("TAC", "Diária", "Folha, encargos e auxílios", "Convênio, parceria e repasse", "Emergencial", "Adesão a ata", "Aditivo e renovação", "Pregão",
         "Outras licitações", "Inexigibilidade", "Dispensa", INDENIZA, SEM_TIPO)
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
}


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
          f"- «{SEM_TIPO}»: o SIGA, o empenho e os autos lidos na VM-1 não trazem a modalidade. Não é o mesmo que irregular.",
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
        tipos = classificar(con, tacs, cache)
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
