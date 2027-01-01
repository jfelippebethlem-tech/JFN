# -*- coding: utf-8 -*-
"""Serviço encomendado sem contrato: o ofício manda a empresa seguir servindo e já garante a indenização por termo de ajuste de contas.

ORIGEM (TACs da Fundação Saúde, 01/01/2027): SEI-080002/010765/2026, Nova Rodovia no HEAL: o ofício 199 (130248384), de 27/02/2026, requisita o serviço «garantindo-se a
indenização por Termo de Ajuste de Contas, no período de 01 à 31 de março de 2026» e fala em «prestação ora autorizada»; 2026OB17533, R$ 1.098.322,64 (médio: a captura não traz a assinatura).
Forte: SEI-080002/019031/2024, ofício 563 (81748043), assinado em 30/07/2024 para agosto; 2024OB27725, R$ 957.373,45.

POR QUE IMPORTA: a indenização é para o serviço que já aconteceu sem contrato. Aqui a falta de contrato foi decidida antes de o serviço começar, por quem podia contratar: é
contratação verbal com preço a definir depois, e quem deu causa está escrito no ofício.

SINAL: ofício nos autos que pede a continuidade do serviço e promete a indenização.
  · forte = assinado antes do começo do período, e o processo tem OB paga;
  · medio = assinado com o período em curso; ou sem OB na base; ou a data é a do texto, sem assinatura legível; ou o período não se leu.
FORA (por código): ofício que cita o pagamento por contrato, pedido da própria empresa, despacho que narra o ofício de outro, ofício assinado depois do período.
LIMITE: o ofício anexado pode ser o de outro mês (7 de 244 conferidos com o período do extrato do Diário).
Medido na VM-1 (16.594 pastas): 4.238 processos com ofício, 289 com a encomenda (212 fortes, 77 médios). Falta o acervo inteiro.
INOCENTES NÃO EXCLUÍDAS: serviço essencial que não podia parar. Explica a urgência, não a falta da contratação emergencial (Lei 14.133/2021, art. 75, VIII).
Norma: Lei 14.133/2021 art. 95, § 2º, e art. 149; Lei 4.320/1964 art. 60; Decreto estadual 47.283/2020; Enunciado 8 da PGE-RJ.
"""
from __future__ import annotations

import calendar
import re

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C

ID = "tac_encomendado"
_TIT = re.compile(r"of[ií]cio|\bOF\b|prorrog|continuidade", re.I)
_PEDE = re.compile(r"\b(?:requisitamos|solicitamos|requisito|solicito)\b.{0,700}?\b(?:prestacao d|fornecimento|manutencao|continuidade|permanec\w+|prossig\w+|sigam|continu\w+)")
_GARANTE = re.compile(r"garantindo ?-? ?s[ec] a indenizacao|garantid[ao] a indenizacao|(?:servicos?,|\brequisitamos\b.{5,250}?) em carater indenizatorio")
_ASS = re.compile(r"assinado eletronicamente por .{3,160}?,?\s*em\s+(\d{2}/\d{2}/\d{4})")
_FECHO = re.compile(r"rio de janeiro\s*,\s*(\d{1,2})\s+(?:de\s+)?" + C.MES + r"\s+(?:de\s+)?(20\d{2})")
_DIA = r"(\d{1,2})(?:o|º)?"
_ANO = r" (?:de )?(20\d{2})"      # «30 de junho 2024»
_ATE = r"\s*(?:a|ate|e)\s*"
_PERIODOS = (
    re.compile(r"(\d{2})/ ?(\d{2})/(20\d{2})(?:" + _ATE + r"(\d{2})/ ?(\d{2})/(20\d{2}))?"),
    re.compile(_DIA + r" ?de " + C.MES + r"(?: de (20\d{2}))?" + _ATE + _DIA + r" ?de " + C.MES + _ANO),
    re.compile(_DIA + _ATE + _DIA + r" ?de " + C.MES + _ANO),
    re.compile(_DIA + r" ?de " + C.MES + _ANO))


