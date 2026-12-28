# -*- coding: utf-8 -*-
"""Achados avaliados por CÓDIGO (sem LLM, sem cota) — o que o JFN encontrou num recorte de órgão ou fornecedor.

Pedido do dono (29/11/2026): o painel tem de AVISAR os achados e as correlações, não só mostrar tabela; todo
recorte vem por data ou por governo. Cada achado é uma frase humana com o número, a fonte, a cobertura do período
(COMPLETO / PARCIAL / INDISPONIVEL — `compliance_agent.recorte`) e o natureza: FATO (conta da fonte) ou INDÍCIO
(correlação que pede diligência; indício ≠ acusação). Número só da fonte (OB pela regra única `_ob_paga`, SIAFE).

    from compliance_agent.achados import achados
    achados(con, "orgao", "296100", governo="castro")
"""
from __future__ import annotations

import re
import sqlite3
import time
from datetime import date
from pathlib import Path

from compliance_agent import recorte as R
from compliance_agent.cruzamentos_intel import _ob_paga
from compliance_agent.entidades_gov import eh_nao_fornecedor
from compliance_agent.reporting.intel_base import moeda
from compliance_agent.sancao_abrangencia import classificar_sancao, detalhar

FONTE_OB = "SIAFE-Rio · Ordem Bancária paga"
CNPJ14 = "length(replace(replace(replace(credor,'.',''),'/',''),'-','')) = 14"
CASOS = Path.home() / "vault" / "casos"


def _brl(v: float) -> str:
    return f"R$ {moeda(v)}"


def _bi(v: float) -> str:
    if v >= 1e9:
        return f"R$ {moeda(v / 1e9)} bi"
    if v >= 1e6:
        return f"R$ {moeda(v / 1e6)} mi"
    return _brl(v)


def _pct(x: float) -> str:
    return f"{x:.1f}%".replace(".", ",")


def _n(k: int) -> str:
    return f"{k:,}".replace(",", ".")


def _dt(iso: str | None) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else "o início da base"


def _dig(s) -> str:
    return re.sub(r"\D", "", str(s or ""))



def _paga(con) -> str:
    return _ob_paga(con)


def _publicos(con) -> set[str]:
    """Raízes de CNPJ da administração pública (fonte única: credor_generico)."""
    from compliance_agent.credor_generico import raizes_publicas
    return raizes_publicas(con)


def nome_orgao(con, ug: str, ano: int | None = None) -> str:
    """Nome do órgão NO PRÓPRIO REGISTRO e na data dele (dono 29/11: UG sem dicionário). Ordem: tabela única de UGs
    → unidade do contrato SIGA com esse código no ano (ou o mais recente) → o código. (Até 22/12/2026 caía no órgão SUPERIOR.)"""
    from compliance_agent import ugs
    if ug in ugs._curadoria():
        return ugs.nome_canonico(ug)
    tem_siga = con.execute("SELECT 1 FROM sqlite_master WHERE name = 'contratos_siga'").fetchone()
    r = con.execute("SELECT unidade FROM contratos_siga WHERE cod_ug = ? AND unidade IS NOT NULL "
                    "ORDER BY abs(coalesce(ano_contratacao, 0) - ?) LIMIT 1", (ug, ano or 9999)).fetchone() if tem_siga else None
    if r:
        return r[0]
    return ugs.nome_canonico(ug, f"UG {ug}")


def _janela_sql(de, ate) -> tuple[str, tuple]:
    cond, args = ["data_emissao_iso <= ?"], [ate]
    if de:
        cond.append("data_emissao_iso >= ?"); args.append(de)
    anos = (int(de[:4]) if de else 2000, int(ate[:4]))
    cond.append("exercicio BETWEEN ? AND ?"); args.extend(anos)
    return " AND ".join(cond), tuple(args)


_NAO_FORN: dict[str, tuple[float, dict[str, bool]]] = {}      # base → (quando nasceu, {cnpj: não é fornecedor})


def nao_fornecedores(con, cnpjs) -> set[str]:
    """CNPJs que NÃO são fornecedor por QUALQUER grafia do nome na base inteira (29/11/2026: o mesmo CNPJ aparece como
    "ASSOCIACAO DE APOIO A ESCOLA DO CIEP 201" e "Gp 201 - Aarao Streinbruch"; olhar um nome só fazia a mesma entidade
    entrar ou sair conforme o recorte). Classificação por CNPJ, estável em qualquer janela."""
    alvo = {_dig(c) for c in cnpjs if c}
    # 24/12/2026: a tela de um órgão refazia a mesma pergunta 5 vezes, uma por governo (6 de 15 s)
    base = con.execute("PRAGMA database_list").fetchone()[2]            # '' = base em memória: sem guardar
    agora = time.monotonic()
    nasceu, sabido = _NAO_FORN.get(base) or (agora, {})
    if not base or agora - nasceu > 3600:
        nasceu, sabido = agora, {}
    cnpjs = sorted(alvo - set(sabido))
    for i in range(0, len(cnpjs), 500):
        lote = cnpjs[i:i + 500]
        novo = dict.fromkeys(lote, False)
        for c, nm in con.execute(f"SELECT DISTINCT credor, nome_credor FROM ob_orcamentaria_siafe WHERE credor IN "  # ob-qualquer-status
                                 f"({','.join('?' * len(lote))})", lote):
            if eh_nao_fornecedor(nm or ""):
                novo[_dig(c)] = True
        sabido.update(novo)
    if base:
        _NAO_FORN[base] = (nasceu, sabido)
    return {c for c in alvo if sabido.get(c)}


ALERJ = "010100"


def usa_transparencia(de, ate) -> bool:
    """A janela cabe inteira em 2019–2020? Ali a base do SIAFE só tem a Assembleia e o Portal da Transparência (TFE) tem os
    demais órgãos (28/12/2026, dono: «os filtros por governo não estão funcionando direito»: o Witzel mostrava 1 órgão).
    Só nesse caso: em qualquer janela com 2021 em diante o SIAFE segue sendo a única fonte, e nada muda."""
    return bool(de) and de >= "2019-01-01" and ate < "2021-01-01"


