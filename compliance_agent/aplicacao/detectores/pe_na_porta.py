# -*- coding: utf-8 -*-
"""E10 · `e10.r052_pe_na_porta` — contrato pequeno seguido de contrato muito maior, mesmo fornecedor e mesma unidade
(OCP R052, «pé na porta» / fornecedor-teste) — SOMBRA ⚖️.

Fonte da metodologia: Open Contracting Partnership, «Red flags in public procurement» (2024), indicador R052. A casa já
o aplicava à Prefeitura (`tools/pcrj_ocp_redflags`, ContasRio); aqui vai ao ESTADO (espelho TCE-RJ), lacuna 4.1 de
`docs/TIPOLOGIAS-CORRUPCAO-E-DETECCAO.md` (5/12/2026).

Régua (mesma da Prefeitura; só a cerca é medida nesta base):
  · par = os DOIS PRIMEIROS contratos elegíveis do fornecedor (CNPJ) na unidade, em ordem de data de contratação;
  · 1º ≥ R$ 10.000,00 (valor simbólico é placeholder, fabricava razões absurdas); 2º ≥ R$ 1.000.000,00;
  · ≥ 7 dias entre os dois (mesmo dia = instrumentos do mesmo processo, não fornecedor-teste);
  · (2º − 1º)/1º > CERCA = 2,66 — cerca de Tukey (Q3 + 1,5·IQR) medida em 5/12/2026 sobre 4.777 pares do espelho
    deduplicado (o 2º ≥ 3,66× o 1º); FIXA no código para a conferência recalcular o grupo sem o universo;
  · estatal/ente público fora (contrata direto por natureza).
Estado: INDICIO quando o 1º foi CONTRATAÇÃO DIRETA (forma do SIGA pelo nº SEI) e o 2º veio em até 365 dias — o
«fornecedor-teste» do guia: entra sem disputa e depois leva o grande. Os demais pares acima da cerca: INCERTO (contexto).
Forma não achada no SIGA = INDISPONÍVEL declarado, nunca «direta». Medido 5/12/2026: 38 INDICIO + 92 INCERTO em 4.777
pares (2,7%).

Valor = CONTRATADO (espelho TCE-RJ), não pago. Indício, não acusação: expansão legítima do serviço, piloto que deu certo
e emergência real seguida de licitação são hipóteses inocentes a afastar no processo.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal

from compliance_agent.aplicacao.detectores import Carga, Disparo, elegivel
from compliance_agent.aplicacao.detectores.troca_gestao import contratos_espelho
from compliance_agent.cpf_cnpj import digitos as dig
from compliance_agent.dominio.achado import Fato, Papel
from compliance_agent.lex_conflito import _eh_estatal
from compliance_agent.reporting.intel_base import reais

ID = "e10.r052_pe_na_porta"
UNIDADE = "contrato_tcerj"
VERSAO = "e10-r052-1"
CERCA = 2.66                      # Tukey sobre a diferença relativa, medida 5/12/2026 (4.777 pares)
VALOR_MIN_PRIMEIRO = 10**4        # piso da régua R052 (não é teto de dispensa)
VALOR_MIN_SEGUNDO = 10**6
DIAS_MIN = 7
JANELA_RAPIDA_DIAS = 365
DIRETA = ("Dispensa", "Inexigibilidade", "Pequenas Compras", "Processo Eletrônico de Dispensa", "Lei Fed.")   # única «Lei Fed.»: dispensa COVID
RESSALVA = ("Expansão legítima do serviço, piloto bem-sucedido e emergência real seguida de licitação são hipóteses "
            "inocentes a afastar no processo.")


def formas_siga(con: sqlite3.Connection) -> dict[str, str]:
    """nº SEI normalizado → forma de aquisição do SIGA. Sem a tabela: {} (a forma fica INDISPONÍVEL)."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='contratos_siga'").fetchone():
        return {}
    return dict(con.execute("SELECT sei_norm, MAX(tipo_aquisicao) FROM contratos_siga "
                            "WHERE sei_norm IS NOT NULL AND sei_norm <> '' GROUP BY sei_norm"))


def direta(forma: str | None) -> bool:
    return (forma or "").startswith(DIRETA)


def _grupo(cnpj: str, unidade) -> str:
    return f"{cnpj}|{unidade or '?'}"


def _itens(linhas, formas: dict[str, str]) -> list[dict]:
    out = []
    for proc, num, sei, val, uni, dc, obj, st, cnpj, forn in linhas:
        if str(st or "").strip() == "Cancelado" or not val or float(val) <= 0 or not dig(cnpj):
            continue
        try:
            t = datetime.strptime(str(dc or "")[:10], "%Y-%m-%d")
        except ValueError:
            continue
        out.append({"chave_e9": f"{proc}|{num}", "processo": proc, "unidade": uni, "data": t.date().isoformat(),
                    "valor": float(val), "objeto": obj, "cnpj": dig(cnpj), "fornecedor": forn,
                    "forma": formas.get(sei), "grupo": _grupo(dig(cnpj), uni)})
    return out


