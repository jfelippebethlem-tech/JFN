# -*- coding: utf-8 -*-
"""Plantão de cobertura cobrado a mais que as datas anotadas na própria planilha de medição, ou empregado de 12 horas com mais plantões que dias no ciclo.

ORIGEM: pedido do dono em 01/01/2027, «periciar os TACs melhor»: a quantidade cobrada contra a quantidade provada. Na perícia, SEI-080002/024303/2026: R$ 32.220,13 de horas extras sem
comprovação na planilha paga (processo sem texto na VM-1; não medido). No acervo, SEI-080002/016419/2024, planilha 79688009 (UPA Bangu, julho de 2024): 19 coberturas cobradas de um
empregado com 4 datas anotadas, e 19 de outro com 11. A planilha traz, por pessoa, o custo do posto, o desconto das faltas e as coberturas («extras»), e um quadro com o dia e o motivo de cada uma.

SINAL, só na escala de 12 x 36, em que uma data é um plantão: coberturas cobradas menos datas anotadas para a mesma pessoa; e plantões do posto − faltas + coberturas acima dos dias do ciclo.
  forte = 10 plantões ou mais sem data, ou 5 com alguém acima dos dias do ciclo; medio = 5 sem data, ou alguém acima do ciclo; fraco = 2 a 4 sem data.
FORA (por código): diarista (um plantão de fim de semana é cobrado como 3 ou 4 dias); anotação por intervalo; pessoa sem anotação, homônima ou em duas linhas; linha repetida em outra aba;
linha em que custo − desconto + cobertura não dá o faturado; planilha com menos de 90% das linhas lidas. Na dúvida a data conta a mais. O ciclo vai de 21 a 20 (folha de ponto do
SEI-080002/016427/2024): valem os dias do maior dos dois meses. Nome e CPF servem só para casar a linha com a anotação da mesma planilha e não saem daqui.
MEDIÇÃO (1º/01/2027): não havia regra para isso (0). Nos 907 processos de TAC com cópia local, 495 com texto: 59 planilhas por pessoa, 42 com datas; 334 empregados de 12 horas com cobertura e
anotação, 323 com datas bastantes e 11 com datas a menos; acendem 6 processos: 1 forte, 3 médios, 2 fracos. Nas 16.594 pastas da VM-1: 77 planilhas, 46 com datas, 6 mal lidas,
e os mesmos 6 processos.
Abertos no original os 6 acesos. Descartado na medição: cobertura em reais acima das faltas descontadas (8 processos), porque a planilha explica com «vaga em aberto».
LIMITES: só planilha com as colunas de extras e de valor faturado, hoje de um fornecedor; a folha de ponto desses processos é imagem ou vem cortada e não foi comparada.
INOCENTES NÃO EXCLUÍDAS: anotação incompleta, dois turnos no mesmo dia, acerto de mês anterior. É indício de quantidade sem prova, não de serviço não prestado.
Norma: Lei 4.320/1964 art. 63, §1º, II, e §2º, III (a liquidação apura a importância exata, com base no comprovante da prestação efetiva); Lei 14.133/2021 art. 149 (a indenização do serviço sem contrato é pelo que foi executado).
"""
from __future__ import annotations

import calendar
import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.mesma_equipe_em_dois_contratos import cpf_valido

ID = "cobertura_cobrada_sem_data"
LIDAS, FRACO, MEDIO, FORTE = 0.90, 2, 5, 10
ESCALA_12H = (14.0, 17.0)      # plantões do mês embutidos no custo do posto de 12 x 36; só nela uma data é um plantão
_TIT = re.compile(r"medi[çc]|planilha|atestad|termo de ajuste", re.I)
_TIT_PLAN, _TIT_FORA = re.compile(r"medi[çc]|planilha", re.I), re.compile(r"fgts|gfip|sefip|trabalhador|pre[çc]o", re.I)
_CPF = re.compile(r"\|\s*(\d{8,11}|\d{3}\.\d{3}\.\d{3}-\d{2})(?:\.0)?\s*(?=\|)")
_NUMERO = re.compile(r"-?\d{1,5}(?:\.\d+)?")           # a matrícula da linha seguinte (seis algarismos) não é valor
_RESUMO = re.compile(r"\bTotal\b|\bTOTAL\b|R[óo]tulos de")
_NOME = re.compile(r"[a-z'.]+(?: [a-z'.]+)+")
_DATA, _DIA, _INTERVALO = re.compile(r"(?<![\d/])\d{1,2}/\d{2}(?![\d/])"), re.compile(r"(?<![\d/])\d{1,2}(?:/\d{2,3})?(?![\d/])"), re.compile(r"\d\s*\)?\s*(?:a|ate)\s*\(?\s*\d")
_MES = re.compile(rf"\b{C.MES}\s*(?:de|/|-)?\s*(20\d{{2}})\b")
_PERIODO = re.compile(r"\b\d{2}/(\d{2})/(20\d{2})\s*(?:a|ate|-|–)\s*\d{2}/(\d{2})/(20\d{2})\b")