def pago_transparencia(con, de, ate, ug: str | None = None) -> list[tuple]:
    """(ug, cnpj, nome, valor, nº de OB) no Portal da Transparência, por órgão e credor. É PISO: em 2021 o portal trazia 80% do
    que o SIAFE registrou, em 2022, 82%. Por isso serve para «quem recebeu mais», nunca para «não recebeu»."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'ordens_bancarias'").fetchone():
        return []
    linhas = con.execute("SELECT ug_codigo, favorecido_cpf, max(favorecido_nome), sum(valor), count(*) FROM ordens_bancarias "
                         "WHERE data_emissao BETWEEN ? AND ? " + ("AND ug_codigo = ? " if ug else "") +
                         "GROUP BY ug_codigo, favorecido_cpf", (de, ate, *([ug] if ug else []))).fetchall()
    return [r for r in linhas if len(r[1] or "") == 14 and r[1].isdigit()]


FONTE_TFE = "Portal da Transparência do Estado (TFE) · Ordem Bancária paga"
NOTA_TFE = ("2019 e 2020 vêm do Portal da Transparência, que não traz tudo (em 2021 trazia 80% do pago no SIAFE); a Assembleia "
            "vem do SIAFE")


def cobertura_ob(de, ate) -> dict:
    """`recorte.cobertura("ob")` com a nota dita para quem lê a tela: o que entra e o que falta naquela janela."""
    cob = R.cobertura("ob", de, ate)
    if cob["estado"] != "PARCIAL":
        return cob
    if usa_transparencia(de, ate):
        return {**cob, "nota": f"Números parciais: {NOTA_TFE}."}
    if ate < "2021-01-01":
        return {**cob, "nota": "Só há pagamentos da Assembleia Legislativa, e de 2016 em diante. Os outros órgãos não estão na base "
                               "nesse período."}
    return {**cob, "nota": "O Estado inteiro entra de 01/01/2021 em diante; antes disso, só a Assembleia Legislativa."}


def pago_por_fornecedor(con, ug: str, de, ate, transparencia: bool = False) -> list[dict]:
    """OB paga pela UG a fornecedores (CNPJ, não ente público), por credor, na janela. O órgão é a UG EMITENTE (quem
    gastou): medido 29/11, 35% do valor desde 2021 (R$ 151,61 bi) sai por UG pagadora diferente — só a 999900,
    pagadora centralizada, R$ 114 bi — e contar pela pagadora punha esse dinheiro num "órgão" sem nome."""
    w, a = _janela_sql(de, ate)
    pub = _publicos(con)
    out = []
    paga = _paga(con)
    linhas = con.execute(f"SELECT credor, max(nome_credor), sum(valor), count(*) FROM ob_orcamentaria_siafe "
                         f"WHERE {paga} AND {CNPJ14} AND ug_emitente = ? AND {w} GROUP BY credor", (ug, *a)).fetchall()
    if transparencia and not linhas and usa_transparencia(de, ate):
        linhas = [r[1:] for r in pago_transparencia(con, de, ate, ug)]
    fora = nao_fornecedores(con, [r[0] for r in linhas])
    for c, nm, v, k in linhas:
        if _dig(c)[:8] in pub or _dig(c) in fora:
            continue
        out.append({"cnpj": _dig(c), "nome": (nm or "").strip(), "valor": round(v or 0, 2), "obs": k})
    return sorted(out, key=lambda x: -x["valor"])


def _metade(forn: list[dict]) -> tuple[int, float, float]:
    tot = sum(f["valor"] for f in forn)
    s, k = 0.0, 0
    for f in forn:
        if s >= tot / 2:
            break
        s += f["valor"]; k += 1
    return k, s, tot


def _rotulo_recorte(governo, de, ate) -> str:
    if governo:
        return f"no governo {R.governo(governo)['rotulo']} ({_dt(de)} a {_dt(ate)})"
    if not de:
        return f"em toda a base (até {_dt(ate)})"
    return f"de {_dt(de)} a {_dt(ate)}"


def _base(regra, titulo, frase, natureza, valor, cob, fonte=FONTE_OB, **kw) -> dict:
    estado = "INDISPONIVEL" if cob["estado"] == "INDISPONIVEL" else ("PARCIAL" if cob["estado"] == "PARCIAL" else "VERIFICADO")
    if cob["estado"] == "PARCIAL":
        frase += f" Atenção: {cob['nota'].rstrip('.')}."
    return {"regra": regra, "titulo": titulo, "frase": frase, "natureza": natureza, "valor": round(valor, 2),
            "estado": estado, "fonte": fonte, "cobertura": cob, **kw}


# ── regras do órgão ────────────────────────────────────────────────────────────────────────────────────────────
def r_concentracao(con, ug, de, ate, governo, nome) -> list[dict]:
    cob = cobertura_ob(de, ate)
    if cob["estado"] == "INDISPONIVEL":
        return [_base("concentracao", "Concentração do dinheiro", f"Sem Ordem Bancária na base {_rotulo_recorte(governo, de, ate)}: "
                      f"não se mede para quem foi o dinheiro da {nome}.", "FATO", 0, cob)]
    forn = pago_por_fornecedor(con, ug, de, ate, transparencia=True)
    fonte = FONTE_TFE if usa_transparencia(de, ate) and ug != ALERJ else FONTE_OB
    if not forn:                                # zero medido na cobertura que existe — dito, nunca calado
        return [_base("concentracao", "Metade do dinheiro", f"Nenhuma Ordem Bancária paga a fornecedor pela {nome} "
                      f"{_rotulo_recorte(governo, de, ate)} na base.", "FATO", 0, cob, k=0, n=0, maiores=[], gravidade=0)]
    k, s, tot = _metade(forn)
    nomes = ", ".join(f["nome"] for f in forn[:min(k, 3)])
    rot = _rotulo_recorte(governo, de, ate)
    frase = (f"{rot[0].upper() + rot[1:]}, {k} de {len(forn)} fornecedores receberam metade "
             f"({_pct(100 * s / tot)}) dos {_bi(tot)} pagos pela {nome} a fornecedores"
             + (f": {nomes}{' e outros' if k > 3 else ''}." if nomes else "."))
    return [_base("concentracao", "Metade do dinheiro", frase, "FATO", tot, cob, fonte, k=k, n=len(forn),
                  maiores=forn[:max(k, 10)], gravidade=3 if k <= 3 else 2 if k <= 10 else 1)]


def r_mudanca_governos(con, ug, nome) -> list[dict]:
    """Fornecedor que virou dominante de um governo para o seguinte (só governos com OB na base)."""
    ant, out = None, []
    for g in R.governos():
        jan = R.janela(governo=g["id"])
        if jan is None:
            continue
        cob = cobertura_ob(*jan)
        if cob["estado"] == "INDISPONIVEL":
            continue
        forn = pago_por_fornecedor(con, ug, *jan, transparencia=True)
        tot = sum(f["valor"] for f in forn)
        atual = {"g": g, "jan": jan, "cob": cob, "forn": forn, "tot": tot}
        # 28/12/2026: sem pagamento do órgão no governo anterior não há com o que comparar (dizia «não estava entre os 10»
        # da Saúde no governo Witzel, quando a base só tinha a Assembleia)
        if ant and ant["forn"] and forn and tot > 0:
            top = forn[0]
            antes = {f["cnpj"]: i for i, f in enumerate(ant["forn"][:10])}
            parte = top["valor"] / tot
            if top["cnpj"] not in antes and parte >= 0.10:
                cobs = ant["cob"] if cob["estado"] == "COMPLETO" or usa_transparencia(*ant["jan"]) else cob
                out.append(_base("mudanca_governo", "Novo dominante",
                                 f"No governo {g['rotulo']}, {top['nome']} virou o maior fornecedor da {nome}: "
                                 f"{_bi(top['valor'])} ({_pct(100 * parte)} do pago a fornecedores). No governo "
                                 f"{ant['g']['rotulo']} não estava entre os 10 maiores.", "INDÍCIO", top["valor"], cobs,
                                 cnpj=top["cnpj"], gravidade=2))
        ant = atual
    return out


def _iso(v) -> str | None:
    v = str(v or "").strip()[:10]
    return v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else None


def _sancionados(con, cnpjs: set[str]) -> dict[str, dict]:
    """CNPJ → {texto, impede, de, ate} pela régua de `sancao_abrangencia`: advertência e multa não impedem contratar;
    suspensão, impedimento e inidoneidade impedem. Federal (CEIS/CNEP) só pesa se alcança o Estado do RJ
    (`detalhar(...)["veda_alvo"]`). Fica a sanção mais grave de cada CNPJ."""
    out: dict = {}

    def _desde(reg):                                 # maior = começou antes; encerrada ou sem data perde da vigente
        aberta = not reg["ate"] or reg["ate"] >= date.today().isoformat()
        return aberta, -int((reg["de"] or "9999-12-31").replace("-", "")) if reg["impede"] else 0

    def guardar(c, reg):
        # entre as que impedem vale a que começou antes: em 24/12/2026 a ficha do IDEAS olhava só a de 07/08 e dizia
        # «sem pagamento enquanto valia», com R$ 101,6 mi pagos desde a de 10/03 (sem prazo final)
        ja = out.get(c)
        if not ja or (reg["impede"], _desde(reg)) > (ja["impede"], _desde(ja)):
            out[c] = reg
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'siga_sancoes'").fetchone():
        for d, t, dt in con.execute("SELECT doc, enquadramento, data_efetivacao FROM siga_sancoes"):
            c = _dig(d)
            if c in cnpjs:
                cl = classificar_sancao(t, t)
                de = _iso(dt)
                guardar(c, {"texto": f"sanção do Estado no SIGA: {cl['rotulo']}" + (f", aplicada em {_dt(de)}" if de else ""),
                            "impede": cl["abrangencia"] != "nenhuma", "de": de, "ate": None})
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'sancoes_federais'").fetchone():
        fab = con.row_factory
        con.row_factory = sqlite3.Row
        try:
            for c in cnpjs:
                todas = detalhar(c, con)["sancoes"]              # já vem ordenada: a que veda o RJ primeiro
                for s_ in [x for x in todas if x["veda_alvo"]] or todas[:1]:
                    de, ate = (_iso(x) for x in (s_["vigencia"].split("→") + [""])[:2])
                    periodo = f" de {_dt(de)} a {_dt(ate) if ate else 'sem prazo final'}" if de else ""
                    rot = s_["rotulo"].split(" — ")[0]
                    alcance = "que alcança o Estado do RJ" if s_["veda_alvo"] else "que não alcança o Estado do RJ"
                    guardar(c, {"texto": f"sanção no cadastro federal ({s_['cadastro']}): {rot}, {alcance}{periodo}",
                                "impede": bool(s_["veda_alvo"]), "de": de, "ate": ate})
        finally:
            con.row_factory = fab
    return out


def _pago_entre(con, ug: str | None, cnpj: str, de: str, ate: str) -> tuple[float, int]:
    """OB paga (pela UG, ou por qualquer órgão se `ug` é None) ao CNPJ com emissão entre `de` e `ate` (inclusive).
    O credor no SIAFE é só dígitos (medido 29/11) — casa pelo índice."""
    paga = _paga(con)
    sql = (f"SELECT coalesce(sum(valor), 0), count(*) FROM ob_orcamentaria_siafe WHERE {paga} AND credor = ? AND "
           "data_emissao_iso BETWEEN ? AND ?" + (" AND ug_emitente = ?" if ug else ""))
    v, n = con.execute(sql, (cnpj, de, ate, *((ug,) if ug else ()))).fetchone()
    return round(v or 0, 2), n


def _casos_por_cnpj(pasta: Path = CASOS) -> dict[str, str]:
    """CNPJ → título do caso (1º título da nota fora do bloco de propriedades; sem título, o nome do arquivo). Só nota
    de CASO (`tipo: caso` ou sem tipo): minuta e anexo trazem o CNPJ do caso mas não são o caso (30/11/2026: a minuta
    de requerimento do IDESI saía como «caso aberto» com título «MINUTA — REQUERIMENTO…»). Ordem por nome: estável."""
    out = {}
    for arq in (sorted(pasta.glob("*.md")) if pasta.is_dir() else ()):
        t = arq.read_text(encoding="utf-8", errors="ignore")
        m = re.match(r"---\n(.*?)\n---", t, re.S)
        tipo = re.search(r"^tipo:\s*\"?(\w+)", m[1], re.M) if m else None
        if tipo and tipo[1].lower() != "caso":
            continue
        cn = re.search(r"^cnpj:\s*\"?([\d./-]+)", m[1], re.M) if m else None
        if cn and len(_dig(cn[1])) == 14:
            tit = re.search(r"^# (?!jfn:)(.+)$", t, re.M)
            out.setdefault(_dig(cn[1]), (tit[1].strip() if tit else arq.stem)[:140])
    return out


def r_cruzamento(con, conc: dict, nome, ug: str, ate_janela: str, casos=None) -> list[dict]:
    """Quem concentra o dinheiro E tem sanção registrada ou caso aberto no acervo. Sanção que impede contratar com o
    RJ e tem data: soma o que o órgão pagou ao fornecedor DURANTE a sanção (o «impedido e ainda recebe»)."""
    if not conc or conc.get("estado") == "INDISPONIVEL":
        return []
    alvo = {f["cnpj"]: f for f in conc.get("maiores") or []}
    sanc = _sancionados(con, set(alvo))
    casos = _casos_por_cnpj() if casos is None else casos
    out = []
    for c, f in alvo.items():
        sc, caso = sanc.get(c), casos.get(c)
        if not sc and not caso:
            continue
        partes, grav, extra = [], 1, {}
        if sc:
            partes.append(sc["texto"])
            if sc["impede"]:
                grav = 2
                if sc["de"]:
                    fim = min(sc["ate"] or ate_janela, ate_janela)
                    if sc["de"] <= fim:
                        v, n = _pago_entre(con, ug, c, sc["de"], fim)
                        extra = {"pago_na_sancao": v, "obs_na_sancao": n}
                        if v > 0:
                            grav = 3
                            partes.append(f"a {nome} pagou a ela {_bi(v)} em {n} Ordens Bancárias enquanto a sanção "
                                          f"valia (de {_dt(sc['de'])} a {_dt(fim)})")
                        else:
                            partes.append(f"a base não tem Ordem Bancária da {nome} a ela enquanto a sanção valia "
                                          f"(de {_dt(sc['de'])} a {_dt(fim)})")
        if caso:
            partes.append(f"há caso aberto no acervo do JFN («{caso}»)")
            grav = max(grav, 2)
        out.append(_base("cruzamento", "Concentra e tem registro",
                         f"{f['nome']} está entre os maiores fornecedores da {nome} ({_bi(f['valor'])}). Além disso: "
                         + "; ".join(partes) + ". Indício a verificar, não acusação.", "INDÍCIO", f["valor"],
                         conc["cobertura"], cnpj=c, gravidade=grav, **extra))
    return out


def r_dezembro(con, ug, de, ate, governo, nome) -> list[dict]:
    cob = R.cobertura("ob", de, ate)
    if cob["estado"] == "INDISPONIVEL":
        return []
    w, a = _janela_sql(de, ate)
    paga = _paga(con)
    rows = con.execute(f"SELECT exercicio, substr(data_emissao_iso,6,2) m, sum(valor) FROM ob_orcamentaria_siafe "
                       f"WHERE {paga} AND ug_emitente = ? AND {w} GROUP BY exercicio, m", (ug, *a)).fetchall()
    por_ano: dict = {}
    for ano, m, v in rows:
        por_ano.setdefault(ano, {})[m] = v or 0
    out = []
    for ano, meses in sorted(por_ano.items()):
        if len(meses) < 12:
            continue                                  # ano incompleto na janela: não compara
        media = sum(meses.values()) / 12
        dez = meses.get("12", 0)
        if media > 0 and dez >= 2 * media and dez - media >= 1e6:
            vezes = str(round(dez / media, 1)).replace(".", ",")
            out.append(_base("dezembro", "Corrida de dezembro",
                             f"Em dezembro de {ano}, a {nome} pagou {_bi(dez)}, {vezes} vezes a média mensal do ano "
                             f"({_bi(media)}).",
                             "INDÍCIO", dez, cob, ano=ano, gravidade=1))
    return out


def _tem(con, tabela: str) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (tabela,)).fetchone())


# Termo do PNCP que não é aditivo (medido 29/11: 255 apostilamentos e 63 rescisões entre os termos do Executivo).
NAO_ADITIVO = {"Termo de Apostilamento", "Termo de Rescisão"}
_RE_URL_PNCP = re.compile(r"/contratos/(\d{14})/(\d{4})/(\d+)")


def _contratos_pncp_do_estado(con, *, ug: str | None = None, cnpj: str | None = None) -> list[str]:
    """Nº de controle PNCP dos contratos do ESTADO (SIGA) da UG ou do fornecedor. A ponte é o link do PNCP gravado no
    próprio contrato do SIGA (`/contratos/{cnpj}/{ano}/{seq}` ↔ `{cnpj}-2-{seq:06d}/{ano}`), com a UG do registro —
    sem dicionário de UG (dono 29/11). Medido 29/11: 15.397 contratos com link; 804 dos 1.302 com termo aditivo."""
    if not (_tem(con, "contratos_siga") and _tem(con, "pcrj_contratos") and _tem(con, "contrato_aditivo")):
        return []
    if "url_pncp" not in {r[1] for r in con.execute("PRAGMA table_info(contratos_siga)")}:
        return []
    cond, args = ["url_pncp LIKE '%/contratos/%'"], []
    if ug:
        cond.append("cod_ug = ?"); args.append(ug)
    if cnpj:
        cond.append("cnpj = ?"); args.append(cnpj)
    out = []
    for (u,) in con.execute(f"SELECT DISTINCT url_pncp FROM contratos_siga WHERE {' AND '.join(cond)}", args):
        m = _RE_URL_PNCP.search(u or "")
        if m:
            out.append(f"{m[1]}-2-{int(m[3]):06d}/{m[2]}")
    return out


def r_aditivos(con, de, ate, governo, nome, *, ug: str | None = None, cnpj: str | None = None) -> list[dict]:
    """Acréscimo acima do teto do art. 125 (25%; 50% reforma). A DECISÃO é a régua única
    `limites_aditivo.avaliar_contrato` (só acréscimo quantitativo conta; reajuste, reequilíbrio, prorrogação e supressão
    não). O contrato entra no recorte pela data de assinatura de um termo de acréscimo. PENDENTE (a prova não fecha)
    sai num achado só, fraco, com o motivo — nunca como estouro."""
    from compliance_agent.limites_aditivo import avaliar_contrato
    cob = R.cobertura("aditivos", de, ate)
    fonte = "PNCP · termos aditivos (contrato do SIGA)"
    if cob["estado"] == "INDISPONIVEL":
        return [_base("aditivo_teto", "Aditivos acima de 25%", f"Sem termo aditivo na base {_rotulo_recorte(governo, de, ate)}: "
                      f"não se mede se {nome} teve acréscimo acima do limite legal.", "FATO", 0, cob, fonte=fonte,
                      gravidade=0)]
    ccs = _contratos_pncp_do_estado(con, ug=ug, cnpj=cnpj)
    if not ccs:
        return []
    fab = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        termos: dict[str, list[dict]] = {}
        contratos: dict[str, dict] = {}
        for i in range(0, len(ccs), 500):
            lote = ccs[i:i + 500]
            q = ",".join("?" * len(lote))
            for r in con.execute(f"SELECT * FROM contrato_aditivo WHERE numero_controle_pncp IN ({q})", lote):
                termos.setdefault(r["numero_controle_pncp"], []).append(dict(r))
            for r in con.execute(f"SELECT numero_controle_pncp, fornecedor_nome, fornecedor_documento, objeto, valor_inicial,"
                                 f" valor_global, aditivos_checados FROM pcrj_contratos WHERE numero_controle_pncp IN ({q})", lote):
                contratos[r["numero_controle_pncp"]] = dict(r)
    finally:
        con.row_factory = fab
    estouros, pendentes, lidos, sem_valor = [], [], 0, 0
    lo = de or "0000-00-00"
    for cc, ts in termos.items():
        c = contratos.get(cc)
        ts = [t for t in ts if t.get("tipo_termo") not in NAO_ADITIVO]
        if not c or not any(lo <= str(t.get("data_assinatura") or "")[:10] <= ate for t in ts):
            continue                          # sem termo assinado no recorte (termo sem data não entra em recorte)
        if not any(float(t.get("valor_acrescido") or 0) for t in ts):
            sem_valor += 1                    # termo publicado sem o valor acrescido: percentual não medível
            continue
        lidos += 1
        av = avaliar_contrato(c["valor_inicial"], ts, c["objeto"], valor_global=c["valor_global"],
                              termos_coletados=None if c["aditivos_checados"] is None else bool(c["aditivos_checados"]))
        datas = [str(t.get("data") or "")[:10] for t in av["termos"] if t.get("conta_no_teto")]
        if not any(lo <= d <= ate for d in datas):
            continue                          # o acréscimo foi assinado fora do recorte
        item = {"contrato": cc, "fornecedor": (c["fornecedor_nome"] or "").strip(), "cnpj": _dig(c["fornecedor_documento"]),
                "valor_inicial": c["valor_inicial"], "acrescimo": round(av["acrescimo"] or 0, 2),
                "pct": av["pct"], "teto_pct": av["teto_pct"], "ato": av["ato"], "resumo": av["resumo"]}
        if av["estado"] == "VERIFICADO":
            estouros.append(item)
        elif av["estado"] == "PENDENTE":
            pendentes.append(item)
    out = []
    for e in sorted(estouros, key=lambda x: -x["acrescimo"]):
        quem = e["fornecedor"] if ug else f"a {nome}"
        out.append(_base("aditivo_teto", "Aditivos acima de 25%",
                         f"Contrato {e['contrato']} com {quem}: os termos de acréscimo somam {_bi(e['acrescimo'])}, "
                         f"{_pct(100 * e['pct'])} do valor inicial publicado ({_bi(e['valor_inicial'])}); o limite é "
                         f"{e['teto_pct']}% ({e['ato']}). Percentual sobre o inicial não atualizado. Indício a "
                         f"verificar, não acusação.", "INDÍCIO", e["acrescimo"], cob, fonte=fonte, gravidade=3,
                         contrato=e["contrato"], cnpj=e["cnpj"]))
    if pendentes:
        k = len(pendentes)
        out.append(_base("aditivo_teto_pendente", "Aditivos a conferir",
                         f"{_n(k)} contrato{'s' if k > 1 else ''} passa{'m' if k > 1 else ''} de 25% pelo valor inicial "
                         f"publicado, mas a prova não fecha ({pendentes[0]['resumo'].split(': ')[-1]}). Pede leitura "
                         f"do termo; não é estouro.", "INDÍCIO", sum(p["acrescimo"] for p in pendentes), cob, fonte=fonte,
                         gravidade=1, contratos=pendentes))
    nao_medidos = (f" Outros {_n(sem_valor)} contratos têm termo aditivo publicado sem o valor acrescido (não medidos)."
                   if sem_valor else "")
    if lidos and not out:
        out.append(_base("aditivo_teto", "Aditivos acima de 25%",
                         f"Nenhum dos {_n(lidos)} contratos com termo aditivo de valor legível assinado "
                         f"{_rotulo_recorte(governo, de, ate)} passou do limite legal.{nao_medidos}", "FATO", 0, cob,
                         fonte=fonte, gravidade=0, n=lidos, sem_valor=sem_valor))
    elif sem_valor and not lidos:
        rot = _rotulo_recorte(governo, de, ate)
        out.append(_base("aditivo_teto", "Aditivos acima de 25%",
                         f"{rot[0].upper() + rot[1:]}, {_n(sem_valor)} contrato{'s' if sem_valor > 1 else ''} de {nome} "
                         f"{'têm' if sem_valor > 1 else 'tem'} termo aditivo no PNCP, mas o termo foi publicado sem o valor "
                         f"acrescido: não se mede se passou de 25%. Pede o termo no processo.", "FATO", 0,
                         {**cob, "estado": "INDISPONIVEL", "nota": "termo publicado sem o valor acrescido"},
                         fonte=fonte, gravidade=0, sem_valor=sem_valor))
    elif sem_valor:
        out[-1]["frase"] += nao_medidos
        out[-1]["sem_valor"] = sem_valor
    return out


def _territorio_padrao():
    try:
        from compliance_agent.territorio import base as TB
        return TB.abrir()
    except (sqlite3.Error, OSError, ImportError):
        return None


def _sem_cidade_abrindo(con, territorio, *args) -> list[dict]:
    """`territorio` dado (teste, chamada em lote) é usado; senão abre a base do território e fecha ao fim."""
    if territorio is not None:
        return r_sem_cidade(con, territorio, *args)
    terr = _territorio_padrao()
    try:
        return r_sem_cidade(con, terr, *args)
    finally:
        if terr is not None:
            terr.close()


def r_sem_cidade(con, terr, ug, de, ate, governo, nome) -> list[dict]:
    """Quanto do que a UG contratou não diz EM QUE CIDADE o serviço acontece (pedido do dono, 29/11: «metade do dinheiro
    jogado no meio do nada»). Contrato do território (TCE-RJ) ligado à UG pelo próprio registro: todos os nomes de
    unidade que o SIGA dá a essa UG (medido 29/11: 133 nomes, nenhum com duas UGs; 2 UGs renomeadas) e o nº PNCP que o
    contrato do SIGA traz. O balde é o do mapa (`territorio.agrega.SEM_MUNICIPIO_ESTADO`)."""
    from compliance_agent.territorio.agrega import SEM_MUNICIPIO_ESTADO
    if terr is None or not _tem(terr, "territorio_contrato_estado"):
        return []
    cob = R.cobertura("territorio", de, ate)
    fonte = "TCE-RJ · contratos com lugar (território)"
    if cob["estado"] == "INDISPONIVEL":
        return [_base("sem_cidade", "Dinheiro sem cidade", f"Sem contrato com lugar na base {_rotulo_recorte(governo, de, ate)}: "
                      f"não se mede onde a {nome} gastou.", "FATO", 0, cob, fonte=fonte, gravidade=0)]
    nomes = [u for (u,) in con.execute("SELECT DISTINCT unidade FROM contratos_siga WHERE cod_ug = ? AND unidade IS NOT NULL",
                                       (ug,))] if _tem(con, "contratos_siga") else []
    ids = _contratos_pncp_do_estado(con, ug=ug) if nomes else []
    if not nomes and not ids:
        return []
    lo = de or "0000-00-00"
    cond = " OR ".join(x for x in (f"orgao IN ({','.join('?' * len(nomes))})" if nomes else "",
                                    f"contrato_id IN ({','.join('?' * len(ids))})" if ids else "") if x)
    n = tot = sem = n_sem = vago = 0
    for v, s_, obj in terr.execute(
            f"SELECT valor, {SEM_MUNICIPIO_ESTADO}, upper(coalesce(objeto,'')) LIKE 'CONFORME %' FROM ("
            f"SELECT DISTINCT contrato_id, valor, cod_ibge, multi, regiao, abrangencia, objeto FROM territorio_contrato_estado "
            f"WHERE ({cond}) AND data_assinatura BETWEEN ? AND ?)", (*nomes, *ids, lo, ate)):
        n += 1; tot += v or 0
        if s_:
            n_sem += 1; sem += v or 0; vago += bool(obj)
    if not n or tot <= 0:
        return []
    pct = 100 * sem / tot
    rot = _rotulo_recorte(governo, de, ate)
    frase = (f"{rot[0].upper() + rot[1:]}, a {nome} assinou {_n(n)} contratos ({_bi(tot)}); {_pct(pct)} desse valor "
             f"({_bi(sem)}, {_n(n_sem)} contratos) não diz em que cidade o serviço acontece"
             + (f" — {_n(vago)} {'dizem' if vago > 1 else 'diz'} só «conforme processo»" if vago else "") + ". Sem a cidade, o dinheiro não entra no mapa.")
    return [_base("sem_cidade", "Dinheiro sem cidade", frase, "FATO", sem, cob, fonte=fonte, n=n_sem, total=round(tot, 2),
                  n_contratos=n, n_objeto_vago=vago, gravidade=2 if pct >= 50 else 1 if pct >= 25 else 0)]


def _em(cidade: str) -> str:
    """«em Angra dos Reis», «em Rio das Ostras», mas «no Rio de Janeiro» (só a capital leva artigo no uso corrente)."""
    return f"no {cidade}" if cidade.strip().lower() == "rio de janeiro" else f"em {cidade}"


# Status do SIGA que não são contratação feita (medido 30/11/2026: 22.857 cancelados, R$ 11,26 bi).
NAO_CONTRATADO = ("Cancelado", "Rejeitado", "Em Edição")


def r_contratacoes(con, de, ate, governo, nome, *, ug: str | None = None, cnpj: str | None = None) -> list[dict]:
    """Quanto foi CONTRATADO no recorte, pelo SIGA (o mesmo cadastro que alimenta o TCE-RJ; 2012 em diante — responde
    Pezão, Witzel e Castro 2020–22 sem nova coleta). Data = data da contratação; cancelados fora. Contratado não é
    pago. Emergencial = a marca do próprio SIGA."""
    cob = R.cobertura("contratos", de, ate)
    if cob["estado"] == "INDISPONIVEL":
        return [_base("contratacoes", "Contratações", f"Sem contrato na base {_rotulo_recorte(governo, de, ate)}: não se mede "
                      f"o que {nome} contratou.", "FATO", 0, cob, fonte="SIGA · contratos", gravidade=0)]
    if not _tem(con, "contratos_siga"):
        return []
    cols = {r[1] for r in con.execute("PRAGMA table_info(contratos_siga)")}
    if not {"data_contratacao", "valor_contrato", "status"} <= cols:
        return []
    cond, args = ["substr(data_contratacao,1,10) BETWEEN ? AND ?", f"status NOT IN ({','.join('?' * len(NAO_CONTRATADO))})"], \
        [de or "0000-00-00", ate, *NAO_CONTRATADO]
    if ug:
        cond.append("cod_ug = ?"); args.append(ug)
    if cnpj:
        cond.append("cnpj = ?"); args.append(cnpj)
    em = "coalesce(emergencial,0)" if "emergencial" in cols else "0"
    n, v, ne, ve = con.execute(f"SELECT count(*), coalesce(sum(valor_contrato),0), sum({em} = 1), "
                               f"coalesce(sum(CASE WHEN {em} = 1 THEN valor_contrato END),0) FROM contratos_siga "
                               f"WHERE {' AND '.join(cond)}", args).fetchone()
    if not n:
        return []
    rot = _rotulo_recorte(governo, de, ate)
    quem = f"a {nome}" if ug else nome
    frase = (f"{rot[0].upper() + rot[1:]}, {quem} {'assinou' if ug else 'teve'} {_n(n)} contrato{'s' if n > 1 else ''} "
             f"({_bi(v)} contratados, sem os cancelados)"
             + (f"; {_n(ne)} {'marcados' if ne > 1 else 'marcado'} como emergencia{'is' if ne > 1 else 'l'} no SIGA "
                f"{'somam' if ne > 1 else 'soma'} {_bi(ve)} ({'menos de 0,1%' if 100 * ve / v < 0.1 else _pct(100 * ve / v)} "
                f"do valor; a marca é rara no SIGA e pode subcontar)" if ne and v else "")
             + ". Contratado não é pago.")
    return [_base("contratacoes", "Contratações", frase, "FATO", round(v, 2), cob, fonte="SIGA · contratos", n=n,
                  n_emergenciais=ne or 0, valor_emergenciais=round(ve or 0, 2),
                  gravidade=1 if v and (ve or 0) / v >= 0.25 else 0)]


# ── regras da cidade (código IBGE) ──────────────────────────────────────────────────────────────────────────────
def _achados_cidade(con, terr, ibge: str, de, ate, governo, casos) -> dict:
    """O que o JFN achou numa cidade do RJ: concentração do CONTRATADO com execução nela (território, TCE-RJ; contrato
    de vários municípios fica fora — atribuir seria inventar), quem concentra e tem sanção ou caso, e o repasse PAGO
    pelo Estado aos entes do município (credores do motor do território, soma do SIAFE pela regra `_ob_paga`, data
    exata da OB)."""
    r = terr.execute("SELECT nome FROM territorio_mun_agg WHERE cod_ibge = ?", (ibge,)).fetchone() \
        if terr is not None and _tem(terr, "territorio_mun_agg") else None
    if not r:
        raise ValueError("cidade: código IBGE de município do RJ (7 dígitos) não encontrado no território")
    nome, lo, rot = r[0], de or "0000-00-00", _rotulo_recorte(governo, de, ate)
    Rot = rot[0].upper() + rot[1:]
    lista: list[dict] = []
    cob = R.cobertura("territorio", de, ate)
    fonte_t = "TCE-RJ · contratos com lugar (território)"
    if cob["estado"] == "INDISPONIVEL":
        lista.append(_base("concentracao_cidade", "Metade do contratado", f"Sem contrato com lugar na base {rot}: não se "
                           f"mede para quem foi o dinheiro contratado {_em(nome)}.", "FATO", 0, cob, fonte=fonte_t))
    else:
        forn = [{"cnpj": _dig(c), "nome": (nm or "").strip(), "valor": round(v or 0, 2), "contratos": k}
                for c, nm, v, k in terr.execute(
                    "SELECT fornecedor_cnpj, max(fornecedor_nome), sum(valor), count(*) FROM (SELECT DISTINCT contrato_id, "
                    "fornecedor_cnpj, fornecedor_nome, valor FROM territorio_contrato_estado WHERE cod_ibge = ? AND multi = 0 "
                    "AND data_assinatura BETWEEN ? AND ?) GROUP BY fornecedor_cnpj", (ibge, lo, ate)) if (v or 0) > 0]
        forn.sort(key=lambda x: -x["valor"])
        if not forn:
            lista.append(_base("concentracao_cidade", "Metade do contratado", f"{Rot}, a base não tem contrato do Estado com "
                               f"execução só {_em(nome)}.", "FATO", 0, cob, fonte=fonte_t, k=0, n=0, maiores=[], gravidade=0))
        else:
            k, s_, tot = _metade(forn)
            nomes = ", ".join(f["nome"] for f in forn[:min(k, 3)]).rstrip(".")
            conc = _base("concentracao_cidade", "Metade do contratado",
                         f"{Rot}, {_n(k)} de {_n(len(forn))} fornecedores ficaram com metade ({_pct(100 * s_ / tot)}) dos "
                         f"{_bi(tot)} contratados pelo Estado com execução {_em(nome)}: {nomes}{' e outros' if k > 3 else ''}. "
                         f"É valor contratado, não pago.", "FATO", tot, cob, fonte=fonte_t, k=k, n=len(forn),
                         maiores=forn[:max(k, 10)], gravidade=3 if k <= 3 else 2 if k <= 10 else 1)
            lista.append(conc)
            alvo = {f["cnpj"]: f for f in conc["maiores"] if len(f["cnpj"]) == 14}
            sanc = _sancionados(con, set(alvo))
            casos = _casos_por_cnpj() if casos is None else casos
            for c, f in alvo.items():
                sc, caso = sanc.get(c), casos.get(c)
                if not sc and not caso:
                    continue
                partes = ([sc["texto"]] if sc else []) + ([f"há caso aberto no acervo do JFN («{caso}»)"] if caso else [])
                grav = 2 if (sc and sc["impede"]) or caso else 1
                lista.append(_base("cruzamento_cidade", "Concentra e tem registro",
                                   f"{f['nome']} está entre os maiores contratados {_em(nome)} ({_bi(f['valor'])}). Além disso: "
                                   + "; ".join(partes) + ". Indício a verificar, não acusação.", "INDÍCIO", f["valor"], cob,
                                   fonte=fonte_t, cnpj=c, gravidade=grav))
    cob_ob = R.cobertura("ob", de, ate)
    credores = terr.execute("SELECT DISTINCT credor_cnpj, max(credor_nome) FROM territorio_repasse WHERE cod_ibge = ? "
                            "GROUP BY credor_cnpj", (ibge,)).fetchall() if _tem(terr, "territorio_repasse") else []
    if credores and cob_ob["estado"] != "INDISPONIVEL":
        v = n = 0
        for c, _nm in credores:
            vv, nn = _pago_entre(con, None, _dig(c), lo, ate)
            v += vv; n += nn
        lista.append(_base("repasse_cidade", "Repasse pago", f"{Rot}, o Estado pagou {_bi(v)} em {_n(n)} Ordens Bancárias a "
                           f"{_n(len(credores))} entes municipais de {nome} (prefeitura, fundos, autarquias). Repasse é pago; "
                           f"contrato é contratado — não se somam.", "FATO", v, cob_ob, n_obs=n, gravidade=0))
    lista.sort(key=lambda a: (a["regra"] != "concentracao_cidade", -a.get("gravidade", 0), -a["valor"]))
    return {"entidade": "cidade", "id": ibge, "nome": nome, "de": de, "ate": ate, "governo": governo, "achados": lista,
            "metodo": "Regras determinísticas (compliance_agent/achados); contratado do território; repasse pela regra _ob_paga."}


# ── regras do fornecedor ───────────────────────────────────────────────────────────────────────────────────────
def pago_por_orgao(con, cnpj: str, de, ate) -> list[dict]:
    """OB paga ao CNPJ na janela, por órgão (UG emitente), com o nome do órgão no próprio registro."""
    w, a = _janela_sql(de, ate)
    paga = _paga(con)
    out = []
    for ug, v, k in con.execute(f"SELECT ug_emitente, sum(valor), count(*) FROM ob_orcamentaria_siafe "
                                f"WHERE {paga} AND credor = ? AND {w} GROUP BY ug_emitente", (cnpj, *a)):
        out.append({"ug": ug, "nome": nome_orgao(con, ug, int(ate[:4])), "valor": round(v or 0, 2), "obs": k})
    return sorted(out, key=lambda x: -x["valor"])


def _nome_credor(con, cnpj: str) -> str:
    # ob-qualquer-status: só o NOME do credor (metadado), não soma valor
    r = con.execute("SELECT max(nome_credor) FROM ob_orcamentaria_siafe WHERE credor = ?", (cnpj,)).fetchone()
    return (r[0] or "").strip() if r and r[0] else f"CNPJ {cnpj}"


def r_origem(con, cnpj, de, ate, governo, nome) -> list[dict]:
    cob = R.cobertura("ob", de, ate)
    if cob["estado"] == "INDISPONIVEL":
        return [_base("origem", "De quem recebeu", f"Sem Ordem Bancária na base {_rotulo_recorte(governo, de, ate)}: não se "
                      f"mede quanto {nome} recebeu do Estado.", "FATO", 0, cob)]
    orgs = pago_por_orgao(con, cnpj, de, ate)
    rot = _rotulo_recorte(governo, de, ate)
    if not orgs:
        return [_base("origem", "De quem recebeu", f"{rot[0].upper() + rot[1:]}, a base não tem Ordem Bancária do Estado a {nome}.",
                      "FATO", 0, cob, orgaos=[])]
    tot = sum(o["valor"] for o in orgs)
    top = orgs[0]
    frase = (f"{rot[0].upper() + rot[1:]}, {nome} recebeu {_bi(tot)} do Estado, de {len(orgs)} órgão"
             f"{'s' if len(orgs) > 1 else ''}; {_pct(100 * top['valor'] / tot)} veio de {top['nome']}.")
    return [_base("origem", "De quem recebeu", frase, "FATO", tot, cob, orgaos=orgs[:20], gravidade=0)]


def r_sancao_fornecedor(con, cnpj, de, ate, nome) -> list[dict]:
    sc = _sancionados(con, {cnpj}).get(cnpj)
    if not sc:
        return []
    partes, grav, extra = [sc["texto"]], 1, {}
    if sc["impede"]:
        grav = 2
        if sc["de"]:
            fim = min(sc["ate"] or ate, ate)
            ini = max(sc["de"], de or sc["de"])
            if ini <= fim:
                v, n = _pago_entre(con, None, cnpj, ini, fim)
                extra = {"pago_na_sancao": v, "obs_na_sancao": n}
                if v > 0:
                    grav = 3
                    partes.append(f"o Estado pagou a ela {_bi(v)} em {n} Ordens Bancárias enquanto a sanção valia "
                                  f"(de {_dt(ini)} a {_dt(fim)})")
                else:
                    partes.append(f"a base não tem Ordem Bancária do Estado a ela enquanto a sanção valia (de {_dt(ini)} a {_dt(fim)})")
    return [_base("sancao", "Sanção", f"{nome}: " + "; ".join(partes) + ". Indício a verificar, não acusação.", "INDÍCIO",
                  extra.get("pago_na_sancao", 0), R.cobertura("ob", de, ate), gravidade=grav, **extra)]


def r_governos_fornecedor(con, cnpj, nome) -> list[dict]:
    """Quanto recebeu em cada governo (só os que têm OB na base) — e se o valor por dia de mandato saltou."""
    linhas = []
    for g in R.governos():
        jan = R.janela(governo=g["id"])
        if jan is None:
            continue
        cob = R.cobertura("ob", *jan)
        if cob["estado"] == "INDISPONIVEL":
            continue
        de_c = cob.get("coberto_de") or jan[0]
        v = sum(o["valor"] for o in pago_por_orgao(con, cnpj, de_c, jan[1]))
        dias = max((date.fromisoformat(jan[1]) - date.fromisoformat(de_c)).days + 1, 1)
        linhas.append({"governo": g["rotulo"], "de": de_c, "ate": jan[1], "valor": round(v, 2), "por_dia": v / dias,
                       "parcial": cob["estado"] != "COMPLETO"})
    if not any(x["valor"] for x in linhas):
        return []
    def _um(x):                      # zero numa cobertura parcial é falta de dado, não zero
        if x["parcial"] and not x["valor"]:
            return f"{x['governo']} sem dado na base (cobertura parcial)"
        return f"{x['governo']} {_bi(x['valor'])}{' (cobertura parcial)' if x['parcial'] else ''}"
    txt = "; ".join(_um(x) for x in linhas)
    out = [_base("governos", "Por governo", f"{nome} recebeu do Estado, por governo: {txt}.", "FATO",
                 sum(x["valor"] for x in linhas), {"estado": "COMPLETO"}, serie=linhas, gravidade=0)]
    for a, b in zip(linhas, linhas[1:]):
        if a["por_dia"] > 0 and b["por_dia"] >= 3 * a["por_dia"] and b["valor"] >= 1e6 and not a["parcial"]:
            vezes = str(round(b["por_dia"] / a["por_dia"], 1)).replace(".", ",")
            out.append(_base("salto_governo", "Salto entre governos",
                             f"Por dia de mandato, {nome} recebeu {vezes} vezes mais no governo {b['governo']} do que no "
                             f"governo {a['governo']}.", "INDÍCIO", b["valor"], {"estado": "COMPLETO"}, gravidade=2))
    return out


def achados(con, entidade: str, ident: str, *, governo: str | None = None, de: str | None = None,
            ate: str | None = None, casos: dict | None = None, territorio=None) -> dict:
    jan = R.janela(governo=governo, de=de, ate=ate)
    if jan is None:
        return {"entidade": entidade, "id": ident, "achados": [], "nota": "Esse governo ainda não começou."}
    de, ate = jan
    if entidade == "cidade":
        if territorio is not None:
            return _achados_cidade(con, territorio, _dig(ident), de, ate, governo, casos)
        terr = _territorio_padrao()
        try:
            return _achados_cidade(con, terr, _dig(ident), de, ate, governo, casos)
        finally:
            if terr is not None:
                terr.close()
    if entidade == "fornecedor":
        cnpj = _dig(ident)
        if len(cnpj) != 14:
            raise ValueError("fornecedor: CNPJ com 14 dígitos")
        nome = _nome_credor(con, cnpj)
        casos = _casos_por_cnpj() if casos is None else casos
        lista = r_origem(con, cnpj, de, ate, governo, nome) + r_sancao_fornecedor(con, cnpj, de, ate, nome)
        if cnpj in casos:
            lista.append(_base("caso", "Caso no acervo", f"Há caso aberto no acervo do JFN sobre {nome}: «{casos[cnpj]}».",
                               "INDÍCIO", 0, {"estado": "COMPLETO"}, gravidade=2))
        if not governo and not de:
            lista += r_governos_fornecedor(con, cnpj, nome)
        lista += r_aditivos(con, de, ate, governo, nome, cnpj=cnpj)
        lista += r_contratacoes(con, de, ate, governo, nome, cnpj=cnpj)
        lista.sort(key=lambda a: (a["regra"] != "origem", -a.get("gravidade", 0), -a["valor"]))
        return {"entidade": entidade, "id": cnpj, "nome": nome, "de": de, "ate": ate, "governo": governo,
                "achados": lista, "metodo": "Regras determinísticas (compliance_agent/achados); OB pela regra _ob_paga."}
    if entidade != "orgao":
        raise ValueError("entidade: orgao, fornecedor ou cidade")
    nome_completo = nome_orgao(con, ident, int(ate[:4]))
    nome = nome_completo.split(" - ")[0].strip() if " - " in nome_completo else nome_completo
    conc = r_concentracao(con, ident, de, ate, governo, nome)
    lista = (conc + r_cruzamento(con, conc[0] if conc else None, nome, ident, ate, casos)
             + r_dezembro(con, ident, de, ate, governo, nome) + r_aditivos(con, de, ate, governo, nome, ug=ident)
             + _sem_cidade_abrindo(con, territorio, ident, de, ate, governo, nome)
             + r_contratacoes(con, de, ate, governo, nome, ug=ident))
    if not governo and not de:
        lista += r_mudanca_governos(con, ident, nome)
    lista.sort(key=lambda a: (a["regra"] != "concentracao", -a.get("gravidade", 0), -a["valor"]))
    return {"entidade": entidade, "id": ident, "nome": nome_completo, "sigla": nome, "de": de, "ate": ate, "governo": governo,
            "achados": lista, "metodo": "Regras determinísticas (compliance_agent/achados); OB pela regra _ob_paga."}
