# -*- coding: utf-8 -*-
"""Refeição paga pela capacidade: o controle diário traz a mesma quantidade «servida» todos os dias.

ORIGEM: SEI-310001/000015/2026 (SEDSODH, café da manhã da A. C. F. da Silva): 18 de 18 controles diários com a mesma quantidade, doc 16 (126484704); R$ 6.313.715,20 pagos por OB. O mecanismo,
«pago pela capacidade ou pelo teto, sem contar o que foi servido», vinha de oito casos lidos por gente e nenhuma regra o achava.

SINAL: a mesma quantidade em 98% ou mais dos dias servidos, em 15 dias ou mais, com 100 por dia ou mais. Lê o formulário «Quantidade ofertada: N» e o quadro do mês (dias 1 a 28 ou mais, em ordem).
  forte = os autos mandam pagar só o efetivamente servido, fornecido ou distribuído; medio = cláusula não lida.
FORA (por código): dia em que a unidade fechou; coluna miúda (faltas); total do rodapé ou da última coluna; diário de obra, que lista a refeição do operário.
MEDIÇÃO (02/01/2027), nas 16.594 pastas da VM-1: antes, 0. 873 quadros diários lidos; acendem 16 processos, 14 fortes e 2 médios. A primeira versão acendia 20: os 4 a mais eram diários de obra.
Abertos no original 8 dos 16: nos 8 a quantidade é mesmo igual todos os dias. Os 2 médios são hotel de acolhimento, com 200 ou 300 vagas ocupadas todos os dias. Controles em que a contagem varia e a
regra cala: SEI-310001/000023/2026, 000537/2024, 002923/2024 e SEI-310003/004504/2023.
LIMITES: formulário manuscrito ilegível (Magé, SEI-310003/005624/2023) não entra; quantidade sempre colada no teto sem ser igual (484 a 499 de 500, SEI-310001/000879/2026) também não. Os outros casos
do mecanismo (taxa fixa de gestão, frota, curso) não têm controle diário.
INOCENTES NÃO EXCLUÍDAS: fila maior que a oferta todos os dias; contrato por disponibilidade; hotel lotado. É indício de quantidade sem contagem, não de refeição não servida.
Norma: Lei 4.320/1964 art. 63, §1º, II, e §2º, III (a liquidação apura a importância exata, com base no comprovante da entrega); Lei 14.133/2021 art. 140, I (recebimento).
"""
from __future__ import annotations

import re
from collections import Counter

from compliance_agent.padroes import _pagamento_comum as C

ID = "servido_sempre_no_teto"
MIN_DIAS, MIN_QTD, IGUAIS, REPETE = 15, 100, 0.98, 4
_TIT = re.compile(r"medi[çc]|fatur|mapa|relat|refei|planilha|controle|boletim", re.I)
_TIT_REGRA = re.compile(r"termo de refer|contrato|edital|plano de fiscaliza|aditivo", re.I)
_REFEICAO = re.compile(r"refei[çc]|almo[çc]o|jantar|desjejum|caf[ée] da manh|quentinha|\bkits?\b", re.I)
_CAMPO = re.compile(r"quantidade\s+(?:ofertada|servida|fornecida|distribu[ií]da)\s*[:.]?\s*(\d{1,3}\.\d{3}|\d{2,5})(?![\d/:.,])", re.I)
_INTEIRO = re.compile(r"\d{1,3}\.\d{3}|\d{1,6}")
_DIA = re.compile(r"(\d{1,2})(?:/(?:\d{1,2}|[a-z]{3})\.?(?:/\d{2,4})?)?", re.I)
_CLAUSULA = re.compile(r"\b(?:pag[oa]s?|pagar|pagamentos?|faturad\w+|remunerad\w+|medid\w+)\b[^.;]{0,160}?\b(?:efetiva|comprovada)mente\s+(?:servid|fornecid|distribu[ií]d|consumid|entregue)\w*", re.I)


def fala_de_refeitorio(texto: str) -> bool:
    """Cita refeição e não é diário de obra, que lista a refeição do operário como item da planilha."""
    return bool(_REFEICAO.search(texto or "")) and not re.search(r"di[áa]rio de obra|constru[çc][ãa]o civil", texto, re.I)


def formularios(texto: str) -> list[tuple[int, ...]]:
    """As quantidades dos formulários diários; campo em branco não conta. Função pura."""
    return [(int(m[1].replace(".", "")),) for m in _CAMPO.finditer(texto or "")]


def quadro_diario(texto: str) -> list[tuple[int, ...]]:
    """As quantidades de cada dia servido do quadro do mês (dias 1 a 28 ou mais, em ordem); dia sem número não entra. Função pura."""
    celulas = [c.strip() for c in re.split(r"[|\n]", texto or "") if c.strip()]
    linhas, atual, dia = [], [], 0
    for c in celulas:
        m = _DIA.fullmatch(c)
        if m and int(m[1]) == dia + 1:
            linhas.append(atual)
            atual, dia = [], dia + 1
        elif dia and c != str(dia) and _INTEIRO.fullmatch(c):
            atual.append(int(c.replace(".", "")))
    linhas.append(atual)
    if dia < 28:
        return []
    linhas = [x for x in linhas[1:] if any(x)]
    if not linhas:
        return []
    largura = Counter(len(x) for x in linhas).most_common(1)[0][0]
    return [tuple(x[:largura]) for x in linhas if len(x) >= largura]


