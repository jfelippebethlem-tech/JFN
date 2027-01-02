# -*- coding: utf-8 -*-
"""Empenho no valor exato de uma medição que, naquele dia, ainda não tinha acabado.

ORIGEM (28/12/2026): EMOP × Scalle. Em 20/02/2026 saíram empenhos de R$ 25.186.279,34, R$ 4.016.766,63 e R$ 1.385.584,70; as medições
de R$ 25.186.248,54 (21 a 28/02, SEI-330003/000737/2026), R$ 4.016.763,99 (SEI-330003/000718/2026) e R$ 1.385.584,70
(SEI-330003/000696/2026) só terminaram em 28/02. Obra medida por quantidade não tem valor conhecido antes de medir.

DIFERE de `empenho_depois_da_medicao` (empenho posterior ao serviço): aqui o empenho é prévio, como a lei manda; o que chama a atenção é
ele acertar os centavos da medição futura.

SINAL: documento de medição de obra com um só período (até 62 dias) e o valor DELA («valor total», «da fatura», «no valor de»); nota
de empenho dos autos emitida entre 10 dias antes do início e 3 dias antes do fim, com diferença de até 0,01% (teto de R$ 50,00).
Fora: valor redondo; valor que se repete em outro período do processo ou em mais de um empenho (serviço de preço mensal fixo, saldo
de contrato citado); valor que o texto chama de contratado, do contrato, da ordem de serviço ou do empenho.
Medido em 19.646 processos do acervo (28/12/2026): os três da Scalle e a 59ª medição do contrato 35/2022 do INEA (SEI-070002/006571/2024).
EXPLICAÇÕES INOCENTES: medição limitada de propósito ao saldo empenhado; período do boletim escrito errado.
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.padroes import empenho_depois_da_medicao as E

ID = "valor_empenhado_antes_de_medir"
PISO, ANTES_DO_INICIO, ANTES_DO_FIM, FORTE_DIAS, MAX_PERIODO = 50_000.0, 10, 3, 5, 62
_VAL = r"R?\$?\s*:?\s*(\d{1,3}(?:\.\d{3})+,\d{2})(?!\d)"
_RE_VALOR_DELA = re.compile(r"(?:valor\s+(?:total(?:\s+da\s+medi[çc][ãa]o)?|da\s+(?:fatura|medi[çc][ãa]o|nota(?:\s+fiscal)?)|do\s+servi[çc]o|bruto)"
                            r"|no\s+valor(?:\s+total)?(?:\s+de)?)\s*:?\s*" + _VAL, re.I)
_RE_VALOR_ALHEIO = re.compile(r"(?:contratad[oa]|contrato|empenho|ordem\s+de\s+servi[çc]o|da\s+OS)\s*:?\s*(?:[ée]\s+de\s+)?" + _VAL, re.I)

# 02/01/2027: a EMOP chama a medição de «Planilha Valorada» e «Atestado de Realização de Serviços»; sem «medição» no título, o processo de origem era pulado
_RE_TIT_MED = re.compile(E._RE_TIT_MED.pattern + r"|planilha\s+(?:valorada|com\s+mem)|atesta(?:do|[çc][ãa]o)\s+de\s+(?:realiza|execu)", re.I)
_RE_NE_ANTES = re.compile(r"nota\s+de\s+empenho|\d{4}NE\d{5}", re.I)      # «Nota de Empenho nº …, no valor de R$ …»: o valor é o do empenho


def medicoes(texto: str) -> set[tuple[date, date, float]]:
    """{(início, fim, valor da medição)} do documento que traz um período só. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    pers = {(a, b) for m in E._RE_PERIODO.finditer(t) if (a := E._dia(m[1])) and (b := E._dia(m[2]))
            and not E._RE_VIGENCIA.search(t[max(0, m.start() - 30):m.start() + 30])}
    if len(pers) != 1:
        return set()
    ini, fim = pers.pop()
    if not 0 <= (fim - ini).days <= MAX_PERIODO:
        return set()
    alheio = set(_RE_VALOR_ALHEIO.findall(t))
    alheio |= {m[1] for m in _RE_VALOR_DELA.finditer(t) if _RE_NE_ANTES.search(t[max(0, m.start() - 90):m.start()])}
    return {(ini, fim, v) for x in _RE_VALOR_DELA.findall(t) if x not in alheio and (v := C.num_br(x)) and v >= PISO and v % 1000}


