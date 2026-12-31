# -*- coding: utf-8 -*-
"""Uma única medição leva fatia do contrato muito maior que a do prazo que ela cobre (80% da obra em 15 dias).

ORIGEM (casos do vault, 11 e 12/2026): SEHIS × Augusto Velloso, SEI-490001/000249/2026: 80,76% de um contrato de 12 meses em 15 dias;
EMOP × FB Chaves, SEI-330003/002184/2025: 80,25% medidos no mês em que o cronograma previa 11,77%; SEIOP × Consórcio Copacabana,
SEI-330001/000464/2025: 24,49% em 27 dos 467 dias; DRV + Geologus na Quitandinha, SEI-330001/002080/2025: 50,27% em 7 dos 240 dias (127007832);
Omega em Caxias, SEI-330001/001611/2024: 57,09% medidos contra 5,06% previstos (89855637).

SINAL: fatia = valor da medição ÷ valor do contrato; ritmo = dias do período ÷ dias do prazo.
  · forte = fatia de 40% ou mais e ao menos 4 vezes o ritmo;   · medio = fatia de 20% ou mais e ao menos 4 vezes o ritmo;
  · sem prazo escrito nos autos: só medio, e só se o valor por dia for 4 vezes a mediana das outras medições (5 ou mais).
No boletim da EMOP o próprio sistema imprime previsto e executado mês a mês, e a nota técnica da SEIOP escreve «correspondente a X% do
contrato e, de acordo com o cronograma, a obra deveria ter … Y%»: ali se compara o acumulado dos dois, com os mesmos graus.

LEITURA: (a) nota técnica ou atestado da SEIOP: «Prazo: 467 dias», «Valor do contrato: R$ …» e a lista «15ª 21/11/2025 a 17/12/2025
R$ …»; (b) boletim da SEHIS: «Saldo antes, Medido, Saldo atual, Acumulado, %»; (c) «CRONOGRAMA DE DESEMBOLSO» da EMOP. Valor e prazo são os
do documento que traz a medição (o aditivo muda os dois); faltando, o MAIOR valor e o MENOR prazo do processo, a favor da empresa. Série que soma mais que o contrato não é julgada: leitura ruim.

INOCENTES NÃO EXCLUÍDAS: material caro entregue de uma vez (aço, luminárias); obra de emergência em regime de 24 horas; demolição, que se
concentra no início; medição que acerta serviço de meses anteriores. A regra mostra onde pedir diário, fotos e efetivo do período.
Norma: Lei 4.320/1964 arts. 62 e 63; Lei 14.133/2021 arts. 140 e 145; Lei 8.666/1993 arts. 40, XIV, e 73.
"""
from __future__ import annotations

import re
from datetime import date
from statistics import median

from compliance_agent.padroes import _pagamento_comum as C

ID = "medicao_acima_do_ritmo"
FATIA_MEDIO, FATIA_FORTE, VEZES = 0.20, 0.40, 4.0
MAX_DIAS = 45                  # período maior junta meses: não é uma medição só

_TIT = re.compile(r"nota t[eé]cnica|atesto|atestad|medi[cç][aã]o|cronograma|planilhas? or[cç]ament|(?:termo|ordem) de in[ií]cio", re.I)
_TIT_FORA = re.compile(r"fotogr|di[aá]rio|certid|nota fiscal|guia|folha|checklist|mem[oó]ria|funcion|reajust|cancelad", re.I)
_MIL = r"((?:\d{1,3}\.)+\d{3},\d{2})"
_VALOR = re.compile(r"(?:valor\s+(?:(?:total|global|atual|atualizado)\s+)*(?:do\s+contrato|contratual)|\btotal do contrato)\s*(?:atual(?:izado)?\s*)?[:=–-]?\s*(?:R\$)?\s*"
                    r"((?:\d{1,3}\.)+\d{3},\d{1,2})", re.I)
_PRAZO = re.compile(r"\bprazo\s*(?:(?:total|contratual|do contrato|da obra|de execu[cç][aã]o(?: do contrato| da obra)?)\s*)*(?:[ée] de\s*)?[:–-]?\s*"
                    r"(\d{1,4})\s*(?:\([^)]{3,60}\)\s*)?(dias|meses)", re.I)
_LISTA = re.compile(r"(\d{2}/\d{2}/\d{4})\s*(?:a|à|até|-|–)\s*(\d{2}/\d{2}/\d{4})\s*(?:,?\s*no valor de\s*)?R\$\s*((?:\d{1,3}\.)*\d{1,3},\d{2})"
                    r"(?!\s*%|\s*Total\s+(?:do\s+Saldo|Acumulado))", re.I)          # no quadro-resumo, o valor ao lado do período é o acumulado
