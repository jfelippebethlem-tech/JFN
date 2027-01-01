# -*- coding: utf-8 -*-
"""Atesto do serviço, ou certidão de que a liquidação está regular, assinado depois de a Ordem Bancária já ter saído.

ORIGEM (perícia, 01/01/2027): ITERJ × MGS Clean, SEI-330005/000018/2025: o atestado da NF 10815 (112465651) é datado de 09/09/2025, mas os dois fiscais só o assinaram em 04/02/2026;
a 2025OB00593, de R$ 107.618,72, é de 16/09/2025. SEEDUC, SEI-030001/061034/2024: certidão de R$ 110.000,00 (83617673) assinada em 30/10/2024; as 11 OB são de 16/09/2024.
A irmã `atesto_depois_da_ob` (`pessoas_tac`) já fazia a pergunta, mas só lê os processos com termo de ajuste de contas: por isso calou nos dois.

SINAL: a PRIMEIRA assinatura do atesto é 3 dias úteis ou mais posterior à última OB da mesma despesa. A despesa é a mesma se o atesto cita a NL da OB, ou se bate o mês do serviço, o valor
(a OB vale de 80% a 100% do atestado, pela retenção; várias OB de credores diferentes têm de somar o atestado) e o credor.
  forte = atesto do serviço, e nem a data escrita no papel é anterior à OB; medio = o papel é de até o dia da OB e só a assinatura atrasou, ou é a certidão da contabilidade;
  fraco = a certidão, quando o atesto do serviço já existia antes da OB.
FORA (por código): outro atesto da mesma nota, ou do mesmo mês e valor, assinado até a OB ou com assinatura que não se lê; papel que retifica ou substitui outro; papel de dois meses;
outra OB igual depois da assinatura; mês digitado errado (SEI-140001/055134/2024: «janeiro/2025» no papel de janeiro de 2026, pago treze dias depois de assinado); OB emitida dentro do próprio mês do serviço (ali a «competência» da OB pode ser a do pagamento).
Também fora: papel refeito em até 15 dias com outro mês (SEI-150016/014401/2024); segunda certidão do mês, com a primeira anterior à OB (SEI-210001/019099/2024).
MEDIÇÃO (1º/01/2027, 16.594 pastas da VM-1; o acervo inteiro falta): 16.418 atestos lidos, 257 sem assinatura legível, 671 processos sem OB; acendem 11 processos: 0 forte, 9 médios,
2 fracos. Dez são certidões da contabilidade da SEEDUC, de 3 a 34 dias úteis depois da OB. 061034/2024 não tem o documento na VM-1: só o teste o cobre.
INOCENTES NÃO EXCLUÍDAS: atesto anterior fora do arquivo ou dado na própria nota fiscal, com carimbo; documento reassinado depois de corrigido. Prova a ordem das datas, não serviço não prestado.
Norma: Lei 4.320/1964 arts. 62 e 63, §2º, III (só se paga depois da liquidação, feita com o comprovante da prestação); Lei estadual 287/1979 arts. 90 a 92; Lei 14.133/2021 art. 140.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.autorizo_depois_da_ob import uteis
from compliance_agent.padroes.ratificacao_depois_da_ob import _nomeia

ID = "atesto_assinado_depois_da_ob"
MINIMO_DIAS, RETENCAO, PROXIMA_OB, CORRECAO = 3, 0.80, timedelta(days=45), timedelta(days=15)
_TIT = re.compile(r"atest|liquida[cç][aã]o d[ae] despesa", re.I)
_FORA = re.compile(r"minuta|habilita|capacidade|solicita|anexo|nota fiscal|\bnf|cancelad|de exame|vistoria", re.I)
_ATESTO = re.compile(r"\batest(?:o|a|amos|ado que)\b")
_CERTIDAO = re.compile(r"regularidade da liquidac")
_REFEITO = re.compile(r"em substituicao|\bretific|torna(?:r|ndo)? sem efeito|republica|reassina|\bratific")
_ASS = re.compile(r"assinado eletronicamente por .{3,160}?,?\s*em\s+(\d{2}/\d{2}/\d{4})")
_FECHO = re.compile(r"(?:rio de janeiro|niteroi)\s*,\s*(\d{1,2})\s+(?:de\s+)?" + C.MES + r"\s+(?:de\s+)?(20\d{2})")
_NL = re.compile(r"\b(20\d{2}nl\d{5})\b")
_VALOR = re.compile(r"\bvalor\b[^$]{0,40}r\$ ?(" + C.MOEDA + ")")
_NOTA = re.compile(r"nota fiscal[^0-9]{0,25}0*(\d{1,9})\b")
_MES = re.compile(r"\b(?:mes(?:es)? de|competencia:?(?: d[oe])?(?: mes de)?)\s+(?:" + C.MES + r"\s*(?:/|de)?\s*(20\d{2})|(\d{2})/(20\d{2})\b)")


def ler(texto: str) -> dict | None:
    """{em, fecho, certidao, nls, valores, notas, comp, texto}; `em` = primeira assinatura, None se não se lê; `comp` = «MM/AAAA» quando o papel fala de um mês só. Função pura."""
    t = C.norm(texto)
    certidao = bool(_CERTIDAO.search(t))
    if not (certidao or _ATESTO.search(t)) or _REFEITO.search(t):
        return None
    corpo = t.split("assinado eletronicamente")[0]
    meses = {f"{C.mes_num(m[1]):02d}/{m[2]}" if m[1] else f"{m[3]}/{m[4]}" for m in _MES.finditer(corpo)}
    fechos = [d for f in _FECHO.findall(t) if (d := C.data_ymd(f[2], C.mes_num(f[1]), f[0]))]
    return {"em": min((d for x in _ASS.findall(t) if (d := C.data_br(x)) and possivel(d)), default=None), "fecho": max(fechos, default=None), "certidao": certidao,
            "nls": {x.upper() for x in _NL.findall(corpo)}, "valores": {C.num(v) for v in _VALOR.findall(corpo)}, "notas": set(_NOTA.findall(corpo)),
            "comp": meses.pop() if len(meses) == 1 else None, "texto": corpo}


def _bate(a: dict, do_mes: list[dict]) -> list[list[dict]]:
    """Os conjuntos de OB do mês que somam o que o papel atesta."""
    dele = [o for o in do_mes if _nomeia(a, o)]
    gs = [g for g in ([[o] for o in dele] + [dele]) if g and any(RETENCAO * v <= sum(o["valor"] for o in g) <= v + 0.01 for v in a["valores"])]
    if not gs and len({o["credor"] for o in do_mes}) > 1 and any(abs(sum(o["valor"] for o in do_mes) - v) < 0.01 for v in a["valores"]):
        gs = [do_mes]
    return gs


def _grupos(a: dict, obs: list[dict]) -> list[list[dict]]:
    """Os conjuntos de OB que podem ser o pagamento do que o papel atesta."""
    if a["nls"]:
        return [[o for o in obs if o["nl"] in a["nls"]]]
    if not a["comp"] or not a["valores"]:
        return []
    m, ano = map(int, a["comp"].split("/"))
    do_mes = [o for o in obs if o["comp"] == a["comp"]]
    return [] if any(o["dia"] <= date(ano, m, calendar.monthrange(ano, m)[1]) for o in do_mes) else _bate(a, do_mes)


def _mes_trocado(a: dict, atestos: list[dict], obs: list[dict]) -> bool:
    """O mês foi digitado errado: outro papel de mesmo valor, com outro mês, veio corrigi-lo em até 15 dias; ou logo depois da assinatura saiu uma OB de outro mês que bate com
    este e não tem papel da mesma espécie."""
    if a["nls"]:
        return False
    irmaos = [b for b in atestos if b is not a and b["certidao"] == a["certidao"] and b["comp"] != a["comp"]]
    if any(b["em"] and a["em"] < b["em"] <= a["em"] + CORRECAO and a["valores"] & b["valores"] for b in irmaos):
        return True
    livres = {o["comp"] for o in obs} - {a["comp"]} - {b["comp"] for b in irmaos}
    return any(a["em"] <= o["dia"] <= a["em"] + PROXIMA_OB for c in livres for g in _bate(a, [o for o in obs if o["comp"] == c]) for o in g)


def _mesma_despesa(a: dict, b: dict) -> bool:
    return bool(a["notas"] & b["notas"]) or (a["comp"] is not None and a["comp"] == b["comp"] and (not a["valores"] or not b["valores"] or bool(a["valores"] & b["valores"])))


def julgar(atestos: list[dict], obs: list[dict]) -> list[dict]:
    """Um item por papel assinado tarde: {grau, dias, em, pago_em, obs, doc, certidao, fecho}."""
    out = []
    for a in atestos:
        grupos = [g for g in _grupos(a, obs) if g] if a["em"] else []
        if not grupos or any(o["dia"] >= a["em"] for g in grupos for o in g) or _mes_trocado(a, atestos, obs):
            continue
        g = max(grupos, key=lambda g: (sum(o["valor"] for o in g), g[0]["dia"]))
        ultima = max(o["dia"] for o in g)
        outros = [b for b in atestos if b is not a and (_mesma_despesa(a, b) or (b["comp"] == a["comp"] and _bate(b, g))) and (b["em"] is None or b["em"] <= ultima)]
        if (dias := uteis(ultima, a["em"])) < MINIMO_DIAS or any(b["certidao"] == a["certidao"] or not a["certidao"] for b in outros):
            continue
        papel_antes = a["fecho"] is not None and a["fecho"] <= ultima
        out.append({**{k: a[k] for k in ("em", "doc", "certidao", "fecho")}, "dias": dias, "pago_em": ultima, "obs": sorted(g, key=lambda o: o["numero"]),
                    "grau": "fraco" if outros else "medio" if papel_antes or a["certidao"] else "forte"})
    return out


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ats = [{**a, "doc": C.numero_doc(d)} for d in sel if not _FORA.search(str(d.get("titulo") or "")) and (a := ler(C.ler(pasta, man, d, teto=20000) or ""))]
    return ([{"processo": C.processo(pasta.name), "atestos": ats}] if any(a["em"] for a in ats) else []), {"atestos_lidos": len(ats), "atestos_sem_assinatura_legivel": sum(a["em"] is None for a in ats)}


_ORDEM = ("fraco", "medio", "forte")


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    cob["processos_sem_ob"] = sum(1 for b in brutos if not obs.get(b["processo"]))
    achados = []
    for b in brutos:
        ls = julgar(b["atestos"], [{"numero": o["numero_ob"], "valor": float(o["valor"] or 0), "dia": d, "credor": o["credor"], "nome": o["nome_credor"] or "", "nl": o["nl"], "comp": o["competencia"]}
                                   for o in obs.get(b["processo"]) or [] if (d := C.data_br(o["data_emissao"]))])
        if not ls:
            continue
        ls.sort(key=lambda x: (-_ORDEM.index(x["grau"]), -x["dias"]))
        pagas = {o["numero"]: o["valor"] for x in ls for o in x["obs"]}
        achados.append({
            "processo": b["processo"], "grau": ls[0]["grau"], "papeis": len(ls), "dias_uteis_depois_da_ob": ls[0]["dias"], "valor_pago_antes": round(sum(pagas.values()), 2),
            "prova": " | ".join(
                f"{x['doc']}: {'certidão da liquidação' if x['certidao'] else 'atesto'} assinado em {x['em']:%d/%m/%Y}, {x['dias']} dias úteis depois da OB "
                f"{', '.join(o['numero'] for o in x['obs'][:3])}{' e outras' if len(x['obs']) > 3 else ''}, de {x['pago_em']:%d/%m/%Y} (R$ {C.fmt(sum(o['valor'] for o in x['obs']))})"
                + (f"; o papel traz a data de {x['fecho']:%d/%m/%Y}" if x["fecho"] and x["fecho"] <= x["pago_em"] else "") for x in ls[:3]),
            "porque": ("só se paga despesa liquidada, e a liquidação pede o comprovante de que o serviço foi prestado. Inocentes não excluídas: atesto anterior fora dos autos ou carimbado na nota, "
                       "papel reassinado depois de corrigido. Prova a ordem das datas, não serviço não prestado"),
            "fonte": "atesto nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, len(brutos), cob, achados, "data/sei_arquivo × SIAFE")
