# -*- coding: utf-8 -*-
"""Mesma placa de carro alugado cobrada, no mesmo período, em dois contratos diferentes.

ORIGEM (pergunta do dono, 26/12/2026: «a mesma placa em vários contratos?»; lido na peça): SEGOV × Let's Rent a Car.
A van RTO5H48 foi medida por 30 dias em março, abril, maio e junho/2024 em DOIS contratos:
  · 055/2021, R$ 8.294,28 por mês — SEI-420001/003297/2024, doc 84961637 (medições de março a setembro/2024);
  · 007/2019, R$ 7.802,04 por mês — SEI-420001/003306/2024, docs 85026424, 85026447, 85027372 e 85026520.
DEFESA achada nos autos: a partir de julho/2024 o 007/2019 traz a RKE5E98 no lugar dela, e medição posterior dá a
RKE5E98 como mobilizada em 04/03/2022 (SEI-420001/005017/2025) — pode ser só placa trocada na planilha. Por isso o
grau é sempre `medio`: a cobrança repetida é fato da peça; carro inexistente é hipótese.

SINAL: duas linhas de medição com a mesma placa, contratos diferentes, períodos que se sobrepõem em 2 dias ou mais e
valor cobrado maior que zero nas duas.
FORA (por código): contrato sucessor (períodos seguidos), carro reserva a custo zero, substituição em dias distintos,
o mesmo contrato pago em vários processos, aba velha da planilha colada nos dois processos (mesmo período e valor igual)
e placa antiga × Mercosul (LPX7843 = LPX7I43 é a mesma).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from compliance_agent.padroes import _pagamento_comum as C

ID = "placa_cobrada_em_dois_contratos"
GREP = r"placa"
NOMES = ["medi", "demonst", "planilha", "relat", "fatur"]
MIN_DIAS = 2

_PLACA = re.compile(r"(?<![A-Z0-9])([A-Z]{3})[- ]?(\d[A-Z0-9]\d{2})(?![A-Z0-9])")
_DATA = re.compile(r"(?<!\d)(?:(\d{2})/(\d{2})/(20\d{2})|(20\d{2})-(\d{2})-(\d{2}))(?!\d)")
_VALOR = re.compile(r"(?<![\d.,/])(?:(" + C.MOEDA + r")|(\d{3,5}\.\d{1,4}))(?![\d/])")      # 7.802,04 | 3451.73 (planilha)
_FATOR = re.compile(r"(?<![\d.,])(\d,\d{3,6})(?!\d)")                                     # 1,000000 = mês cheio; 0 = reserva
_CONTRATO = re.compile(r"\b(?:CONTRATO|CT)\b[^\d]{0,30}(\d{1,4})\s?[/-]\s?(20\d{2})(?!\d)")
# planilha com as colunas EDITAL · ATA · CONTRATO antes da placa: «010/2021 | 010/2021 | 064/2021 | - | GOL 1.6»
_TRES = re.compile(r"\b\d{1,4}/20\d{2}[ |]{1,3}\d{1,4}/20\d{2}[ |]{1,3}(\d{1,4})/(20\d{2})\b")


def placa(s: str) -> str:
    """Grafia única: a placa antiga vira a Mercosul (o 5º caractere passa de número a letra)."""
    s = re.sub(r"[- ]", "", s.upper())
    return s if s[4].isalpha() else s[:4] + chr(65 + int(s[4])) + s[5:]


def _datas(s: str) -> list[date]:
    return [d for m in _DATA.finditer(s)
            if (d := C.data_ymd(m[3], m[2], m[1]) if m[3] else C.data_ymd(m[4], m[5], m[6]))]


def _periodo(ds: list[date]) -> tuple[date, date] | None:
    """Início e fim da medição: o 1º par dentro do mesmo mês. «14/12/2021 30/06/2024» é mobilização e fim da medição."""
    for a, b in zip(ds, ds[1:]):
        if (a.year, a.month) == (b.year, b.month) and a < b:
            return a, b
    for a, b in zip(ds, ds[1:]):
        if a < b and b.day >= 28:
            return b.replace(day=1), b
    return None


def _cobrado(s: str) -> float:
    fator = _FATOR.search(s)
    if (fator and not C.num(fator[1])) or re.search(r"\| 0 \| 0(?:\.0+)? ?(?:\||$)", s):     # dias 0 e valor 0 na planilha
        return 0.0
    vs = [C.num(m[1]) if m[1] else float(m[2]) for m in _VALOR.finditer(s)]
    return vs[-1] if vs else 0.0


def _contratos(s: str) -> set[str]:
    return {f"{int(n):03d}/{a}" for n, a in _CONTRATO.findall(s)}


def linhas(texto: str) -> list[dict]:
    """Linhas de medição com valor cobrado: placa, contrato, período e valor. Sem contrato certo → contrato None."""
    u = re.sub(r"\s+", " ", (texto or "").upper())
    do_doc = _contratos(u) | {f"{int(n):03d}/{a}" for n, a in _TRES.findall(u)}
    ms, out = list(_PLACA.finditer(u)), []
    for i, m in enumerate(ms):
        fim = min(ms[i + 1].start() if i + 1 < len(ms) else len(u), m.end() + 260)
        seg = u[m.end():fim]
        per, v = _periodo(_datas(seg)), _cobrado(seg)
        if not per or v <= 0:
            continue
        antes = _TRES.findall(u[max(ms[i - 1].end() if i else 0, m.start() - 160):m.start()])
        ct = {f"{int(antes[-1][0]):03d}/{antes[-1][1]}"} if antes else _contratos(seg) or do_doc
        out.append({"placa": placa(m[0]), "contrato": next(iter(ct)) if len(ct) == 1 else None, "ini": per[0],
                    "fim": per[1], "valor": v, "trecho": u[m.start():fim][:150].strip()})
    return out


def _dias(a: dict, b: dict) -> int:
    return (min(a["fim"], b["fim"]) - max(a["ini"], b["ini"])).days + 1


def cruzar(todas: list[dict]) -> list[dict]:
    """[{contratos, placa, pares}] — cada par é a mesma placa no mesmo período em dois contratos."""
    por_placa, grupos = defaultdict(list), defaultdict(dict)
    for ln in todas:
        if ln["contrato"]:
            por_placa[ln["placa"]].append(ln)
    for pl, ls in por_placa.items():
        for i, a in enumerate(ls):
            for b in ls[:i]:
                if a["contrato"] == b["contrato"] or _dias(a, b) < MIN_DIAS or abs(a["valor"] - b["valor"]) < 0.01:
                    continue
                x, y = sorted((a, b), key=lambda z: (-z["valor"], z["contrato"]))
                grupos[pl, x["contrato"], y["contrato"]].setdefault((y["ini"].year, y["ini"].month), (x, y))
    return [{"placa": pl, "contratos": [c1, c2], "pares": [p for _, p in sorted(g.items())]}
            for (pl, c1, c2), g in grupos.items()]


def varrer(limite: int | None = None) -> dict:
    cob = {"docs_com_placa": 0, "docs_ilegiveis": 0, "linhas_cobradas": 0, "linhas_sem_contrato": 0,
           "nao_coberto": "medição sem placa por linha, planilha em formato americano, contrato que o documento não diz; "
                          "dois contratos de mesmo número em órgãos diferentes; cobrança de valor idêntico nos dois"}
    todas, tags = [], set()
    for tag, arqs in C.grep_candidatos(GREP, None, limite, nomes=NOMES).items():
        pasta = C.ACERVO / tag
        man = C.manifesto(pasta)
        idx = C.docs_por_arquivo(man) if man else {}
        for a in arqs:
            if a not in idx:
                continue
            cob["docs_com_placa"] += 1
            tags.add(tag)
            texto = C.ler(pasta, man, idx[a])
            if not texto:
                cob["docs_ilegiveis"] += 1
                continue
            for ln in linhas(texto):
                cob["linhas_cobradas"] += 1
                cob["linhas_sem_contrato"] += not ln["contrato"]
                todas.append({**ln, "tag": tag, "doc": C.numero_doc(idx[a])})
    achados = []
    for g in cruzar(todas):
        soma = round(sum(y["valor"] for _, y in g["pares"]), 2)
        x, y = g["pares"][0]
        achados.append({
            "processo": C.processo(y["tag"]), "outro_processo": C.processo(x["tag"]), "grau": "medio",
            "placa": g["placa"], "contratos": g["contratos"], "meses": len(g["pares"]), "valor_a_explicar": soma,
            "prova": " | ".join(
                f"{b['ini']:%m/%Y}: contrato {a['contrato']} R$ {C.fmt(a['valor'])} ({C.processo(a['tag'])}, {a['doc']}) e "
                f"contrato {b['contrato']} R$ {C.fmt(b['valor'])} ({C.processo(b['tag'])}, {b['doc']})"
                for a, b in g["pares"][:6]),
            "porque": (f"a placa {g['placa']} foi cobrada no mesmo período em dois contratos, em {len(g['pares'])} mês(es); "
                       "a menor das cobranças soma o valor a explicar. Inocente não excluída: placa trocada na planilha, "
                       "com outro carro rodando. Não prova carro inexistente. Requerer CRLV, termo de entrega e de "
                       "devolução, rastreamento e abastecimento da placa nos meses citados"),
            "fonte": "medições e demonstrativos de fatura (data/sei_arquivo)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, len(tags), cob, achados, "data/sei_arquivo × SIAFE")
