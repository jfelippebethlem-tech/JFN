# -*- coding: utf-8 -*-
"""Pagou-se material com nota de «simples faturamento» (CFOP 5922/6922), que por definição sai ANTES da entrega.

ORIGEM (caso do vault, 12/2026): EMATER × Vale Alpino, SEI-520002/000353/2025: bica graduada paga com notas CFOP 5922 (82304, 83053, 83858 …)
e atestado genérico de recebimento, sem nota de remessa nem tíquete de caminhão, embora o contrato mande medir na entrega.

SINAL: nota do fornecedor que recebeu a OB com CFOP 5922 ou 6922 e, no processo, nenhuma nota de remessa dele (5116, 5117, 6116, 6117).
  · forte = uma OB ao emitente, na data da nota ou depois, de 85% a 100% do valor dela (a diferença é a retenção);
  · medio = há OB ao emitente depois da nota, sem valor que a identifique.
O credor da OB tem de aparecer na nota como emitente (o 1º CNPJ que não é do órgão): na Ponte do Pilar, SEI-330001/001005/2024, a nota 5922 é da
siderúrgica para a CONTRATADA, e o Estado paga a medição, não a nota. Fica fora.
Relação de cargas por caminhão junto da nota (até 5 documentos) prova a entrega e cala a regra: Seappa × Mineração Santa Luzia,
SEI-020001/001238/2024, «Relatório de Entrega» com nota, placa, data e toneladas de cada viagem (79612350).

INOCENTES NÃO EXCLUÍDAS: remessa entregue e guardada fora dos autos; CFOP escrito errado pelo emissor; pagamento antecipado autorizado com
garantia (Lei 14.133 art. 145 §1º). Pedir notas de remessa, romaneios ou tíquetes de balança. Indício, não acusação.
Norma: Convênio SINIEF s/nº de 15/12/1970, art. 40 (faturamento e remessa na entrega futura); Lei 4.320/1964 arts. 62 e 63, §2º, III;
Lei 14.133/2021 art. 145.
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C

ID = "nota_de_entrega_futura_paga"
_ENTREGA = re.compile(r"relat[oó]rio de entrega|romaneio|t[ií]quete|\bticket|canhoto|remessa|pesagem", re.I)
_TIT = re.compile(_ENTREGA.pattern + r"|nota[\s_]+fiscal|\bnfs?\b|\bnf-?e\b|danfe|fatura", re.I)
_FUTURA = re.compile(r"(?<![\d.,/-])[56][.]?922(?![\d.,/-])")
_REMESSA = re.compile(r"(?<![\d.,/-])[56][.]?11[67](?![\d.,/-])")
_DIZ = re.compile(r"simples\s+fatura|entrega\s+futura", re.I)
_CNPJ = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")
_PROTOCOLO = re.compile(r"\b\d{15}\s*(?:-|em)?\s*(\d{2}/\d{2}/20\d{2})", re.I)
_DATA = re.compile(r"\b\d{2}/\d{2}/20\d{2}\b")


def ler_nota(texto: str) -> dict | None:
    """{futura, remessa, cnpjs, valor, data} de um DANFE; None se não é nota de mercadoria."""
    t = texto or ""
    if "CFOP" not in t.upper():
        return None
    futura, remessa = bool(_FUTURA.search(t) and _DIZ.search(t)), bool(_REMESSA.search(t))
    if not (futura or remessa):
        return None
    prot = _PROTOCOLO.search(t)                    # sem o protocolo, a data que mais se repete (a de lei citada aparece uma vez)
    datas = [prot[1]] if prot else [d for d, _ in Counter(_DATA.findall(t)).most_common(1)]
    return {"futura": futura, "remessa": remessa, "cnpjs": {re.sub(r"\D", "", x) for x in _CNPJ.findall(t)},
            "valor": max((C.num(x) for x in re.findall(C.MOEDA, t)), default=0.0), "data": C.data_br(datas[0]) if datas else None}


def julgar(notas: list[dict], obs: list[dict]) -> dict | None:
    """Notas de um processo × OB pagas → achado, ou None. A remessa do mesmo emitente nos autos cala a regra."""
    casos, usadas = [], set()                       # cada OB paga uma nota só
    for n in sorted(notas, key=lambda x: str(x["data"])):
        if not n["futura"] or n.get("entregue"):
            continue
        pagas = [o for o in obs if re.sub(r"\D", "", str(o.get("credor") or "")) in n["cnpjs"]
                 and n["data"] and (d := C.data_br(o["data_emissao"])) and d >= n["data"]]
        if not pagas:
            continue
        emit = {re.sub(r"\D", "", str(o["credor"])) for o in pagas}
        if any(r["remessa"] and r["cnpjs"] & emit for r in notas):
            continue
        ob = next((o for o in sorted(pagas, key=lambda o: C.data_br(o["data_emissao"])) if o["numero_ob"] not in usadas
                   and 0.85 * n["valor"] <= float(o["valor"] or 0) <= n["valor"] + 0.01), None)
        usadas.add(ob and ob["numero_ob"])
        casos.append({**n, "ob": ob})
    if not casos:
        return None
    com_ob = [c for c in casos if c["ob"]]
    return {"grau": "forte" if com_ob else "medio", "casos": com_ob + [c for c in casos if not c["ob"]]}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    entregas = [int(d["i"]) for d in sel if _ENTREGA.search(str(d.get("titulo") or ""))]
    notas = [{**n, "doc": C.numero_doc(d), "entregue": any(abs(int(d["i"]) - e) <= 5 for e in entregas)}
             for d in sel if (n := ler_nota(C.ler(pasta, man, d, teto=200000)))]
    futuras = any(n["futura"] for n in notas)
    return ([{"processo": C.processo(pasta.name), "notas": notas}] if futuras else []), {"processos_com_nota_5922": int(futuras)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados = []
    for b in brutos:
        r = julgar(b["notas"], obs.get(b["processo"], []))
        if not r:
            continue
        prova = "; ".join(f"{c['doc']}: nota de R$ {C.fmt(c['valor'])}, {c['data']:%d/%m/%Y}, CFOP de simples faturamento"
                          + (f", paga pela {c['ob']['numero_ob']} de {c['ob']['data_emissao']} (R$ {C.fmt(float(c['ob']['valor']))})"
                             if c["ob"] else "") for c in r["casos"][:4])
        achados.append({
            "processo": b["processo"], "grau": r["grau"], "notas_de_entrega_futura": len(r["casos"]), "prova": prova,
            "porque": ("nota de simples faturamento sai antes da entrega; sem a nota de remessa (CFOP 5116 ou 5117), os autos não provam que "
                       "o material chegou. Inocentes não excluídas: remessa guardada fora dos autos; CFOP errado; antecipação com garantia. "
                       "Pedir notas de remessa, romaneios e tíquetes"),
            "fonte": "nota fiscal nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_doc_do_tipo", 0), cob, achados, "data/sei_arquivo × SIAFE")
