# -*- coding: utf-8 -*-
"""Planilha de medição que declara o período e cobra, dos itens mensais, mais dias do que o período tem.

ORIGEM (perícia, conferido em 1º/01/2027): SEI-330003/000737/2026, doc 128146324, 54ª medição: «17/02/2026 28/02/2026 12» e, na linha seguinte, «DIAS UTEIS
MEDIDOS / DIAS UTEIS MÊS = 17 / 17 = 100,00%». A equipe de administração da obra entrou com o mês cheio. Atestado (doc 30) e a carta (doc 128145354) dizem 21/02 a 28/02/2026.

SINAL: dias medidos maiores que os dias corridos do período impresso na mesma planilha, com folga de um dia (mês comercial).
  forte = atestado, nota fiscal ou carta do processo também traz período mais curto que os dias medidos; medio = só a planilha.
HORA DE MÁQUINA (1º/01/2027): memória «DIAS X H/DIA X QNT X %», contra o período da planilha, da nota e do atestado da mesma medição. SEI-020001/000518/2026 (124231987): «49 X 8 X 1»
em medição de 05/01 a 30/01/2026, 26 dias; SEI-020001/001898/2026 (133445604): 30 dias em medição de 28. Período acima de 92 dias é prazo do contrato; duas medições no mesmo maço
contam do primeiro ao último dia (020001/000957/2025); memória juntada duas vezes conta uma. forte = nota ou atestado do maço também traz período; medio = só a planilha.
FORA (por código): período que cobre o mês; rateio menor que o período; data impossível ou invertida.
INOCENTES NÃO EXCLUÍDAS: período digitado errado, com serviço no mês todo (em 000737 os relatórios fotográficos trazem 01/02 a 28/02); dias do começo do mês
ainda não medidos antes; coluna de dias que soma duas máquinas. Conferir a medição anterior e o diário de obra.
MEDIÇÃO (1º/01/2027, acervo inteiro: 43.734 pastas): 226 planilhas com período declarado, 1 caso, forte. Com a hora de máquina, só nas 16.594 pastas da VM-1 (o acervo inteiro
falta): de 1 para 3 processos, todos fortes, em 495 memórias de máquina; 5.294,50 h além do período.
IRMÃS: `medicao_acima_do_ritmo`, `memoria_de_calculo_nao_fecha`. Norma: Lei 4.320/1964 art. 63; Lei 14.133/2021 arts. 117 e 140.
"""
from __future__ import annotations

import collections
import itertools
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "dias_medidos_acima_do_periodo"
_TIT_PLAN = re.compile(r"planilha|mem[oó]ria|medi[cç]|anexo", re.I)
_TIT_PROVA = re.compile(r"atest|nota fiscal|\bnf\b|carta", re.I)
_D = r"(\d{2}/\d{2}/\d{4})"
_PLAN = re.compile(rf"dias (?:periodo|medidos) {_D} (?:a )?{_D} (?:\d+ )?dias (?:uteis )?medidos ?/ ?(?:dias uteis )?mes = % (\d{{1,2}}) ?/ ?(\d{{1,2}}) = ([\d,]+)%")
_MAQUINA = re.compile(r"quant\. ?(\d{1,2}) x (\d{1,2}) x (\d{1,2}) x ([\d,]+) ?%")
_INTERVALO = re.compile(r"(\d{2}/\d{2}(?:/\d{4})?) ?(?:a|ate) ?0?(\d{2}/\d{2}/\d{4})")
MAXIMO_MEDICAO = 92                                     # dias
_EXEC = re.compile(rf"periodo de execucao:? (?:de )?{_D} (?:a|ate) {_D}")


def _dias(a: str, b: str) -> int:
    i, f = C.data_br(a), C.data_br(b)
    return (f - i).days + 1 if i and f and f >= i else 0


def ler(texto: str) -> list[dict]:
    """[{ini, fim, dias, medidos, do_mes, pct}] de cada quadro em que os dias medidos passam do período. Função pura."""
    out = []
    for m in _PLAN.finditer(C.norm(texto)):
        dias = _dias(m[1], m[2])
        if dias and int(m[3]) > dias + 1:
            out.append({"ini": m[1], "fim": m[2], "dias": dias, "medidos": int(m[3]), "do_mes": int(m[4]), "pct": m[5]})
    return out


def _intervalo(textos: list[str]) -> tuple | None:
    """Do primeiro ao último dia das medições escritas nesses papéis; período acima de 92 dias é prazo do contrato. Mais de uma medição conta inteira."""
    ds = []
    for t in textos:
        for a, b in _INTERVALO.findall(C.norm(t)):
            i, f = C.data_br(a if len(a) > 5 else f"{a}/{b[-4:]}"), C.data_br(b)
            if i and f and 0 <= (f - i).days <= MAXIMO_MEDICAO:
                ds += [i, f]
    return (min(ds), max(ds)) if ds else None