# «1ª Medição R$ 13.791.452,86 15/12/2025 a 21/12/2025»: valor antes do período (nota técnica da SEIOP, 121784427)
_LISTA_INVERTIDA = re.compile(r"medi[cç][aã]o\s*:?\s*R\$\s*((?:\d{1,3}\.)*\d{1,3},\d{2})\s*(\d{2}/\d{2}/\d{4})\s*(?:a|à|até|-|–)\s*(\d{2}/\d{2}/\d{4})(?!\s*,?\s*(?:no valor de\s*)?R\$)", re.I)
_BOLETIM = re.compile(r"(\d{2}/\d{2}/\d{4})\s*[aáà]\s*(\d{2}/\d{2}/\d{4}).{0,900}?saldo\s+acumulado\s+medido\s+" + _MIL + r"\s+" + _MIL
                      + r"\s+(-?[\d.]*\d,\d{2})\s+" + _MIL + r"\s+\d{1,3},\d{2}\s*%", re.I)
_DECLARADO = re.compile(r"correspondente a\s*(\d{1,3},\d{1,2})\s*%\s*do contrato[^%]{0,80}?cronograma[^%]{0,260}?correspondente a\s*(\d{1,3},\d{1,2})\s*%", re.I)
_EMOP = re.compile(r"CRONOGRAMA DE DESEMBOLSO", re.I)
_LINHA_EMOP = re.compile(r"(?<!\d)(\d{2}/20\d{2}) +(\d{1,3},\d{2}) +[\d.]*\d,\d{2} +[\d.]*\d,\d{2} +[\d.]*\d,\d{2} +(\d{1,3},\d{2})(?!\d)")


def ler(texto: str) -> dict:
    """{valor do contrato, prazo em dias, medições [(início, fim, valor)], emop [(mês, previsto %, executado %)]} de um documento."""
    t = re.sub(r"\s+", " ", texto or "")
    valores = [C.num(x) for x in _VALOR.findall(t)]
    meds = {}
    for a, b, v in _LISTA.findall(t):
        meds[(C.data_br(a), C.data_br(b))] = C.num(v)
    for v, a, b in _LISTA_INVERTIDA.findall(t):
        meds.setdefault((C.data_br(a), C.data_br(b)), C.num(v))
    if m := _BOLETIM.search(t):
        meds[(C.data_br(m[1]), C.data_br(m[2]))] = C.num(m[4])
        valores.append(round(C.num(m[5]) + C.num(m[6]), 2))
    prazos = [int(n) * (30 if u.lower() == "meses" else 1) for n, u in _PRAZO.findall(t)]
    emop = list(dict.fromkeys((x, C.num(p), C.num(e)) for x, p, e in _LINHA_EMOP.findall(t))) if _EMOP.search(t) else []
    return {"valor": max(valores, default=None), "prazo": min((p for p in prazos if p >= 60), default=None), "emop": emop,
            "declarado": [(C.num(a), C.num(b)) for a, b in dict.fromkeys(_DECLARADO.findall(t))],
            "medicoes": {k: v for k, v in meds.items() if k[0] and k[1] and k[0] <= k[1] and v > 0}}


def _grau(fatia: float, vezes: float) -> str | None:
    if fatia < FATIA_MEDIO or vezes < VEZES:
        return None
    return "forte" if fatia >= FATIA_FORTE else "medio"


def julgar(medicoes: dict[tuple[date, date], float], valor: float | None, prazo: int | None,
           do_doc: dict[tuple[date, date], tuple] | None = None) -> dict | None:
    """A medição de maior fatia que passa do ritmo, ou None. `do_doc` = {período: (valor, prazo)} do documento que a traz."""
    if not valor or not medicoes or sum(medicoes.values()) > 1.3 * valor:
        return None
    do_contrato = (valor, prazo)
    por_dia = {k: v / ((k[1] - k[0]).days + 1) for k, v in medicoes.items()}
    melhor = None
    for k, v in medicoes.items():
        dias = (k[1] - k[0]).days + 1
        valor, prazo = (a or b for a, b in zip((do_doc or {}).get(k, (None, None)), do_contrato))
        if dias > MAX_DIAS or v / valor < FATIA_MEDIO:
            continue
        outras = [x for q, x in por_dia.items() if q != k]
        if prazo:
            g, vezes = _grau(v / valor, vezes := (v / valor) / (dias / prazo)), vezes
        elif len(outras) >= 5:
            vezes = por_dia[k] / median(outras)
            g = "medio" if vezes >= VEZES else None
        else:
            continue
        if g and (melhor is None or v > melhor["medido"]):
            melhor = {"grau": g, "inicio": k[0], "fim": k[1], "dias": dias, "medido": v, "fatia": v / valor, "vezes": vezes,
                      "valor": valor, "prazo": prazo}
    return melhor


