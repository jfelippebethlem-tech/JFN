# -*- coding: utf-8 -*-
"""Guia federal (DARF) do próprio órgão com multa e juros, e multa por entregar declaração fora do prazo (DCTF, EFD-Reinf).

ORIGEM (perícia, conferido em 1º/01/2027): SEI-510001/000074/2026, doc 142917869: INSS patronal de 08/2026 vencido em 18/09 e emitido em 01/10, principal
R$ 3.655,06, multa R$ 229,17 e juros R$ 36,55; SEI-080002/023620/2025, doc 125314506: «1345 MULTA ATRASO ENTREGA DCTF 31.548,60».

SINAL: documento de arrecadação ou comprovante da Receita cuja linha «Totais» FECHA (principal + multa + juros = total), com encargo maior que zero, ou
linha «MULTA ATRASO ENTREGA …». Guia reemitida conta uma vez. No comprovante essa multa já vem na coluna de multa («- 31.548,60 - 31.548,60») e está no total; na guia avulsa ela é
o principal, e só então se soma. O contribuinte tem de ser órgão do Estado, pela natureza jurídica do CNPJ na Receita. O mesmo número de documento
(guia e comprovante) conta uma vez.
  forte = R$ 100.000,00 ou mais no processo; medio = de R$ 1.000,00 até isso, ou guia de parcelamento ou dívida ativa (FAETEC,
  260005/009047/2023: o atraso é de anos antes); fraco = menos.
FORA: guia da empresa contratada (prova de encargo trabalhista dela); processo que a irmã `multa_de_tributo_recolhido_tarde` já mede pela nota de
liquidação (subitem 97), para o mesmo encargo não contar duas vezes; guia cuja soma não fecha (só contada).
INOCENTES NÃO EXCLUÍDAS: nota entregue tarde pela empresa, que então deve o encargo; instabilidade do sistema da Receita; falta de limite financeiro;
guia emitida e depois substituída. A guia mostra o encargo COBRADO; recolhido, só com o comprovante (`comprovado`) ou a OB.
Norma: Lei 8.212/1991 arts. 30 e 31; Lei 9.430/1996 art. 61; Lei 10.426/2002 art. 7º (multa por declaração); LRF art. 1º, §1º.
"""
from __future__ import annotations

import collections
import json
import re
import sqlite3

from compliance_agent.esfera_orgao import NATUREZA_ESTADUAL
from compliance_agent.padroes import _pagamento_comum as C

ID, IRMA = "darf_recolhido_com_multa_e_juros", "multa_de_tributo_recolhido_tarde"
FORTE, MEDIO = 100_000.0, 1_000.0
_TIT = re.compile(r"darf|\bgps\b|guia|arrecada|comprovante|anexo|reinf|dctf|\binss\b|tribut|recolh|imposto|irrf|previd|documento", re.I)
_GUIA = re.compile(r"Documento de Arrecada[cç][aã]o de Receitas Federais|Comprovante de Arrecada[cç][aã]o", re.I)
_CNPJ = re.compile(r"\b(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})\b")
_NUMERO = re.compile(r"\b(\d{2}\.?\d{2}\.?\d{5}\.?\d{7}-?\d)\b")
_V = r"(?:" + C.MOEDA + r"|-)"
_TOTAIS = re.compile(r"\bTotais ((?:" + _V + r" ){1,3}" + C.MOEDA + r")")
_DECLARACAO = re.compile(r"\b\d{4} (MULTA (?:POR )?ATRASO (?:NA )?ENTREGA [\w/() -]{3,40}?) ((?:" + _V + r" ){0,3}" + C.MOEDA + r")", re.I)
_VENC = re.compile(r"Vencimento:? ?(\d{2}/\d{2}/\d{4})")


def _valores(s: str) -> list[float]:
    return [C.num(x) for x in re.findall(C.MOEDA, s)]


