# -*- coding: utf-8 -*-
"""Planilha de medição que declara o período e cobra, dos itens mensais, mais dias do que o período tem.

ORIGEM (perícia, conferido em 1º/01/2027): SEI-330003/000737/2026, doc 128146324, 54ª medição: «17/02/2026 28/02/2026 12» e, na linha seguinte, «DIAS UTEIS
MEDIDOS / DIAS UTEIS MÊS = 17 / 17 = 100,00%». A equipe de administração da obra entrou com o mês cheio. Atestado (doc 30) e a carta (doc 128145354) dizem 21/02 a 28/02/2026.

SINAL: dias medidos maiores que os dias corridos do período impresso na mesma planilha, com folga de um dia (mês comercial).
  forte = atestado, nota fiscal ou carta do processo também traz período mais curto que os dias medidos; medio = só a planilha.
FORA (por código): período que cobre o mês; rateio menor que o período; data impossível ou invertida.
INOCENTES NÃO EXCLUÍDAS: período digitado errado, com serviço no mês todo (em 000737 os relatórios fotográficos trazem 01/02 a 28/02); dias do começo do mês
ainda não medidos antes. Conferir a medição anterior e o diário de obra.
MEDIÇÃO (1º/01/2027, 95 pastas da EMOP guardadas na VM-1): 37 planilhas com período declarado, 1 caso, forte.
IRMÃS: `medicao_acima_do_ritmo`, `memoria_de_calculo_nao_fecha`. Norma: Lei 4.320/1964 art. 63; Lei 14.133/2021 arts. 117 e 140.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "dias_medidos_acima_do_periodo"
_TIT_PLAN = re.compile(r"planilha|mem[oó]ria|medi[cç]|anexo", re.I)
_TIT_PROVA = re.compile(r"atest|nota fiscal|\bnf\b|carta", re.I)
_D = r"(\d{2}/\d{2}/\d{4})"
_PLAN = re.compile(rf"dias (?:periodo|medidos) {_D} (?:a )?{_D} (?:\d+ )?dias (?:uteis )?medidos ?/ ?(?:dias uteis )?mes = % (\d{{1,2}}) ?/ ?(\d{{1,2}}) = ([\d,]+)%")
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