def julgar_emop(linhas: list[tuple[str, float, float]]) -> dict | None:
    """Cronograma da EMOP: executado acumulado contra previsto acumulado, até o último mês com execução."""
    prev = real = 0.0
    melhor = None
    for mes, p, e in linhas:
        prev, real = prev + p, real + e
        if e > 0 and prev > 0 and (g := _grau(real / 100, real / prev)) and (melhor is None or g == "forte" != melhor["grau"]):
            melhor = {"grau": g, "mes": mes, "previsto": prev, "executado": real, "fatia": real / 100, "vezes": real / prev}
    return melhor


def julgar_declarado(pares: list[tuple[float, float]]) -> dict | None:
    """(executado %, previsto %) que a própria fiscalização escreveu."""
    achados = [{"grau": g, "executado": e, "previsto": p, "fatia": e / 100, "vezes": e / p}
               for e, p in pares if 0 < p <= 100 and e <= 130 and (g := _grau(e / 100, e / p))]
    return max(achados, key=lambda x: x["fatia"], default=None)


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    valor = prazo = None
    meds: dict[tuple[date, date], float] = {}
    onde: dict[tuple[date, date], str] = {}
    do_doc: dict[tuple[date, date], tuple] = {}
    escrito, pares = None, False                          # previsto × executado que o próprio documento traz
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        r = ler(C.ler(pasta, man, d, teto=120000))
        valor = max(filter(None, (valor, r["valor"])), default=None)
        prazo = min(filter(None, (prazo, r["prazo"])), default=None)
        for k, v in r["medicoes"].items():
            meds[k], onde[k], do_doc[k] = v, C.numero_doc(d), (r["valor"], r["prazo"])
        pares = pares or bool(r["emop"] or r["declarado"])
        for e in (julgar_emop(r["emop"]), julgar_declarado(r["declarado"])):
            if e and (escrito is None or e["fatia"] > escrito["fatia"]):
                escrito = {**e, "doc": C.numero_doc(d)}
    cob = {"processos_com_medicao_e_valor": int(bool(meds and valor) or pares), "sem_prazo_lido": int(bool(meds and valor and not prazo))}
    r = julgar(meds, valor, prazo, do_doc)
    if r:
        r["doc"] = onde[(r["inicio"], r["fim"])]
    r = escrito or r
    return ([{"processo": C.processo(pasta.name), **r}] if r else []), cob


def _prova(b: dict) -> str:
    pct = lambda x: f"{100 * x:.2f}%".replace(".", ",")  # noqa: E731
    vezes = f"{b['vezes']:.1f}".replace(".", ",")
    if "executado" in b:
        onde = f"cronograma da EMOP até {b['mes']}" if "mes" in b else "a fiscalização escreve"
        return (f"{b['doc']}: {onde}: executado {pct(b['executado'] / 100)}, "
                f"previsto {pct(b['previsto'] / 100)} ({vezes} vezes)")
    fim = (f"; o prazo é de {b['prazo']} dias: ritmo {vezes} vezes o do contrato" if b["prazo"]
           else f"; por dia, {vezes} vezes a mediana das outras medições (prazo não lido)")
    return (f"{b['doc']}: medição de {b['inicio']:%d/%m/%Y} a {b['fim']:%d/%m/%Y} ({b['dias']} dias), R$ {C.fmt(b['medido'])}, "
            f"{pct(b['fatia'])} do contrato de R$ {C.fmt(b['valor'])}{fim}")


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": b["processo"], "grau": b["grau"], "prova": _prova(b), "fatia_do_contrato": round(b["fatia"], 4),
        "vezes_o_ritmo": round(b["vezes"], 1),
        **({"fato": f"{b['processo'][4:10]}|{b['inicio']}|{b['fim']}|{b['medido']:.2f}"} if "inicio" in b else {}),
        "porque": ("uma medição concentrou parte do contrato muito maior que a do prazo que ela cobre. Inocentes não excluídas: material "
                   "caro entregue de uma vez, emergência em turnos, demolição, acerto de meses anteriores. Pedir diário, fotos e "
                   "efetivo do período"),
        "fonte": "nota técnica, boletim ou cronograma nos autos (SEI) × OB do SIAFE (piso)"} for b in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_medicao_e_valor", 0), cob, achados, "data/sei_arquivo × SIAFE")
