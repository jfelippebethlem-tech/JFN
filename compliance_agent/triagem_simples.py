# -*- coding: utf-8 -*-
"""Triagem de processo SIMPLES para a perícia integral — vai ao Sonnet, não ao Opus (dono, 29/11/2026: «contratos
abaixo de 1 mi, contratos padrão e recorrentes de luz, água, combustível, ticket alimentação; e repasses apenas a
órgãos públicos ou de órgãos públicos: cidades, governo federal, Banco do Brasil, Caixa, governo do estado»).

Regras (a primeira que casa decide; processo MISTO não é simples):
  repasse_publico   — TODAS as OBs pagas vão a credor público: BB/CEF (CNPJ básico), UG do Estado (código de 6
                      dígitos no lugar do CNPJ) ou nome que COMEÇA por ente/fundo público. «… do Estado do Rio de
                      Janeiro» no meio do nome de sindicato ou associação NÃO conta (controle negativo no teste).
  conta_recorrente  — TODAS as OBs vão a CNPJ da lista fechada abaixo (energia, água, combustível, alimentação),
                      tirada dos credores REAIS do SIAFE em 29/11/2026. Regex por nome dava falso positivo
                      perigoso (empreiteira «Hydra Engenharia e Saneamento», pavimentadora «PAVIBRAS», «LE CARD» × Cardoso).
  valor_baixo       — contrato (TCE-RJ ou SIGA) < R$ 1 mi; sem contrato, o MAIOR entre empenhado (NE) e pago (OB)
                      < R$ 1 mi. Sem base nenhuma: não é simples (fica com o Opus).
A fonte de recurso NÃO entra: contrato privado pago com dinheiro de convênio federal não é simples."""
from __future__ import annotations

import re
import sqlite3

TETO_VALOR = 1_000_000.00

# CNPJ básico → (categoria, credor como está no SIAFE)
CONTAS = {
    "60444437": ("energia", "Light Serviços de Eletricidade S/A"),
    "33050071": ("energia", "Ampla Energia e Serviços S.A. (Enel RJ)"),
    "19527639": ("energia", "Energisa Minas Rio — Distribuidora de Energia S.A."),
    "33249046": ("energia", "Energisa Nova Friburgo — Distribuidora de Energia S.A."),
    "33352394": ("agua", "Companhia Estadual de Águas e Esgotos — CEDAE"),
    "42644220": ("agua", "Águas do Rio 4 SPE S.A."),
    "42310775": ("agua", "Águas do Rio 1 SPE S.A."),
    "02150336": ("agua", "Águas de Niterói S/A"),
    "42353180": ("agua", "Iguá Rio de Janeiro S.A."),
    "02013199": ("agua", "Concessionária Águas de Juturnaíba S/A"),
    "34274233": ("combustivel", "Vibra Energia S.A. (ex-Petrobras Distribuidora)"),
    "00604122": ("combustivel", "Trivale Instituição de Pagamento (cartão de abastecimento)"),
    "12039966": ("combustivel", "Link Card Administradora de Benefícios"),
    "69034668": ("alimentacao", "Pluxee/Sodexo Benefícios"),
    "19207352": ("alimentacao", "Le Card Administradora de Cartões"),
    "02535864": ("alimentacao", "VR Benefícios"),
    "02959392": ("alimentacao", "Up Brasil Administração e Serviços"),
    "04740876": ("alimentacao", "Alelo S/A"),
}
BANCOS_PUBLICOS = {"00000000": "Banco do Brasil S/A", "00360305": "Caixa Econômica Federal"}
_RE_ENTE = re.compile(r"^\W*(\d[\d.\- ]*-\s*)?(munic[ií]pio|prefeitura|fundo (municipal|estadual|nacional)|tesouro|"
                      r"uni[aã]o\b|minist[eé]rio|secretaria (de estado|municipal|do tesouro))", re.I)


def _digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _nomes(con, credores: set[str]) -> dict[str, str]:
    if not credores:
        return {}
    q = ",".join("?" * len(credores))
    try:
        return {c: n for c, n in con.execute(
            f"SELECT credor, MAX(nome_credor) FROM ob_orcamentaria_siafe WHERE credor IN ({q}) GROUP BY credor",
            sorted(credores))}
    except sqlite3.Error:
        return {}


def _publico(credor: str, nome: str | None) -> bool:
    d = _digitos(credor)
    if len(d) == 14 and d[:8] in BANCOS_PUBLICOS:
        return True
    if len(d) == 6 and d == str(credor).strip():                     # UG do Estado no lugar do CNPJ
        return True
    return bool(nome and _RE_ENTE.search(nome))


def _valor_contrato(con, numero: str) -> float | None:
    chave = _digitos(numero)
    vals = []
    for t in ("contratos_tcerj", "contratos_siga"):
        try:
            vals += [v for (v,) in con.execute(f"SELECT valor_contrato FROM {t} WHERE sei_norm = ?", (chave,))
                     if v is not None]
        except sqlite3.Error:
            pass
    return max(vals) if vals else None


def _empenhado(con, numero: str) -> float:
    from compliance_agent.dominio.processo_id import analisar
    pid = analisar(numero)
    if not pid:
        return 0.0
    try:
        rows = con.execute("SELECT processo, valor FROM ne_siafe WHERE processo LIKE ?",
                           (f"%{pid.curta.split('/')[-1]}%",)).fetchall()
    except sqlite3.Error:
        return 0.0
    return float(sum(v or 0.0 for p, v in rows if (analisar(p) and analisar(p).curta == pid.curta)))


def classificar(numero: str, ob: dict | None, con: sqlite3.Connection) -> dict:
    """{simples, regra, motivo, ...}. `ob` = o dict de `ob_processo.obs_por_processo` do processo (OBs PAGAS)."""
    obs = [o for o in ((ob or {}).get("obs") or []) if o.get("credor")]
    credores = {str(o["credor"]).strip() for o in obs}
    if obs:
        cats = {CONTAS[_digitos(c)[:8]][0] for c in credores if len(_digitos(c)) == 14 and _digitos(c)[:8] in CONTAS}
        if all(len(_digitos(c)) == 14 and _digitos(c)[:8] in CONTAS for c in credores):
            return {"simples": True, "regra": "conta_recorrente", "categorias": sorted(cats),
                    "motivo": f"todas as {len(obs)} OB(s) a concessionária/cartão de {', '.join(sorted(cats))}"}
        nomes = _nomes(con, credores)
        if all(_publico(c, nomes.get(c)) for c in credores):
            return {"simples": True, "regra": "repasse_publico",
                    "motivo": f"todas as {len(obs)} OB(s) a órgão público ({len(credores)} credor(es))"}
    pago = float((ob or {}).get("total") or 0.0)
    contrato = _valor_contrato(con, numero)
    if contrato is not None:
        ref, fonte = contrato, "contrato"
    else:
        ref, fonte = max(_empenhado(con, numero), pago), "empenho_e_ob"
    if ref and ref < TETO_VALOR and pago < TETO_VALOR:
        return {"simples": True, "regra": "valor_baixo", "valor_ref": round(ref, 2), "fonte_valor": fonte,
                "motivo": f"valor de referência R$ {ref:,.2f} ({fonte}) abaixo de R$ 1 mi"}
    return {"simples": False, "regra": None, "valor_ref": round(ref, 2) if ref else None, "fonte_valor": fonte,
            "motivo": "não é conta recorrente, repasse público nem valor abaixo de R$ 1 mi" if ref else
                      "sem valor de referência (contrato, empenho e OB ausentes) — fica com o Opus"}