def guia(texto: str) -> dict | None:
    """{cnpj, numero, principal, encargo, multa_declaracao, fecha, comprovado, parcelamento, trecho} da guia federal. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    if not _GUIA.search(t) or not (cnpj := _CNPJ.search(t)) or not (tot := _TOTAIS.search(t)):
        return None
    v, n, venc = _valores(tot[1]), _NUMERO.search(t), _VENC.search(t)
    fecha = len(v) >= 2 and abs(sum(v[:-1]) - v[-1]) < 0.02
    decl = [(m[1].strip(), _valores(m[2])[-1], m) for m in _DECLARACAO.finditer(t)]
    no_principal = sum(x for _, x, m in decl if not m[2].startswith("-"))
    alvo = decl[0][2] if decl else tot
    return {"cnpj": cnpj[1], "numero": re.sub(r"\D", "", n[1]) if n else "", "principal": v[0], "encargo": round(sum(v[1:-1]) + no_principal, 2) if fecha else 0.0,
            "multa_declaracao": round(sum(x for _, x, _ in decl), 2), "declaracao": decl[0][0] if decl else "", "fecha": fecha,
            "vencimento": venc[1] if venc else "", "comprovado": bool(re.search(r"Comprovante de Arrecada", t, re.I)),
            "parcelamento": bool(re.search(r"parcelamento|\bTJLP\b|SISPAR|D[IÍ]V\.? ?ATIVA", t, re.I)), "trecho": C.trecho(t, alvo.start(), alvo.end(), 0)}


def _do_processo(pasta, man, sel):
    cob, por = collections.Counter(), {}
    for d in sel:
        g = guia(C.ler(pasta, man, d, teto=20_000) or "")
        if not g:
            continue
        cob["guias_lidas"] += 1
        cob["guia_que_nao_fecha"] += not g["fecha"]
        if g["encargo"] > 0:
            # a guia vencida é reemitida com mais juros e número novo: a dívida é a mesma (260006/012021/2026, 138635640 e 142132146). Vale a
            # recolhida; sem comprovante, a última
            k = (g["cnpj"], g["principal"], g["vencimento"])
            ja = por.get(k)
            if ja and ja["comprovado"] and ja["numero"] != g["numero"]:
                continue
            por[k] = {**g, "doc": C.numero_doc(d), "comprovado": g["comprovado"] or bool(ja and ja["comprovado"])}
    return ([{"processo": C.processo(pasta.name), "guias": list(por.values())}] if por else []), cob


def grau(guias: list[dict]) -> str:
    total = sum(g["encargo"] for g in guias)
    fora = sum(g["encargo"] for g in guias if not g["parcelamento"])
    return "forte" if fora >= FORTE else "medio" if total >= MEDIO else "fraco"


def _naturezas(cnpjs: set[str]) -> dict[str, tuple[str, str]]:
    est = sqlite3.connect(f"file:{C.RAIZ / 'data' / 'receita_estab.db'}?mode=ro", uri=True, timeout=30)
    try:
        return {c: (str(r[0]), str(r[1])) for c in cnpjs if (r := est.execute(
            "SELECT razao_social, natureza_cod FROM empresas WHERE cnpj_basico = ?", (re.sub(r"\D", "", c)[:8],)).fetchone())}
    finally:
        est.close()


def _da_irma() -> set[str]:
    try:
        return {a["processo"] for a in json.loads((C.RAIZ / "data" / "padroes" / f"{IRMA}.json").read_text(encoding="utf-8"))["achados"]}
    except (OSError, ValueError, KeyError):
        return set()


def montar(brutos: list[dict], nat: dict[str, tuple[str, str]], irma: set[str], cob: dict) -> list[dict]:
    out = []
    for b in brutos:
        guias = [g for g in b["guias"] if nat.get(g["cnpj"], ("", ""))[1] in NATUREZA_ESTADUAL]
        cob["guia_de_empresa_ou_de_outro_ente"] = cob.get("guia_de_empresa_ou_de_outro_ente", 0) + len(b["guias"]) - len(guias)
        if guias and b["processo"] in irma:
            cob["ja_medido_pela_irma"] = cob.get("ja_medido_pela_irma", 0) + 1
            continue
        if not guias:
            continue
        guias.sort(key=lambda g: -g["encargo"])
        enc, decl = round(sum(g["encargo"] for g in guias), 2), round(sum(g["multa_declaracao"] for g in guias), 2)
        out.append({
            "processo": b["processo"], "grau": grau(guias), "orgao": nat[guias[0]["cnpj"]][0], "valor_encargo": enc, "multa_por_declaracao": decl, "comprovado": round(sum(g["encargo"] for g in guias if g["comprovado"]), 2),
            "guias": len(guias), "docs": [g["doc"] for g in guias][:20],
            "prova": f"R$ {C.fmt(enc)} de multa e juros em {len(guias)} guia(s) federal(is) do órgão: "
                     + " | ".join(f"{g['doc']}{', vencida em ' + g['vencimento'] if g['vencimento'] else ''}: \"{g['trecho'][:150]}\"" for g in guias[:3]),
            "porque": ("encargo por recolher tributo ou entregar declaração fora do prazo é gasto sem contrapartida; pede apurar quem deu causa e o ressarcimento. "
                       "Inocentes não excluídas: nota entregue tarde pela empresa, que então deve o encargo; falha do sistema da Receita; guia substituída"),
            "fonte": "guia ou comprovante da Receita nos autos (data/sei_arquivo)"})
    return sorted(out, key=lambda a: -a["valor_encargo"])


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = montar(brutos, _naturezas({g["cnpj"] for b in brutos for g in b["guias"]}), _da_irma(), cob)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo; data/receita_estab.db")
