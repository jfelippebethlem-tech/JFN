# -*- coding: utf-8 -*-
"""O dinheiro da parceria sai da conta específica para outra conta da PRÓPRIA entidade, onde o extrato já não mostra a quem se pagou.

ORIGEM (caso do vault, 12/2026): SEEL × IDJ, SEI-300001/002302/2025: no extrato da conta do termo há «TRANSF CC PARA CC PJ INSTITUTO DO
DESPORTO E JUVENTUD», de R$ 1.000.000,00, e «PIX ENVIADO DES: INSTITUTO DO DESPORTO», de R$ 400.000,00.

SINAL: linha de extrato bancário (formato Bradesco) com transferência ou PIX enviado cujo favorecido é a entidade que recebeu a OB do Estado.
  · forte = as saídas somam 10% ou mais do que entrou por OB, ou R$ 500 mil;   · medio = R$ 10 mil ou mais;   · abaixo disso, nada.
O que a entidade devolveu à conta aparece na prova e não apaga a saída: no IDJ, R$ 1.000.000,00 saíram em 30/12/2025 e voltaram em
10/04/2026, depois de mais de três meses fora da conta. O banco corta o nome: bastam 14 letras iguais desde o começo.
Transferência para conta POUPANÇA («PARA CP») é aplicação da própria parceria e fica fora (MCS, SEI-300001/003004/2026, R$ 5.641.060,86).

INOCENTES NÃO EXCLUÍDAS: reembolso de despesa que a entidade adiantou, com nota; provisão trabalhista em conta própria prevista no plano de
trabalho; transferência errada, devolvida no mesmo dia. Pedir o extrato da conta de destino e as notas. Indício, não acusação.
Norma: Lei 13.019/2014 arts. 51 (conta específica), 53 e §1º (pagamento por transferência identificada ao beneficiário final) e 73.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "conta_da_parceria_para_a_propria_osc"
MIN_VALOR, FORTE_VALOR, FORTE_FATIA, LETRAS = 10_000.0, 500_000.0, 0.10, 14
_TIT = re.compile(r"extrato|presta[cç][aã]o de contas|concilia[cç]", re.I)
_TIT_FORA = re.compile(r"publica|contrato|di[aá]rio oficial|\bD\.?O\b|SIGA|PNCP|\bata\b", re.I)
_LINHA = re.compile(r"(?:TRANSF\w* (?:CC|C/C) (?:PARA|P/) (?:CC|C/C)(?: P[JF])?|PIX ENVIADO DES:|TED\W{1,3}(?:TRANSF\w* )?ELET\w* DISPON\w* DEST\w*\.?)\s+"
                    r"([A-Z][A-Z .&-]{8,60}?)\s+(?:\d{2}/\d{2}\s+)?\d{3,9}\s+-((?:\d{1,3}\.)*\d{1,3},\d{2})(?!\d)")
_VOLTA = re.compile(r"(?:PIX RECEBIDO REM:|TRANSF\w* (?:CC|C/C) (?:PARA|P/) (?:CC|C/C)(?: P[JF])?|TED\W{1,3}(?:TRANSF\w* )?ELET\w* DISPON\w* REMET\w*\.?)\s*"
                    r"([A-Z][A-Z .&-]{8,60}?)\s+(?:\d{2}/\d{2}\s+)?\d{3,9}\s+((?:\d{1,3}\.)*\d{1,3},\d{2})(?!\d)")


def ler_extrato(texto: str) -> dict:
    """{saidas, voltas}: listas de (favorecido ou remetente, valor)."""
    t = re.sub(r"\s+", " ", texto or "")
    return {"saidas": [(a.strip(), C.num(v)) for a, v in _LINHA.findall(t)], "voltas": [(a.strip(), C.num(v)) for a, v in _VOLTA.findall(t)]}


def mesma_entidade(no_extrato: str, credor: str) -> bool:
    a, b = (re.sub(r"[^a-z0-9]+", " ", C.norm(x)).strip() for x in (no_extrato, credor))
    return min(len(a), len(b)) >= LETRAS and (a.startswith(b) or b.startswith(a))


def julgar(lancamentos: list[dict], credores: dict[str, float]) -> dict | None:
    """Extratos de um processo × {credor da OB: total pago} → achado, ou None."""
    for nome, pago in credores.items():
        saidas = [x for x in lancamentos if x["saida"] and mesma_entidade(x["nome"], nome)]
        voltou = round(sum(x["valor"] for x in lancamentos if not x["saida"] and mesma_entidade(x["nome"], nome)), 2)
        total = round(sum(x["valor"] for x in saidas), 2)
        if total >= MIN_VALOR:
            forte = total >= FORTE_VALOR or (pago and total >= FORTE_FATIA * pago)
            return {"grau": "forte" if forte else "medio", "credor": nome, "total": total, "voltou": voltou, "saidas": sorted(saidas, key=lambda x: -x["valor"])}
    return None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    lanc: dict[tuple, dict] = {}
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        r = ler_extrato(C.ler(pasta, man, d))
        for saida, itens in ((True, r["saidas"]), (False, r["voltas"])):
            vistos: dict[tuple, int] = {}
            for nome, v in itens:                   # o mesmo extrato juntado em dois documentos conta uma vez
                n = vistos[(nome, v)] = vistos.get((nome, v), 0) + 1
                lanc.setdefault((saida, nome, v, n), {"saida": saida, "nome": nome, "valor": v, "doc": C.numero_doc(d)})
    com = any(x["saida"] for x in lanc.values())
    return ([{"processo": C.processo(pasta.name), "lancamentos": list(lanc.values())}] if com else []), {"processos_com_extrato_lido": int(com)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados = []
    for b in brutos:
        cred: dict[str, float] = {}
        for o in obs.get(b["processo"], []):
            if len(re.sub(r"\D", "", str(o.get("credor") or ""))) == 14 and o.get("nome_credor"):
                cred[o["nome_credor"]] = cred.get(o["nome_credor"], 0.0) + float(o["valor"] or 0)
        r = julgar(b["lancamentos"], cred)
        if r:
            achados.append({
                "processo": b["processo"], "grau": r["grau"], "total_para_a_propria": r["total"],
                "prova": (f"{len(r['saidas'])} saídas da conta da parceria para a própria entidade, R$ {C.fmt(r['total'])} "
                          f"(voltaram R$ {C.fmt(r['voltou'])}): "
                          + "; ".join(f"R$ {C.fmt(x['valor'])} ({x['doc']})" for x in r["saidas"][:5])),
                "porque": ("na parceria, cada pagamento sai da conta específica direto para quem prestou o serviço; ao passar pela conta da entidade, "
                           "o destino final some do extrato. Inocentes não excluídas: reembolso com nota, provisão trabalhista prevista no plano, "
                           "erro devolvido no mesmo dia. Pedir o extrato da conta de destino"),
                "fonte": "extrato bancário nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_extrato_lido", 0), cob, achados, "data/sei_arquivo × SIAFE")