def carregar(con: sqlite3.Connection, exercicio: int | None = None) -> Carga:
    linhas, dedup = contratos_espelho(con)
    itens = _itens(linhas, formas_siga(con))
    # o par atravessa exercícios: o escopo filtra pelo ano do 2º contrato em `detectar`, não a carga
    return Carga(itens=itens, contexto={"dedup_espelho": dedup, "exercicio": exercicio})


def grupo_de(d: Disparo) -> str:
    return d.grupo


def carregar_grupo(con: sqlite3.Connection, grupo: str, exercicio: int | None = None) -> Carga:
    linhas, _ = contratos_espelho(con)
    return Carga(itens=[c for c in _itens(linhas, formas_siga(con)) if c["grupo"] == grupo],
                 contexto={"exercicio": exercicio})


def avaliar_par(a: dict, b: dict) -> dict | None:
    """Mede o par (1º, 2º). None se não passa da régua."""
    dias = (datetime.fromisoformat(b["data"]) - datetime.fromisoformat(a["data"])).days
    if (a["valor"] < VALOR_MIN_PRIMEIRO or b["valor"] < VALOR_MIN_SEGUNDO or dias < DIAS_MIN
            or _eh_estatal(b.get("fornecedor"))):
        return None
    razao = (b["valor"] - a["valor"]) / a["valor"]
    if razao <= CERCA:
        return None
    teste = direta(a.get("forma")) and dias <= JANELA_RAPIDA_DIAS
    return {"dias": dias, "multiplo": round(razao + 1, 2), "fornecedor_teste": teste}


def detectar(itens: list[dict], contexto: dict | None = None) -> list[Disparo]:
    ex = (contexto or {}).get("exercicio")
    grupos: dict[str, list[dict]] = {}
    for c in itens:
        if elegivel(c):
            grupos.setdefault(c["grupo"], []).append(c)
    out = []
    for g in sorted(grupos):
        ms = sorted(grupos[g], key=lambda c: (c["data"], str(c["processo"])))
        if len(ms) < 2:
            continue
        a, b = ms[0], ms[1]
        if ex is not None and int(b["data"][:4]) != int(ex):
            continue
        m = avaliar_par(a, b)
        if m is None:
            continue
        forma_a = a.get("forma") or "INDISPONÍVEL (forma não achada no SIGA)"
        obs = (f"{b['fornecedor']} entrou na unidade {b['unidade']} com {reais(a['valor'])} ({forma_a}, {a['data']}) "
               f"e {m['dias']} dias depois levou {reais(b['valor'])} ({b.get('forma') or 'forma INDISPONÍVEL'}): "
               f"{m['multiplo']:.1f}× o primeiro. Valor contratado (espelho TCE-RJ), não pago. {RESSALVA}")
        estado = "INDICIO" if m["fornecedor_teste"] else "INCERTO"
        motivo = "" if m["fornecedor_teste"] else (
            "sinal de contexto: o 1º contrato não foi contratação direta em até 365 dias do 2º"
            if a.get("forma") else "sinal de contexto: forma do 1º contrato INDISPONÍVEL no SIGA")
        fatos = [Fato(papel=Papel.SUPORTE, tipo="contrato", fonte="contratos_tcerj", referencia=str(c["processo"]),
                      valor=Decimal(str(round(c["valor"], 2))), descricao=str(c["objeto"] or "")[:240],
                      dados={"unidade": c["unidade"], "data": c["data"], "forma_siga": c.get("forma"),
                             "ordem": i + 1, "veredito_e9": c.get("e9")})
                 for i, c in enumerate((a, b))]
        out.append(Disparo(
            chave=g, grupo=g, estado=estado, motivo_estado=motivo, observacao=obs, processo=str(b["processo"]),
            entradas={"grupo": g, "cerca": CERCA, "min_1": VALOR_MIN_PRIMEIRO, "min_2": VALOR_MIN_SEGUNDO,
                      "dias_min": DIAS_MIN, "janela": JANELA_RAPIDA_DIAS, "par": [a["chave_e9"], b["chave_e9"]],
                      "formas": [a.get("forma"), b.get("forma")]},
            evidencias=fatos,
            valores={"valor_1": round(a["valor"], 2), "valor_2": round(b["valor"], 2), "multiplo": m["multiplo"],
                     "dias": m["dias"], "forma_1": a.get("forma"), "forma_2": b.get("forma"),
                     "fornecedor_teste": m["fornecedor_teste"], "processo_1": a["processo"]}))
    return out


def resumo(itens: list[dict], disparos: list[Disparo]) -> dict:
    from collections import Counter
    por = Counter(c.get("e9") or "?:SEM_LINHA_E9" for c in itens)
    indet = sum(n for k, n in por.items() if k.startswith("?"))
    return {"universo_contratos": len(itens), "elegiveis": sum(1 for c in itens if elegivel(c)),
            "sem_forma_siga": sum(1 for c in itens if not c.get("forma")), "indeterminados": indet,
            "por_veredito": dict(sorted(por.items())),
            "cobertura": round(1 - indet / len(itens), 4) if itens else None,
            "disparos": len(disparos), "indicios": sum(1 for d in disparos if d.estado == "INDICIO"),
            "soma_segundo": round(sum(d.valores["valor_2"] for d in disparos), 2)}
