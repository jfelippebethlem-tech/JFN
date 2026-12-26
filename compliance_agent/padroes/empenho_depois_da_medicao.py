# -*- coding: utf-8 -*-
"""Empenho emitido DEPOIS do período medido e no valor exato da medição da obra.

ORIGEM (perícia 26/12/2026): SEIOP × consórcio DRV/Geologus (Quitandinha), SEI-330001/002080/2025 — medição de 15 a 21/12/2025,
R$ 13.791.452,86; empenhos 100.000,00 + 13.163.289,92 + 528.162,94, os dois últimos de 26/12. EMOP × LLX,
SEI-330003/003231/2025 — medição de 08 a 30/10/2025, R$ 969.999,97; empenho único de 05/12/2025, R$ 970.000,00.

ESTENDE `despesa_sem_previo_empenho` (que compara a NE original com a data da NF e para em qualquer empenho anterior,
ainda que simbólico): aqui o que se compara é o FIM do período medido e a SOMA dos empenhos.

SINAL: no mesmo documento (nota, carta, atestado ou medição) há período de execução e valor; um empenho ou a soma de até 4
empenhos VIVOS dos processos que os autos citam dá esse valor (diferença até R$ 1,00), e a maior parte (≥ 90%) foi emitida
depois do fim do período. O empenho vem do SIAFE (`ne_siafe`): a nota costuma estar no
processo do contrato, não no do pagamento, e a data lida por OCR falha («Os12/25», LLX). A nota juntada aos autos completa.
Só vira achado o FORTE: todos os empenhos casados estão no SIAFE local e o credor não tem outro empenho vivo no exercício até o
fim do período. O resto é contado no funil, sem acusar. `ne_siafe` (medido 26/12/2026): 5 unidades gestoras em 2024, 16 em 2025,
4 em 2026; a SEIOP só em 2025, a SEHIS em nenhum. Dos 40 «médios» da primeira varredura, em 30 o empenho não estava na base com aquele
número e valor: não há como saber, por código, se empenho anterior cobria a medição.
Fora: processo sem medição de obra no título; valor abaixo de R$ 10.000,00; empenho anulado por inteiro ou excluído.
Fora: empenho anterior anulado e refeito, quando o saldo anulado depois do período cobria a medição.
EXPLICAÇÕES INOCENTES: empenho global do contrato em outro processo; troca de fonte, com anulação do empenho anterior.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from itertools import combinations

from compliance_agent.padroes import _aditivos_comum as C

ID = "empenho_depois_da_medicao"
PISO, TOLERANCIA, PARTE_POSTERIOR, MAX_SOMA, MAX_EMPENHOS = 10_000.0, 1.0, 0.9, 4, 14
_RE_TIT_MED = re.compile(r"medi[çc][ãa]o|bm\b|boletim", re.I)
_RE_TIT_PAR = re.compile(r"medi[çc][ãa]o|nota\s+fiscal|\bNF|carta|atest|boletim|planilha", re.I)
_RE_OBRA = re.compile(r"\bobras?\b|paviment|drenagem|conten[çc][ãa]o|engenharia", re.I)
_RE_PERIODO = re.compile(r"per[ií]odo\b[^0-9]{0,40}(\d{1,2}/\d{1,2}/\d{4})\s*(?:a|à|e|at[ée]|-|–)\s*(\d{1,2}/\d{1,2}/\d{4})", re.I)
_RE_VALOR = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+,\d{2})(?!\d)")
_RE_NE = re.compile(r"(20\d{2}NE\d{5})(?!\d)[^0-9]{0,3}(\d{2})[/-](\d{2})[/-](\d{4}|\d{2})(?!\d)")
_RE_TIT_NE = re.compile(r"nota\s+de\s+empenho|\bNE\b", re.I)
_RE_PROCESSO = re.compile(r"\d{6}\s*/\s*\d{1,6}\s*/\s*20\d{2}")
_RE_CNPJ = re.compile(r"\d{2}\.?\d{3}\.?\d{3}\s*/\s*\d{4}\s*-\s*\d{2}")
_RE_VIGENCIA = re.compile(r"vig[êe]ncia|contratual|garantia|validade", re.I)


def _br(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dia(s: str) -> date | None:
    try:
        d, m, a = map(int, s.split("/"))
        return date(a, m, d)
    except ValueError:
        return None


def pares_periodo_valor(texto: str) -> set[tuple[date, float]]:
    """{(fim do período, valor)} escritos no mesmo documento. Período acima de 92 dias é vigência, não medição."""
    t = re.sub(r"\s+", " ", texto or "")
    fins = set()
    for m in _RE_PERIODO.finditer(t):
        a, b = _dia(m[1]), _dia(m[2])
        if a and b and 0 <= (b - a).days <= 92 and not _RE_VIGENCIA.search(t[max(0, m.start() - 30):m.start() + 30]):
            fins.add(b)
    if len(fins) != 1:                    # mais de um período: não dá para saber de qual é o valor
        return set()
    fim = fins.pop()
    return {(fim, v) for x in _RE_VALOR.findall(t) if (v := C.num_br(x)) and v >= PISO}


def vivos(linhas: list[dict]) -> list[dict]:
    """Empenhos contabilizados menos os anulados por inteiro. A anulação parcial abate o valor do empenho que ela cita."""
    out, anulado = {}, {}
    for r in linhas:
        if r["status"] != "Contabilizado" or not (dia := _dia(r["data"])):
            continue
        if r["tipo"] == "Anulação":
            anulado.setdefault(r["original"], []).append((dia, r["valor"]))
        else:
            out[r["numero"]] = {"numero": r["numero"], "data": dia, "valor": r["valor"], "processo": r["processo"]}
    # sobra de centavos anulada no fim do exercício não muda o empenho que cobriu a medição
    return [e for e in out.values() if e["valor"] - sum(v for _, v in anulado.get(e["numero"], [])) > TOLERANCIA]


@lru_cache(maxsize=1)
def _ne_por_processo() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    con = C.con_ro()
    try:
        for num, dt, v, proc, st, tipo, orig, cred in con.execute(
                "SELECT numero, data_emissao, valor, processo, status, tipo_alt, doc_alt, credor FROM ne_siafe WHERE processo LIKE '%/%/%'"):
            if k := C.chave_processo(proc):
                out.setdefault(k, []).append({"numero": num, "data": dt or "", "valor": float(v or 0), "processo": k, "status": st,
                                              "tipo": tipo, "original": orig, "credor": re.sub(r"\D", "", str(cred or ""))})
    finally:
        con.close()
    return out


def ler_ne(texto: str) -> dict | None:
    """Nota de empenho juntada aos autos, na forma da linha do SIAFE. Data ilegível = None (não se adivinha dígito)."""
    t = re.sub(r"\s+", " ", texto or "")
    m = _RE_NE.search(t)
    v = _RE_VALOR.search(t, m.end()) if m else None
    if not v:
        return None
    ano = m[4] if len(m[4]) == 4 else "20" + m[4]
    tipo = "Anulação" if re.search(r"\bAnula[çc][ãa]o\b", t[:900]) else ""
    orig = re.search(r"Anula[çc][ãa]o\s*:?\s*(20\d{2}NE\d{5})", t[:900])
    return {"numero": m[1], "data": f"{m[2]}/{m[3]}/{ano}", "valor": C.num_br(v[1]), "status": "Contabilizado", "tipo": tipo,
            "original": orig[1] if orig else "", "texto": t}


def saldo_devolvido(linhas: list[dict], fim: date) -> float:
    """Anulado depois de `fim` em empenhos emitidos até `fim`: era saldo livre enquanto o serviço corria. Linhas de um processo só."""
    antes = {r["numero"] for r in linhas if r["tipo"] != "Anulação" and r["status"] == "Contabilizado" and (d := _dia(r["data"])) and d <= fim}
    return round(sum(r["valor"] for r in linhas if r["tipo"] == "Anulação" and r["status"] == "Contabilizado" and r["original"] in antes
                     and (d := _dia(r["data"])) and d > fim), 2)


def graduar(r: dict, do_credor: list[dict], ilegiveis: int = 0) -> tuple[str, str]:
    """(grau, ressalva): rebaixa o que tem explicação conhecida. `do_credor` = empenhos dele em qualquer processo. Função pura."""
    primeiro = min(e["data"] for e in r["empenhos"])
    if r["fim"].month == 1 and primeiro.year == r["fim"].year and primeiro.month <= 2:
        return "fraco", "abertura do orçamento"
    if primeiro.year > r["fim"].year:
        return ("medio" if r["grau"] == "forte" else r["grau"]), "despesa de exercício anterior"
    usados = {e["numero"] for e in r["empenhos"]}
    antes = [e["numero"] for e in do_credor if e["numero"] not in usados and e["data"] <= r["fim"] and e["data"].year == r["fim"].year]
    if antes and r["grau"] == "forte":
        return "medio", f"credor já tinha empenho no exercício ({antes[0]})"
    if ilegiveis and r["grau"] == "forte":
        return "medio", f"{ilegiveis} nota(s) de empenho dos autos sem leitura"
    return r["grau"], ""


def provado(r: dict, do_siafe: list[dict]) -> tuple[bool, str]:
    """(vira achado?, motivo do funil). `do_siafe` = linhas do credor na base, em qualquer processo, mesmo gravado truncado. Função pura."""
    if any(not any(x["numero"] == e["numero"] and abs(x["valor"] - e["valor"]) <= TOLERANCIA for x in do_siafe) for e in r["empenhos"]):
        return False, "empenho_fora_da_base"          # unidade ou ano sem coleta: a falta de empenho anterior não prova nada
    return (True, "") if graduar(r, vivos(do_siafe))[0] == "forte" else (False, "pode_haver_cobertura")


def _siafe_do_credor(credor: str) -> list[dict]:
    con = C.con_ro()
    try:
        return [{"numero": n, "data": dt or "", "valor": float(v or 0), "processo": p or "", "status": st, "tipo": t, "original": o}
                for n, dt, v, p, st, t, o in con.execute(
                    "SELECT numero, data_emissao, valor, processo, status, tipo_alt, doc_alt FROM ne_siafe WHERE credor = ?", (credor,))]
    finally:
        con.close()


def credor_da_nota(nota: dict, digitos: set[str]) -> str | None:
    """CNPJ, entre os que assinam a medição, que aparece na nota de empenho. Função pura."""
    na_nota = re.sub(r"\D", "", nota["texto"])
    return next((x for x in sorted(digitos) if x in na_nota), None)


def casar(pares: set[tuple[date, float]], empenhos: list[dict]) -> dict | None:
    """Menor conjunto de empenhos que dá o valor medido, com ≥ 90% emitido depois do fim do período. Função pura."""
    lista = sorted(empenhos, key=lambda e: e["data"])[:MAX_EMPENHOS]
    for k in range(1, min(MAX_SOMA, len(lista)) + 1):
        for comb in combinations(lista, k):
            soma = sum(e["valor"] for e in comb)
            for fim, v in sorted(pares):
                if abs(soma - v) > TOLERANCIA:
                    continue
                depois = [e for e in comb if e["data"] > fim]
                if sum(e["valor"] for e in depois) < PARTE_POSTERIOR * soma:
                    continue
                fora = [e for e in lista if e not in comb and e["data"] <= fim]
                return {"fim": fim, "valor": v, "empenhos": list(comb), "soma": round(soma, 2),
                        "anteriores_fora": [e["numero"] for e in fora], "grau": "medio" if fora else "forte"}
    return None


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    ne = _ne_por_processo()
    # por processo, porque o número da nota se repete entre unidades gestoras
    do_credor: dict[str, dict[str, list[dict]]] = {}
    for k, linhas_do_processo in ne.items():
        for r in linhas_do_processo:
            do_credor.setdefault(r["credor"], {}).setdefault(k, []).append(r)
    funil = {"processos": len(idx), "com_medicao": 0, "com_periodo_e_valor": 0, "com_empenho_lido": 0,
             "coberto_por_empenho_refeito": 0, "empenho_fora_da_base": 0, "pode_haver_cobertura": 0, "achados": 0}
    achados = []
    for tag, p in idx.items():
        if not any(_RE_TIT_MED.search(d["titulo"] or "") for d in p["docs"]):
            continue
        funil["com_medicao"] += 1
        onde: dict[tuple[date, float], dict] = {}
        obra, citados, digitos = False, {C.chave_de_tag(tag)}, set()
        for d in p["docs"]:
            if d.get("alheio") or not _RE_TIT_PAR.search(d["titulo"] or ""):
                continue
            t = C.ler(d, 60000)
            pares = pares_periodo_valor(t)
            if not pares:
                continue
            obra = obra or bool(_RE_OBRA.search(t))
            citados |= {k for x in _RE_PROCESSO.findall(t) if (k := C.chave_processo(x))}
            digitos |= {re.sub(r"\D", "", x) for x in _RE_CNPJ.findall(t)}
            for par in pares:
                onde.setdefault(par, d)
        if not onde or not obra:
            continue
        funil["com_periodo_e_valor"] += 1
        # só o empenho em favor de quem emitiu a nota ou assina a medição
        linhas = [r for k in citados for r in ne.get(k, []) if r["credor"] in digitos]
        ja = {r["numero"] for r in linhas}
        ilegiveis = 0
        for d in p["docs"]:
            if d.get("alheio") or not _RE_TIT_NE.search(d["titulo"] or ""):
                continue
            if not (r := ler_ne(C.ler(d, 6000))):
                ilegiveis += 1
                continue
            cred = credor_da_nota(r, digitos)
            if cred and r["numero"] not in ja:
                ja.add(r["numero"])
                linhas.append({**{k: v for k, v in r.items() if k != "texto"}, "credor": cred, "processo": C.chave_de_tag(tag)})
        if not linhas:
            continue
        funil["com_empenho_lido"] += 1
        por_credor: dict[str, list[dict]] = {}
        for r in linhas:
            por_credor.setdefault(r["credor"], []).append(r)
        for credor, lista_ne in por_credor.items():
            r = casar(set(onde), vivos(lista_ne))
            if not r:
                continue
            if any(saldo_devolvido(x, r["fim"]) >= r["valor"] - TOLERANCIA for x in do_credor.get(credor, {}).values()):
                funil["coberto_por_empenho_refeito"] += 1
                continue
            sim, motivo = provado(r, _siafe_do_credor(credor))
            if sim and ilegiveis:
                sim, motivo = False, "pode_haver_cobertura"
            if not sim:
                funil[motivo] += 1
                continue
            funil["achados"] += 1
            grau = "forte"
            d = onde[(r["fim"], r["valor"])]
            lista = "; ".join(f"{e['numero']} de {e['data']:%d/%m/%Y}, R$ {_br(e['valor'])} (SEI-{e['processo']})" for e in r["empenhos"])
            achados.append(C.achado(
                C.chave_de_tag(tag), grau,
                prova=f"doc {d['i']} ({d['titulo'][:60]}) — medição até {r['fim']:%d/%m/%Y}, R$ {_br(r['valor'])}; empenhos: {lista}",
                porque=("O empenho saiu depois do serviço medido e no valor exato da medição (Lei 4.320/1964, art. 60)."
                        " Conferir se há empenho global em outro processo."),
                fonte=f"nota de empenho (SIAFE ou autos) × medição ({p['fonte']})", fim_do_periodo=r["fim"].isoformat(), valor_medido=r["valor"],
                empenhos=[e["numero"] for e in r["empenhos"]]))
            break
    return C.resultado(ID, funil["com_medicao"], {"nota": "ne_siafe cobre 5 unidades gestoras em 2024, 16 em 2025 e 4 em 2026; fora disso não vira achado"},
                       achados, funil)
