# -*- coding: utf-8 -*-
"""Fornecedor que acompanha o servidor — ideia 1 de `docs/TIPOLOGIAS-CORRUPCAO-E-DETECCAO.md` §10 (dono, 05/12/2026:
«pode fazer quem era o gestor sim… quem são os fiscais e gestores dos contratos»).

Pergunta: o MESMO servidor foi designado gestor/fiscal de contratos do MESMO fornecedor em unidades gestoras
DIFERENTES, e esse fornecedor quase não contrata com o resto do Estado? Na captura de um órgão, o servidor que muda de
casa leva o fornecedor junto — a relação é com a pessoa, não com o órgão.

Fontes: `doerj_agentes_contrato` (designação no DOERJ: processo SEI, papel, nome, ID funcional — trecho literal de
prova) × `contratos_siga` (o contrato do mesmo processo SEI: UG, fornecedor, CNPJ, valor, assinatura). A ponte é o
número do processo SEI (16 dígitos): medido em 06/12/2026, 2.666 dos 3.574 processos das designações estão no SIGA.

SINAL, nunca achado. Hipóteses inocentes tratadas no código:
  · fornecedor presente em todo o Estado (Correios, concessionária, cartão-combustível) → exige que o fornecedor
    tenha contrato em no máximo `max_ugs_fornecedor` UGs no SIGA inteiro;
  · homônimo → a pessoa é ID funcional + nome (sem acento/caixa), nunca só o nome;
  · o mesmo contrato visto duas vezes, ou o MESMO processo lançado em duas UGs (sucessão de órgão: SEAPPA → SEDIPAF,
    PMERJ → SEPM; órgão × fundo) → só conta UG cujo processo é só dela, e exige `min_ugs` processos distintos;
  · a mesma casa com várias UGs (UERJ central × Hospital Universitário; CGE × FACI) → exige `min_ugs` ÓRGÃOS
    distintos (2 primeiros dígitos da UG);
  · a casa do servidor autua para outras UGs (Casa Civil conduz a compra corporativa da SEPLAG) → exige processos
    abertos por órgãos DIFERENTES no SEI (os 6 primeiros dígitos do número).
Não tratado (quem confirma é a leitura): servidor de órgão central designado para contratos de vários órgãos por
ofício (ex.: contrato corporativo); fornecedor de nicho legítimo (poucos no mercado). Ordem no tempo (o servidor
chegou antes do fornecedor?) fica para quando o DOERJ retroativo 2021–2025 entrar.

    python -m compliance_agent.fornecedor_segue_servidor
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import defaultdict
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "data" / "compliance.db"


def _digitos(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def _pessoa(idf: str, nome: str) -> str:
    n = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode().upper()
    return _digitos(idf) + "|" + " ".join(n.split())


def _orgao(ug: str | None) -> str:
    """Órgão da UG no SIAFE-RJ = os 2 primeiros dígitos (404310 UERJ central × 404340 Hospital Universitário; 500100 CGE
    × 506100 FACI, o fundo dela). Conservador: troca DENTRO da mesma família de órgãos não conta como «mudou de casa»."""
    return (ug or "")[:2]


def _ugs_por_orgao(contratos: list[dict], ugs: set[str]) -> set[str]:
    """Secretaria extinta e a que a sucedeu contam uma vez: quem mudou foi o órgão, não o servidor (24/12/2026: 6 de 33
    grupos eram a SEINFRA virando SEIC/SEIOP). Sem data de assinatura vale o ano do processo."""
    from compliance_agent.ugs import somar_por_orgao
    primeira: dict[str, str] = {}
    for c in contratos:
        dia = c["assinatura"] or f"{(c['processo'] or '')[-4:]}-12-31"
        primeira[c["ug"]] = min(dia, primeira.get(c["ug"], dia))
    return set(somar_por_orgao(dict.fromkeys(ugs, 1), primeira))


def fornecedor_segue_servidor(db_path: str | Path | None = None, *, min_ugs: int = 2, max_ugs_fornecedor: int = 6,
                              limite: int = 200) -> dict:
    con = sqlite3.connect(f"file:{db_path or DB}?mode=ro", uri=True, timeout=60)
    try:
        designados = defaultdict(set)                       # sei (16 dígitos) → {(pessoa, nome, idf, papel)}
        for proc, papel, nome, idf in con.execute(
                "SELECT processo_sei, papel, nome, id_funcional FROM doerj_agentes_contrato"):
            sei = _digitos(proc)
            if len(sei) == 16 and _digitos(idf):
                designados[sei].add((_pessoa(idf, nome), nome, idf, papel))
        ugs_forn = dict(con.execute(
            "SELECT cnpj, COUNT(DISTINCT cod_ug) FROM contratos_siga WHERE length(cnpj) = 14 GROUP BY cnpj"))
        par = defaultdict(list)                              # (pessoa, cnpj) → contratos
        nomes = {}
        for sei, ug, unidade, cnpj, forn, valor, assin, proc, obj in con.execute(
                "SELECT sei_norm, cod_ug, unidade, cnpj, fornecedor, valor_contrato, data_assinatura, processo, objeto "
                "FROM contratos_siga WHERE length(cnpj) = 14"):
            for pessoa, nome, idf, papel in designados.get(sei or "", ()):
                par[(pessoa, cnpj)].append({"processo": proc, "ug": ug, "unidade": unidade, "papel": papel,
                                            "valor_contrato": valor, "assinatura": assin,
                                            "objeto": (obj or "")[:160]})
                nomes[(pessoa, cnpj)] = (nome, idf, forn)
        grupos = []
        for (pessoa, cnpj), cs in par.items():
            # cada UG conta só pelo processo que é DELA: o mesmo processo lançado em duas UGs (sucessão de órgão,
            # órgão × fundo) é um contrato só (06/12/2026: 74 de 97 grupos da 1ª rodada eram isso)
            ugs_do_proc = defaultdict(set)
            for c in cs:
                ugs_do_proc[_digitos(c["processo"])].add(c["ug"])
            ugs = _ugs_por_orgao(cs, {next(iter(u)) for u in ugs_do_proc.values() if len(u) == 1})
            if len(ugs_do_proc) < min_ugs or len({_orgao(u) for u in ugs}) < min_ugs:
                continue
            if len({p[:6] for p in ugs_do_proc}) < min_ugs:
                continue        # autuados pela MESMA casa no SEI (Casa Civil compra para a SEPLAG): não mudou de casa
            total = ugs_forn.get(cnpj, 0)
            if len(ugs) < min_ugs or total > max_ugs_fornecedor:
                continue
            nome, idf, forn = nomes[(pessoa, cnpj)]
            unicos = {c["processo"]: c for c in cs}
            grupos.append({"servidor": nome, "id_funcional": idf, "cnpj": cnpj, "fornecedor": forn,
                           "ugs_com_o_servidor": len(ugs), "ugs_do_fornecedor": total,
                           "cobertura": round(len(ugs) / max(total, 1), 2),
                           "valor_contratos": round(sum(c["valor_contrato"] or 0 for c in unicos.values()), 2),
                           "contratos": sorted(unicos.values(), key=lambda c: c["assinatura"] or "")})
        grupos.sort(key=lambda g: (-g["cobertura"], -g["ugs_com_o_servidor"], -g["valor_contratos"]))
        return {"ok": True, "n": len(grupos), "grupos": grupos[:limite],
                "natureza": "SINAL — vínculo servidor × fornecedor em UGs diferentes; não lê a contratação",
                "criterio": (f"mesmo servidor (ID funcional + nome) designado em contratos do mesmo CNPJ em ≥ {min_ugs} "
                             f"órgãos (UGs de processos distintos); fornecedor com contrato em ≤ {max_ugs_fornecedor} UGs no SIGA"),
                "ressalva": ("Indício ≠ acusação. Designação pode ser por ofício (órgão central, contrato corporativo) e "
                             "o fornecedor pode ser de nicho. Confirmar na leitura: quem pediu a contratação, como o "
                             "fornecedor foi escolhido em cada UG e a ordem no tempo.")}
    finally:
        con.close()


if __name__ == "__main__":
    import json
    r = fornecedor_segue_servidor()
    print(json.dumps({k: v for k, v in r.items() if k != "grupos"}, ensure_ascii=False))
    for g in r["grupos"][:25]:
        print(json.dumps({k: v for k, v in g.items() if k != "contratos"}, ensure_ascii=False))