def mes_do_papel(texto: str) -> str | None:
    """O único mês de que o começo do papel fala; o rodapé da assinatura cita decreto e fica fora."""
    t = C.norm(texto[:6000]).split("assinado eletronicamente")[0]
    ms = {f"{m[1]}/{m[2]}" for m in _PERIODO.finditer(t) if (m[1], m[2]) == (m[3], m[4])} or {f"{C.mes_num(m[1]):02d}/{m[2]}" for m in _MES.finditer(t)}
    return ms.pop() if len(ms) == 1 else None


def _conta(ns: list[float]) -> dict | None:
    """{custo, desconto, extra, qtd} da linha, se «custo − desconto + extra = faturado» fecha; as colunas vazias somem do texto, daí as formas."""
    fat = ns[-1]
    for i in range(1, len(ns) - 1):
        c, r = ns[i], ns[i + 1:-1]
        formas = {0: lambda: [(0, 0, 0)], 1: lambda: [(r[0], 0, 0)], 2: lambda: [(r[1], 0, 0), (0, r[1], r[0])], 3: lambda: [(r[1], 0, 0), (r[0], r[2], r[1])],
                  4: lambda: [(r[1], r[3], r[2]), (r[1], r[2] * r[3], r[2])]}.get(len(r), list)()
        for desc, extra, qtd in formas:
            if c >= 500 and desc >= 0 and extra >= 0 and abs(c - desc + extra - fat) < 0.06:
                return {"custo": c, "desconto": desc, "extra": extra, "qtd": qtd}
    return None


def _anotacoes(texto: str) -> dict[str, int | None]:
    """{nome: quantas datas a planilha anota para ele}; None = anotou intervalo, que não se conta. Conta a mais na dúvida («04, 08 E 16/07» são três; «1- 06/06», duas)."""
    linhas = {tuple(C.norm(c).strip() for c in x.split("|")) for x in texto.split("\n") if 1 <= x.count("|") <= 3}
    out: dict[str, int | None] = {}
    for nome, *resto in linhas:
        nota = " | ".join(resto)
        if _NOME.fullmatch(nome) and _DATA.search(nota) and not re.search(r"20\d\d", nota):
            out[nome] = None if _INTERVALO.search(nota) or out.get(nome, 0) is None else out.get(nome, 0) + len(_DIA.findall(nota))
    return out


def ler(texto: str) -> dict | None:
    """{mes, linhas, nao_lidas} da planilha de medição por pessoa com coluna de extras; `datas` = as anotadas para a pessoa da linha, None se não há. Nome e CPF não saem daqui. Função pura."""
    t = re.sub(r"\s+", " ", re.sub(r"[|\s]*\n[|\s]*", " | ", texto or ""))
    n = C.norm(t)
    if (fim := n.find("valor faturado")) < 0 or "extra" not in n[max(0, fim - 400):fim]:
        return None
    notas = _anotacoes(re.sub(r"[ \t]+", " ", texto))
    marcas = [(m, c) for m in _CPF.finditer(t) if cpf_valido(c := re.sub(r"\D", "", m[1]).zfill(11))]
    linhas, donos, ruins = {}, Counter(), 0
    for i, (m, cpf) in enumerate(marcas):
        celulas = [c.strip() for c in _RESUMO.split(t[m.end():marcas[i + 1][0].start() if i + 1 < len(marcas) else m.end() + 600])[0].split("|")]
        ns = [float(x) for x in celulas if _NUMERO.fullmatch(x)]
        if (chave := (cpf, tuple(ns))) in linhas:      # a mesma linha volta nas outras abas
            continue
        if not (conta := _conta(ns) if len(ns) >= 3 else None):
            ruins += 1
            continue
        nome = next((x for c in celulas[:5] if (x := C.norm(c)) in notas), None)
        linhas[chave] = {**conta, "datas": nome}
        donos[nome] += 1
    for x in linhas.values():                           # homônimo, ou pessoa em duas linhas: não se sabe de qual é a data
        x["datas"] = notas[x["datas"]] if x["datas"] and donos[x["datas"]] == 1 else None
    return {"mes": mes_do_papel(t[:1500]), "linhas": list(linhas.values()), "nao_lidas": ruins}