def casar(meds: set[tuple[date, date, float]], empenhos: list[dict]) -> list[dict]:
    """Medições cujo valor já estava empenhado antes de o período acabar. `empenhos` como em `empenho_depois_da_medicao.vivos`. Função pura."""
    out = []
    for ini, fim, v in sorted(meds):
        if any((i2, f2) != (ini, fim) and abs(o - v) < 0.01 for i2, f2, o in meds):
            continue                                       # o mesmo valor em outro período: preço mensal ou saldo citado
        perto = [e for e in empenhos if abs(e["valor"] - v) <= min(50.0, v * 1e-4)]
        if len(perto) != 1:
            continue
        falta = (fim - perto[0]["data"]).days
        if falta >= ANTES_DO_FIM and (ini - perto[0]["data"]).days <= ANTES_DO_INICIO:
            out.append({"ini": ini, "fim": fim, "valor": v, "empenho": perto[0], "faltavam": falta,
                        "grau": "forte" if falta >= FORTE_DIAS else "medio"})
    return out


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_medicao": 0, "com_periodo_e_valor": 0, "com_empenho_lido": 0, "achados": 0}
    cob = {"notas_de_empenho_ilegiveis": 0}
    achados = []
    for tag, p in idx.items():
        if not any(_RE_TIT_MED.search(d["titulo"] or "") for d in p["docs"]):
            continue
        funil["com_medicao"] += 1
        onde: dict[tuple[date, date, float], dict] = {}
        obra = False
        for d in p["docs"]:
            if d.get("alheio") or not E._RE_TIT_PAR.search(d["titulo"] or ""):
                continue
            t = C.ler(d, 60000)
            obra = obra or bool(E._RE_OBRA.search(t))      # o atesto pode não dizer «obra»; a planilha da mesma medição diz
            for m in medicoes(t):
                onde.setdefault(m, d)
        if not onde or not obra:
            continue
        funil["com_periodo_e_valor"] += 1
        linhas = []
        for d in p["docs"]:
            if d.get("alheio") or not E._RE_TIT_NE.search(d["titulo"] or ""):
                continue
            if r := E.ler_ne(C.ler(d, 6000)):
                linhas.append({**r, "processo": C.chave_de_tag(tag)})
            else:
                cob["notas_de_empenho_ilegiveis"] += 1
        if not linhas:
            continue
        funil["com_empenho_lido"] += 1
        for r in casar(set(onde), E.vivos(linhas)):
            d, e = onde[(r["ini"], r["fim"], r["valor"])], r["empenho"]
            funil["achados"] += 1
            achados.append(C.achado(
                C.chave_de_tag(tag), r["grau"],
                prova=(f"doc {d['i']} ({d['titulo'][:60]}) — medição de {r['ini']:%d/%m/%Y} a {r['fim']:%d/%m/%Y}, R$ {E._br(r['valor'])}; "
                       f"empenho {e['numero']} de {e['data']:%d/%m/%Y}, R$ {E._br(e['valor'])}"),
                porque=(f"O valor da medição já estava empenhado {r['faltavam']} dias antes de o período acabar. Pede a memória de cálculo e a data "
                        "em que cada quantidade foi conferida em campo; pode ser medição limitada ao saldo empenhado."),
                fonte=f"nota de empenho × medição ({p['fonte']})", valor_medido=r["valor"], empenho=e["numero"], faltavam_dias=r["faltavam"]))
    return C.resultado(ID, funil["com_medicao"], cob, achados, funil)
