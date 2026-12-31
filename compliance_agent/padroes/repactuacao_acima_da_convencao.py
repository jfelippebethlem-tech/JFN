# -*- coding: utf-8 -*-
"""Apostila de repactuação que sobe o contrato muito acima do que a mesma convenção coletiva subiu em outros contratos.

ORIGEM (caso do vault): DEGASE × MANUTEC, contrato 008/2020, SEI-030002/008733/2024: a apostila 89913020 passa o valor mensal de R$ 197.177,55 para R$ 244.500,98 (24,00%) pela
convenção RJ001023/2024; o gestor tinha escrito que os salários subiriam 6,20%. O contrato 007/2020 teve 22,98% (SEI-030002/010185/2024). Com a MESMA convenção, a limpeza do Corpo de
Bombeiros passou de R$ 41.986,56 para R$ 44.165,51, 5,19% (SEI-270003/000276/2025, 78155452).

SINAL: termo de apostilamento que cita convenção coletiva e diz que o valor «passa de R$ X para R$ Y», com alta de 12% ou mais.
  · forte = dois outros contratos, ou mais, repactuados pelo mesmo registro no MTE, e a alta é o dobro da mediana deles ou mais;   · medio = sem essa comparação, ou abaixo do dobro.
FORA (por código): parecer, minuta, extrato, publicação; alta acima de 100% (parcela contra valor global); valor do próprio termo («valor total de R$ X», SEI-270003/001549/2024).
INOCENTES NÃO EXCLUÍDAS: duas datas-bases somadas na mesma apostila; mudança de piso, adicional ou tributo além do salário; tarifa de transporte; revisão de quantitativo no mesmo termo.
Pedir a planilha de custos antes e depois, item a item, e a memória da análise contábil.
Norma: Lei 14.133/2021 arts. 25 § 8º II, 92 § 4º e 135; Lei 8.666/1993 art. 65 § 8º; Decreto federal 9.507/2018 art. 12, quando o contrato o adota.
"""
from __future__ import annotations

import re
from statistics import median

from compliance_agent.padroes import _pagamento_comum as C

ID = "repactuacao_acima_da_convencao"
MIN_ALTA, MAX_ALTA, MIN_PARES, FATOR = 12.0, 100.0, 2, 2.0
_TIT = re.compile(r"apostil", re.I)
_FORA = re.compile(r"minuta|publica|extrato|parecer|doerj|e-?mail|despacho", re.I)
_CCT = re.compile(r"convencao colet\w+|dissidio coletivo")
_REGISTRO = re.compile(r"\brj\s?0*(\d{3,6})\s?/\s?(20\d{2})\b")
_R = r"r\$\s*((?:\d{1,3}\.)*\d{1,3},\d{2})\b"
_PASSA = re.compile(r"\b(?:pass(?:a|ara|ou|ando)|alterad[oa]|reajustad[oa]|majorad[oa]|elevad[oa])\s+(?:a ser\s+)?de\s+" + _R + r"[^;$]{0,220}?\bpara\s+(?:o valor (?:mensal |global |total )?de\s+)?" + _R)


def ler(texto: str) -> dict | None:
    """{de, para, alta, registro} da apostila de repactuação por convenção coletiva."""
    t = C.norm(texto)
    m = _PASSA.search(t)
    if not m or not _CCT.search(t):
        return None
    de, para = C.num(m[1]), C.num(m[2])
    if not de or not 0 < (alta := round(100 * (para / de - 1), 2)) <= MAX_ALTA:
        return None
    r = _REGISTRO.search(t)
    return {"de": de, "para": para, "alta": alta, "registro": f"RJ{int(r[1]):06d}/{r[2]}" if r else None}


def julgar(apostilas: list[dict]) -> list[dict]:
    """Um achado por alta (de → para), com os pares da mesma convenção."""
    unicas = {(a["de"], a["para"]): a for a in reversed(apostilas)}
    out = []
    for a in unicas.values():
        if a["alta"] < MIN_ALTA:
            continue
        pares = [b["alta"] for b in unicas.values() if a["registro"] and b["registro"] == a["registro"] and b["de"] != a["de"]]
        ref = round(median(pares), 2) if len(pares) >= MIN_PARES else None
        out.append({**a, "pares": len(pares), "mediana": ref, "grau": "forte" if ref and a["alta"] >= FATOR * ref else "medio"})
    return out


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    ls = [{**r, "processo": C.processo(pasta.name), "doc": C.numero_doc(d)} for d in sel if not _FORA.search(str(d.get("titulo") or "")) and (r := ler(C.ler(pasta, man, d, teto=30000)))]
    return ls, {"processos_com_repactuacao_por_convencao": int(bool(ls))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": a["processo"], "grau": a["grau"], "alta_pct": a["alta"], "valor_a_explicar": round(a["para"] - a["de"], 2), "fato": f"{C.fmt(a['de'])}|{C.fmt(a['para'])}",
        "prova": (f"{a['doc']}: por convenção coletiva{' ' + a['registro'] if a['registro'] else ''}, o valor passa de R$ {C.fmt(a['de'])} para R$ {C.fmt(a['para'])}, alta de {C.fmt(a['alta'])}%"
                  + (f"; em {a['pares']} outros contratos com a mesma convenção a mediana é {C.fmt(a['mediana'])}%" if a["mediana"] else "; sem outros contratos da mesma convenção para comparar")),
        "porque": ("a repactuação repassa a variação dos custos de mão de obra, não mais que ela. Inocentes não excluídas: duas datas-bases somadas, piso, adicional ou tributo novo, tarifa de transporte, "
                   "revisão de quantitativo. Pedir a planilha de custos antes e depois e a memória da análise contábil"),
        "fonte": "termos de apostilamento nos autos (SEI)"} for a in julgar(brutos)]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_repactuacao_por_convencao", 0), cob, achados, "data/sei_arquivo × SIAFE")