def _periodo(t: str):
    """(início, fim) do primeiro período escrito no trecho; fim None se o ofício só diz «a contar de»."""
    barra, dois, um, so = _PERIODOS
    if m := barra.search(t):
        return C.data_ymd(m[3], m[2], m[1]), C.data_ymd(m[6], m[5], m[4]) if m[4] else None
    if m := dois.search(t):
        return C.data_ymd(m[3] or m[6], C.mes_num(m[2]), m[1]), C.data_ymd(m[6], C.mes_num(m[5]), m[4])
    if m := um.search(t):
        mes, ano = C.mes_num(m[3]), int(m[4])
        return C.data_ymd(ano, mes, m[1]), C.data_ymd(ano, mes, min(int(m[2]), calendar.monthrange(ano, mes)[1]))      # «01 a 31 de junho»
    if m := so.search(t):
        return C.data_ymd(m[3], C.mes_num(m[2]), m[1]), None
    return None, None


def ler(texto: str) -> dict | None:
    """{em, assinado, ini, fim, trecho} do ofício que encomenda o serviço com indenização garantida."""
    t = C.norm(texto)
    p = _PEDE.search(t)
    g = _GARANTE.search(t, p.start()) if p else None
    if not g or g.start() - p.start() > 1500:
        return None
    dias = [d for x in _ASS.findall(t) if (d := C.data_br(x)) and possivel(d)]
    f = _FECHO.search(t)
    em = min(dias) if dias else C.data_ymd(f[3], C.mes_num(f[2]), f[1]) if f else None
    if not em:
        return None
    corpo = re.split(r"atenciosamente|outrossim|documento assinado", t[g.start():g.end() + 200])[0]      # a data e o nome de quem assina ficam fora
    ini, fim = _periodo(corpo)
    return {"em": em, "assinado": bool(dias), "ini": ini, "fim": fim, "trecho": corpo[:g.end() - g.start() + 110].strip()}


def grau(d: dict, obs: list[dict]) -> str | None:
    if d["fim"] and d["em"] > d["fim"]:
        return None
    return "forte" if obs and d["assinado"] and d["ini"] and d["em"] < d["ini"] else "medio"


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ds = [{**r, "doc": C.numero_doc(d)} for d in sel if (r := ler(C.ler(pasta, man, d, teto=30000)))]
    return ([{"processo": C.processo(pasta.name), "oficios": ds}] if ds else []), {"processos_com_oficio": 1, "processos_com_encomenda": int(bool(ds))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados = []
    for b in brutos:
        os = obs.get(b["processo"]) or []
        julgados = [(g, d) for d in b["oficios"] if (g := grau(d, os))]
        if not julgados:
            continue
        g, d = min(julgados, key=lambda x: (x[0] != "forte", x[1]["em"]))
        quando = (f"para o período de {d['ini']:%d/%m/%Y}" + (f" a {d['fim']:%d/%m/%Y}" if d["fim"] else " em diante")) if d["ini"] else "sem período legível"
        pago = C.pago(os)
        achados.append({
            "processo": b["processo"], "grau": g, "valor_pago": pago, "fato": b["processo"],
            "prova": f"{d['doc']}: ofício {'assinado' if d['assinado'] else 'datado'} em {d['em']:%d/%m/%Y}, {quando}: «{d['trecho']}»"
                     + (f"; OB {', '.join(o['numero_ob'] for o in os[:4])}, R$ {C.fmt(pago)}" if os else "; sem OB localizada na base"),
            "porque": ("a indenização serve para o que já foi prestado sem contrato; aqui o órgão pediu o serviço e prometeu o pagamento antes, em vez de contratar. Inocente não "
                       "excluída: serviço essencial, que explica a pressa e não a falta da contratação emergencial. Identificar quem assinou e quantos meses seguidos foram assim"),
            "fonte": "ofício nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_oficio", 0), cob, achados, "data/sei_arquivo × SIAFE")