def julgar(dias: list[tuple[int, ...]], por_coluna: bool = True) -> dict | None:
    """{dias, quantidades, total} se a quantidade se repete em todos os dias; None se ela varia, são poucos dias ou é quantidade pequena. No quadro do mês a conta é
    por coluna, sem o dia em que a unidade fechou; no formulário, cada unidade tem a sua quantidade. Função pura."""
    if por_coluna and dias and dias[-1] not in dias[:-1]:           # no último dia entram os totais do rodapé
        dias = dias[:-1]
    if len(dias) < MIN_DIAS:
        return None
    if not por_coluna:
        firmes = {q: n for (q,), n in Counter(dias).items() if n >= REPETE}
        if max(firmes, default=0) < MIN_QTD or sum(firmes.values()) < IGUAIS * len(dias) or len(firmes) > len(dias) / 10:
            return None
        return {"dias": len(dias), "quantidades": sorted(firmes), "total": sum(q * n for q, n in firmes.items())}
    modas, soma = [], 0
    for col in zip(*dias):
        vals = [v for v in col if v]
        if max(vals, default=0) < MIN_QTD:                            # falta, hóspede a menos: coluna miúda
            continue
        q, n = Counter(vals).most_common(1)[0]
        if n < IGUAIS * len(vals) or n < MIN_DIAS:
            return None
        modas.append(q)
        soma += q * n
    if len(modas) > 2 and modas[-1] == sum(modas[:-1]):               # a última coluna é o total das outras
        soma //= 2
        modas.pop()
    return {"dias": len(dias), "quantidades": modas, "total": soma} if modas else None


def clausula(texto: str) -> str | None:
    """O trecho que manda pagar só o que foi servido."""
    m = _CLAUSULA.search(texto or "")
    return C.trecho(texto, m.start(), m.end(), 60) if m else None


def grau(js: list[dict], regra: str | None) -> str:
    return "forte" if regra and js else "medio"


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    js, cob = [], Counter()
    for d in sel:
        t = C.ler(pasta, man, d) or ""
        if not fala_de_refeitorio(t):
            continue
        dias = formularios(t)
        quadro = len(dias) < MIN_DIAS
        dias = quadro_diario(t) if quadro else dias
        if len(dias) >= MIN_DIAS:
            cob["quadros_diarios"] += 1
            if j := julgar(dias, quadro):
                js.append({**j, "doc": C.numero_doc(d)})
    if not js:
        return [], cob
    regra = next(((C.numero_doc(d), c) for d in C.docs(man) if _TIT_REGRA.search(str(d.get("titulo") or "")) and (c := clausula(C.ler(pasta, man, d) or ""))), None)
    return [{"processo": C.processo(pasta.name), "quadros": js, "regra": regra, "quadros_lidos": cob["quadros_diarios"]}], cob


def _quantas(qs: list[int]) -> str:
    return " + ".join(f"{q:,}".replace(",", ".") for q in qs[:6])


def montar(b: dict) -> dict:
    """O achado pronto: o maior quadro na prova, a contagem dos outros e a regra de pagamento dos autos. Função pura."""
    js = sorted(b["quadros"], key=lambda j: -j["dias"])
    j, regra = js[0], b["regra"]
    prova = (f"{j['doc']}: {_quantas(j['quantidades'])} {'refeições' if len(j['quantidades']) == 1 else 'refeições ou diárias, por tipo ou unidade'}, a mesma quantidade em todos os {j['dias']} dias servidos"
             f"; {len(js)} de {b['quadros_lidos']} quadros diários do processo são assim")
    if len(js) > 1:
        prova += " (" + "; ".join(x["doc"] for x in js[1:5]) + ")"
    if regra:
        prova += f". A regra de pagamento, {regra[0]}: «{regra[1][:320]}»"
    return {"processo": b["processo"], "grau": grau(js, regra), "prova": prova, "quadros": len(js), "quadros_lidos": b["quadros_lidos"],
            "porque": ("a quantidade cobrada é a capacidade contratada, e não a contagem do que foi servido: público de refeitório varia com o dia da semana, a chuva e o feriado. "
                       + ("O contrato manda pagar só o que for efetivamente servido. " if regra else "")
                       + "Inocentes não excluídas: fila maior que a oferta todos os dias (pedir catraca, senha ou caixa registradora); contrato por disponibilidade; hotel ou abrigo lotado. "
                         "Norma: Lei 4.320/1964 art. 63, §1º, II, e §2º, III; Lei 14.133/2021 art. 140, I."),
            "fonte": "controle diário e medição nos autos (SEI)"}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [montar(b) for b in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("quadros_diarios", 0), cob, achados, "data/sei_arquivo × SIAFE")