def julgar(p: dict | None, mes_do_processo: str | None = None) -> dict | None:
    """{grau, sem_data, valor, pessoas, pior, acima_do_ciclo, maior, dias, mes}; só a escala de 12 horas entra na conta."""
    if not p or not p["linhas"] or len(p["linhas"]) < LIDAS * (len(p["linhas"]) + p["nao_lidas"]):
        return None
    mes = p["mes"] or mes_do_processo
    m, a = (int(mes[:2]), int(mes[3:])) if mes else (1, 2025)
    dias = max(calendar.monthrange(a, m)[1], calendar.monthrange(a - (m == 1), m - 1 or 12)[1])      # a folha fecha de 21 a 20: o ciclo tem os dias do mês anterior
    faltam, acima = [], []
    for x in p["linhas"]:
        if not x["extra"] or not x["qtd"]:
            continue
        um = x["extra"] / x["qtd"]
        base = x["custo"] / um
        if not ESCALA_12H[0] <= base <= ESCALA_12H[1]:
            continue
        if x["datas"] is not None and x["qtd"] - x["datas"] >= 1:
            faltam.append((x["qtd"] - x["datas"], um, x["qtd"], x["datas"]))
        if (total := round(base - x["desconto"] / um + x["qtd"], 1)) > dias:
            acima.append(total)
    sem = round(sum(f[0] for f in faltam), 1)
    grau = "forte" if sem >= FORTE or (sem >= MEDIO and acima) else "medio" if sem >= MEDIO or acima else "fraco" if sem >= FRACO else None
    return grau and {"grau": grau, "sem_data": sem, "valor": round(sum(f[0] * f[1] for f in faltam), 2), "pessoas": len(faltam), "pior": max(faltam)[2:] if faltam else None,
                     "acima_do_ciclo": len(acima), "maior": max(acima, default=None), "dias": dias, "mes": mes}


_ORDEM = ("fraco", "medio", "forte")


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    plans, meses = [], set()
    for d in sel:
        tit = str(d.get("titulo") or "")
        if not _TIT_PLAN.search(tit):
            meses.add(mes_do_papel(C.ler(pasta, man, d, teto=8000) or ""))
        elif not _TIT_FORA.search(tit) and (p := ler(C.ler(pasta, man, d) or "")):
            plans.append((C.numero_doc(d), p))
    meses.discard(None)
    mes = meses.pop() if len(meses) == 1 else None
    js = [{**j, "doc": doc} for doc, p in plans if (j := julgar(p, mes))]
    return ([{"processo": C.processo(pasta.name), "planilhas": js}] if js else []), {
        "planilhas_por_pessoa": len(plans), "planilhas_com_datas": sum(1 for _, p in plans if any(x["datas"] is not None for x in p["linhas"])),
        "planilhas_mal_lidas": sum(1 for _, p in plans if len(p["linhas"]) < LIDAS * (len(p["linhas"]) + p["nao_lidas"]))}


def _frase(j: dict) -> str:
    def n(v):
        return f"{v:g}".replace(".", ",")
    fs = []
    if j["pessoas"]:
        fs.append(f"{n(j['sem_data'])} plantão(ões) de cobertura cobrado(s) a mais que as datas anotadas, de {j['pessoas']} empregado(s), R$ {C.fmt(j['valor'])} "
                  f"(o maior caso: {n(j['pior'][0])} cobrados, {n(j['pior'][1])} datas)")
    if j["acima_do_ciclo"]:
        fs.append(f"{j['acima_do_ciclo']} empregado(s) de 12 horas com mais plantões que dias no ciclo (o maior: {n(j['maior'])} em {j['dias']})")
    return f"{j['doc']}{', ' + j['mes'] if j['mes'] else ''}: " + "; ".join(fs)


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = []
    for b in brutos:
        js = sorted(b["planilhas"], key=lambda j: (-_ORDEM.index(j["grau"]), -j["valor"]))
        achados.append({"processo": b["processo"], "grau": js[0]["grau"], "plantoes_sem_data": js[0]["sem_data"], "valor_sem_data": js[0]["valor"], "empregados_acima_do_ciclo": js[0]["acima_do_ciclo"],
                        "prova": " | ".join(_frase(j) for j in js[:3]),
                        "porque": ("a própria planilha diz em que dia cada cobertura foi feita, e cobra mais coberturas que dias. Pedir a folha de ponto desses empregados. "
                                   "Inocentes não excluídas: anotação incompleta, dois turnos no mesmo dia, acerto de mês anterior. Indício de quantidade sem prova, não de serviço não prestado"),
                        "fonte": "planilha de medição da empresa nos autos (SEI)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("planilhas_por_pessoa", 0), cob, achados, "data/sei_arquivo × SIAFE")
