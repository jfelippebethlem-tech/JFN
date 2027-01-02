# -*- coding: utf-8 -*-
"""Multa aplicada à contratada e depois devolvida, ou trocada por obrigação de fazer.

ORIGEM: SEI-100006/000171/2026 (CRRC, trens): duas sanções pecuniárias de agosto de 2022, R$ 17.243.255,56 no total, trocadas em acordo por obrigações de fazer; doc 12 (124808800). OB paga no mesmo valor.

SINAL: despacho, parecer, acordo ou nota do SIAFE fala em devolver a multa (ou a glosa) da empresa, ou em trocá-la por obrigação de fazer, com valor de R$ 10.000,00 ou mais.
  forte = uma ordem bancária paga do processo tem esse valor; medio = não tem.
FORA (por código): multa devolvida para ser cobrada em parcelas (SEI-210108/000097/2023, Qualybem: a devolução de R$ 1.422.638,81 foi refeita em seis parcelas); pedido negado; cláusula de contrato, multa de
trânsito, parceria, convenção coletiva.
MEDIÇÃO (02/01/2027), nas 16.594 pastas da VM-1: antes, 0. 12.514 processos com papel do tipo lidos; 3 com devolução escrita, 1 parcelada; acende 1, o caso de origem, conferido no original. Não achou caso novo:
a regra fica de vigia para processo que entrar. A taxa de acerto não se mede com um só.
LIMITES: multa que nunca foi aplicada, ou aplicada por valor simbólico, não deixa esse rastro.
INOCENTES NÃO EXCLUÍDAS: recurso provido, retenção em duplicidade, ordem judicial, acordo homologado com contrapartida medida.
Norma: Lei 8.666/1993 arts. 86 e 87; Lei 14.133/2021 art. 156; Lei 13.140/2015 art. 32 (acordo na Administração).
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "multa_devolvida_a_empresa"
MIN_RS = 10_000.0
_TIT = re.compile(r"despacho|correspond|of[íi]cio|decis|parecer|acordo|nota t[eé]c|manifesta|nota de autoriza|solicita|liquida|empenho|desembolso|autoriza", re.I)
_TIT_FORA = re.compile(r"edital|minuta|conven[çc]|folha|certid|sicaf|proposta|estatuto", re.I)
_MULTA = r"(?:multas?|san[çc](?:[ãa]o|[õo]es)\s+pecuni[áa]rias?|glosas?)"
_DEVOLVE = re.compile(rf"\b(?:restitui[çc][ãa]o|devolu[çc][ãa]o|ressarcimento|reembolso|estorno)\s+(?:à\s+empresa\s+|à\s+contratada\s+)?(?:d[oa]s?\s+)?(?:valor(?:es)?\s+)?(?:(?:referentes?|relativ[oa]s?)\s+(?:à|a|ao)s?\s+|retid[oa]s?\s+(?:a\s+t[íi]tulo\s+)?)?(?:d[aeo]s?\s+)?{_MULTA}\b(?!\s+(?:de\s+tr[âa]nsito|ou\s+penalidades\s+impostas))", re.I)
_TROCA = re.compile(rf"\b(?:substitui[çc][ãa]o|convers[ãa]o|cancelamento|revoga[çc][ãa]o)\s+(?:d[aeo]s?\s+)?(?:valor(?:es)?\s+)?(?:d[aeo]s?\s+)?{_MULTA}\b[^.;]{{0,80}}?\b(?:por|em)\s+(?:obriga|investiment|servi[çc]os|obras)", re.I)
_NEGA = re.compile(r"indefir|indeferi|n[ãa]o\s+(?:cabe|acolh|h[áa]|proced|autoriz)|improced|nego\b|contr[áa]ri[oa]\s+[àa]|\bcontratada\s+dever[áa]", re.I)
_PARCELA = re.compile(r"parcelamento\s+d[ae]s?\s+multas?|\d+ª?\s*/\s*\d+\s+parcelas?\s+da\s+multa|multa\s+parcelada", re.I)
_RS = re.compile(rf"R\$\s*({C.MOEDA})(?!\d|,\d)")


def devolucoes(texto: str) -> list[dict]:
    """[{forma, valores, pos}] em que o papel manda devolver ou trocar a multa da contratada e diz o valor. Função pura."""
    texto, out = texto or "", []
    for forma, r, folga in (("devolução", _DEVOLVE, 300), ("substituição", _TROCA, 4000)):
        for m in r.finditer(texto):
            valores = sorted({C.num(v) for v in _RS.findall(texto[max(0, m.start() - folga):m.end() + 300])}, reverse=True)
            if valores and not _NEGA.search(texto[max(0, m.start() - 90):m.start()]):
                out.append({"forma": forma, "valores": valores, "pos": m.start()})
                break
    return out


def multa_parcelada(texto: str) -> bool:
    return bool(_PARCELA.search(texto or ""))


def julgar(ds: list[dict], obs: list[float], parcelada: bool) -> dict | None:
    """{grau, valor, itens}: forte se uma OB paga do processo tem o valor da devolução. Multa parcelada volta à empresa para ser cobrada aos poucos: fora. Função pura."""
    ds = [d for d in ds if max(d["valores"]) >= MIN_RS]
    if not ds or parcelada:
        return None
    pagos = {round(v, 2) for v in obs}
    iguais = [(v, d) for d in ds for v in d["valores"] if v in pagos and v >= MIN_RS]
    valor, d = max(iguais, key=lambda x: x[0]) if iguais else (max(ds[0]["valores"]), ds[0])
    return {"grau": "forte" if iguais else "medio", "valor": valor, "item": d}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ds, parcelada = [], False
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        t = C.ler(pasta, man, d, 80_000) or ""
        parcelada = parcelada or multa_parcelada(t)
        ds += [{**x, "doc": C.numero_doc(d), "titulo": str(d.get("titulo") or "")[:80], "trecho": C.trecho(t, x["pos"], x["pos"] + 200, 140)} for x in devolucoes(t)]
    if not ds:
        return [], {"processos_lidos": 1}
    return [{"processo": C.processo(pasta.name), "ds": ds, "parcelada": parcelada}], {"processos_lidos": 1, "com_devolucao_escrita": 1, "multa_parcelada": int(parcelada)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados = []
    for b in brutos:
        if not (j := julgar(b["ds"], [o["valor"] for o in obs.get(b["processo"], [])], b["parcelada"])):
            continue
        i = j["item"]
        pago = "uma ordem bancária paga do processo tem esse valor" if j["grau"] == "forte" else "nenhuma ordem bancária do processo tem esse valor exato"
        achados.append({"processo": b["processo"], "grau": j["grau"], "prova": f"{i['titulo']}, {i['doc']}: «{i['trecho']}». Valor: R$ {C.fmt(j['valor'])}; {pago}",
                        "porque": ("a multa aplicada à contratada volta para ela, ou é trocada por obrigação de fazer. Pedir o recurso, o parecer e a decisão que derrubou a multa: sem motivo novo, é perdão de penalidade. "
                                   "Inocentes não excluídas: recurso provido, retenção em duplicidade, ordem judicial, acordo homologado com contrapartida medida. "
                                   "Norma: Lei 8.666/1993 arts. 86 e 87; Lei 14.133/2021 art. 156; Lei 13.140/2015 art. 32 (acordo)."),
                        "fonte": "despachos e decisões nos autos (SEI) × SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_lidos", 0), cob, achados, "data/sei_arquivo × SIAFE")