def julgar_maquinas(memoria: str, planilhas: list[str], provas: list[str]) -> dict | None:
    """Memória «DIAS X H/DIA X QNT X %» com mais dias por máquina do que as medições somam. `planilhas` e `provas` (nota, atestado) são as do mesmo maço. Função pura."""
    t = C.norm(memoria)
    linhas = [(int(d), int(h) * int(q) * C.num(p) / 100) for d, h, q, p in _MAQUINA.findall(t)] if "dias x h/dia" in t else []
    alvo = _intervalo([*planilhas, *provas])
    if not linhas or not alvo:
        return None
    dias = (alvo[1] - alvo[0]).days + 1
    acima = [(d, h) for d, h in linhas if d > dias + 1]
    if not acima:
        return None
    return {"ini": f"{alvo[0]:%d/%m/%Y}", "fim": f"{alvo[1]:%d/%m/%Y}", "dias": dias, "medidos": max(d for d, _ in acima), "linhas": len(acima),
            "horas_a_mais": round(sum((d - dias) * h for d, h in acima), 2), "grau": "forte" if _intervalo(provas) else "medio"}


def periodos(texto: str) -> list[tuple[str, str, int]]:
    """Os períodos de execução escritos em atestado, nota ou carta."""
    return [(a, b, n) for a, b in _EXEC.findall(C.norm(texto)) if (n := _dias(a, b))]


def grau(r: dict, ps: list[tuple[str, str, int]]) -> str:
    return "forte" if ps and all(n < r["medidos"] for *_, n in ps) else "medio"


def _do_processo(pasta, man, sel):
    def tit(d):
        return str(d.get("titulo") or "")
    cob, rs = collections.Counter(), []
    for d in sel:
        if _TIT_PLAN.search(tit(d)) and "CONSIDERADO PARA MEDI" in (t := C.ler(pasta, man, d) or "").upper():
            cob["planilhas_com_periodo"] += 1
            rs += [{**r, "doc": C.numero_doc(d)} for r in ler(t)]
    maq = []
    for k, d in enumerate(sel):
        if re.search(r"mem[oó]ria|planilha", tit(d), re.I) and "H/DIA" in (t := C.ler(pasta, man, d) or "").upper():
            seguintes = itertools.takewhile(lambda e: _TIT_PROVA.search(tit(e)), sel[k + 1:k + 5])          # até a planilha da medição seguinte
            maco = [(tit(e), C.ler(pasta, man, e) or "") for e in [*sel[max(0, k - 1):k + 1], *seguintes]]
            cob["memorias_de_maquina"] += 1
            if r := julgar_maquinas(t, [x for n, x in maco if not _TIT_PROVA.search(n)], [x for n, x in maco if _TIT_PROVA.search(n)]):
                maq.append({**r, "doc": C.numero_doc(d)})
    maq = list({(m["ini"], m["fim"], m["horas_a_mais"]): m for m in reversed(maq)}.values())[::-1]                 # a mesma memória junta duas vezes, uma por nota
    if maq:
        r = max(maq, key=lambda r: r["horas_a_mais"])
        return [{
            "processo": C.processo(pasta.name), "grau": "forte" if any(m["grau"] == "forte" for m in maq) else "medio", "dias_do_periodo": r["dias"], "dias_medidos": r["medidos"],
            "horas_a_mais": round(sum(m["horas_a_mais"] for m in maq), 2), "docs": [m["doc"] for m in maq][:10],
            "prova": "; ".join(f"{m['doc']}: medição de {m['ini']} a {m['fim']} ({m['dias']} dias) e máquina cobrada por até {m['medidos']} dias, em {m['linhas']} linha(s), "
                               f"{C.fmt(m['horas_a_mais'])} h além do período" for m in maq),
            "porque": ("a hora de máquina é paga por dia trabalhado, e o período não tem tantos dias. Inocentes não excluídas: coluna de dias que soma duas máquinas; período digitado "
                       "errado; dias de medição anterior. Conferir o diário de máquina e o relatório fotográfico"),
            "fonte": "memória de cálculo, nota e atestado nos autos (data/sei_arquivo)"}], cob
    if not rs:
        return [], cob
    ps = [(*p, C.numero_doc(d)) for d in sel if _TIT_PROVA.search(tit(d)) for p in periodos(C.ler(pasta, man, d) or "")]
    r = max(rs, key=lambda r: r["medidos"] - r["dias"])
    g = grau(r, [p[:3] for p in ps])
    return [{
        "processo": C.processo(pasta.name), "grau": g, "dias_do_periodo": r["dias"], "dias_medidos": r["medidos"], "docs": list(dict.fromkeys([r["doc"], *(p[3] for p in ps)]))[:10],
        "prova": f"{r['doc']}: período de {r['ini']} a {r['fim']} ({r['dias']} dias) e itens mensais medidos com {r['medidos']} de {r['do_mes']} dias ({r['pct']}%)"
                 + (f"; {ps[0][3]}: execução de {ps[0][0]} a {ps[0][1]}" if g == "forte" else ""),
        "porque": ("o item mensal paga pelos dias trabalhados, e o período não tem tantos dias. Inocentes não excluídas: período digitado errado, com serviço no mês todo; dias "
                   "anteriores que ficaram sem medir. Conferir a medição anterior e o diário de obra"),
        "fonte": "planilha de medição nos autos (data/sei_arquivo)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(re.compile(f"{_TIT_PLAN.pattern}|{_TIT_PROVA.pattern}", re.I), _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
