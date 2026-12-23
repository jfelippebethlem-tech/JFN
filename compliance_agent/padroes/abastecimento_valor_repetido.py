# -*- coding: utf-8 -*-
"""Mesma placa abastecida quase todo dia pelo MESMO valor, no extrato que acompanha a fatura do cartão combustível.

ORIGEM (perícia da esteira, conferida na fatura em 23/12/2026): AGETRANSP × Prime, contrato 001/2024,
SEI-100003/000175/2026.
  · doc 138594625 (fatura 3017414, 16 a 31/07/2026): placa SRO6C86, 9 dias entre R$ 299,87 e R$ 300,00. O laudo dizia
    R$ 300,00 também em 17 e 23/07; a fatura traz R$ 266,90 e R$ 224,76 — esses dias não contam.
  · doc 138581106 (fatura 2987996, 1 a 15/07/2026): placa SRD1D01, R$ 337,48 em 7 dias.
LEI: o contrato de origem se rege pela Lei 8.666/1993 (cláusula de regência) — fiscalização é o art. 67, não o art. 117
da Lei 14.133/2021 que o laudo citou. O 117 vale para o contrato regido pela 14.133.

SINAL: na mesma fatura, a mesma placa com valor bruto dentro de uma faixa de R$ 1,00 em 6 ou mais DIAS distintos de
uma janela de 15 dias. Tanque completado varia com o consumo; valor que se repete quase todo dia pede hodômetro e diário
de bordo. Grau sempre `medio`: o extrato não traz hodômetro nem o limite cadastrado no cartão.
FORA: uso frequente com valor variável (RJZ9J89, mesma fatura) e cota semanal fixa (a janela é de 15 dias).
Indício para requerer documentos, não acusação. O condutor é lido no extrato e NÃO sai no achado.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from compliance_agent.padroes import _pagamento_comum as C

ID = "abastecimento_valor_repetido"
# Texto da esteira (E4, PDF nativo): o processo de origem só existe aqui, não em data/sei_arquivo.
TEXTO = C.RAIZ / "data" / "sei_texto"
GREP = r"TICKETS DE TRANSA|Num Nota"          # cabeçalho do extrato de transações
NOMES = ["fatur", "nota", "_nf", "abastec", "combust", "relat"]
FAIXA_RS, MIN_DIAS, JANELA = 1.00, 6, timedelta(days=15)

# data · posto · CNPJ · PLACA (Mercosul ou antiga) · combustível · R$ bruto — sem atravessar a data seguinte
_TRANSACAO = re.compile(r"(\d{2}/\d{2}/\d{4})\s(?:(?!\d{2}/\d{2}/\d{4}).){5,250}?\b([A-Z]{3}\d[A-Z0-9]\d{2})\s+"
                        r"[A-ZÀ-Ú][^$]{2,30}?R\$\s*(" + C.MOEDA + r")", re.S)
_FATURA = re.compile(r"FATURA:?\s*#?\s*(\d{4,})")


def transacoes(texto: str) -> list[tuple]:
    """[(data, placa, valor bruto)] do extrato."""
    return [(d, m[2], C.num(m[3])) for m in _TRANSACAO.finditer(texto or "") if (d := C.data_br(m[1]))]


def _maior_repeticao(linhas: list[tuple]) -> list[tuple]:
    """Linhas (data, valor) da faixa de R$ 1,00 e janela de 15 dias com mais dias distintos."""
    melhor: list[tuple] = []
    for v0 in {v for _, v in linhas}:
        faixa = sorted(x for x in linhas if v0 <= x[1] <= v0 + FAIXA_RS + 0.001)
        for d0 in {d for d, _ in faixa}:
            grupo = [x for x in faixa if d0 <= x[0] < d0 + JANELA]
            if len({d for d, _ in grupo}) > len({d for d, _ in melhor}):
                melhor = grupo
    return melhor


def avaliar_texto(texto: str) -> list[dict]:
    """Placas da fatura com o sinal, a de mais dias primeiro."""
    por_placa = defaultdict(list)
    for d, placa, valor in transacoes(texto):
        por_placa[placa].append((d, valor))
    out = []
    for placa, linhas in por_placa.items():
        g = _maior_repeticao(linhas)
        dias = len({d for d, _ in g})
        if dias >= MIN_DIAS:
            valores = [v for _, v in g]
            out.append({"placa": placa, "dias": dias, "abastecimentos": len(g), "valor_min": min(valores),
                        "valor_max": max(valores), "soma": round(sum(valores), 2),
                        "trecho": "; ".join(f"{d:%d/%m/%Y} R$ {C.fmt(v)}" for d, v in g)})
    return sorted(out, key=lambda x: (-x["dias"], x["placa"]))


def _docs_da_esteira(limite: int | None):
    """(tag, 'doc N', texto) dos extratos em data/sei_texto."""
    if not TEXTO.is_dir():
        return
    r = subprocess.run(["nice", "-n", "19", "ionice", "-c2", "-n7", "grep", "-rlE", "--include=*.e4.json", GREP,
                        str(TEXTO)], capture_output=True, text=True, check=False)
    arqs = sorted(Path(x) for x in r.stdout.splitlines())
    tags = sorted({p.parent.name for p in arqs})[:limite or None]
    for p in arqs:
        if p.parent.name not in tags:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            yield p.parent.name, p.name, None
            continue
        yield (p.parent.name, "doc " + str(d.get("doc_id") or p.name).removeprefix("sei:"),
               "\n".join(str(pg.get("texto") or "") for pg in d.get("paginas") or []))


def _docs_do_arquivo(limite: int | None):
    """(tag, 'doc N', texto) dos extratos em data/sei_arquivo (só documento do manifesto)."""
    for tag, arqs in C.grep_candidatos(GREP, None, limite, nomes=NOMES).items():
        pasta = C.ACERVO / tag
        man = C.manifesto(pasta)
        idx = C.docs_por_arquivo(man) if man else {}
        for a in arqs:
            if a in idx:
                yield tag, C.numero_doc(idx[a]), C.ler(pasta, man, idx[a])


def varrer(limite: int | None = None) -> dict:
    cob = {"faturas_lidas": 0, "extratos_sem_linha_legivel": 0, "docs_ilegiveis": 0,
           "nao_coberto": "extrato escaneado (OCR) e layout sem placa/valor por transação; hodômetro e limite do cartão"}
    vistas, processos, casos = set(), set(), defaultdict(list)
    for fonte in (_docs_da_esteira, _docs_do_arquivo):
        for tag, doc, texto in fonte(limite):
            if texto is None:
                cob["docs_ilegiveis"] += 1
                continue
            processos.add(tag)
            if not transacoes(texto):
                cob["extratos_sem_linha_legivel"] += 1
                continue
            chave = (tag, frozenset(_FATURA.findall(texto)) or doc)     # a mesma fatura juntada duas vezes é uma só
            if chave in vistas:
                continue
            vistas.add(chave)
            cob["faturas_lidas"] += 1
            casos[tag] += [{**r, "doc": doc} for r in avaliar_texto(texto)]
    achados = []
    for tag, cs in casos.items():
        if not cs:
            continue
        cs.sort(key=lambda c: -c["dias"])
        achados.append({
            "processo": C.processo(tag), "grau": "medio", "n_casos": len(cs),
            "prova": " | ".join(f"{c['doc']} — placa {c['placa']}, {c['dias']} dias: {c['trecho']}" for c in cs[:3]),
            "casos": [{k: v for k, v in c.items() if k != "trecho"} for c in cs],
            "porque": ("mesma placa abastecida pelo mesmo valor (faixa de R$ 1,00) em 6 ou mais dias de uma quinzena; "
                       "inocentes não excluídas: valor fixo pedido na bomba ou limite por transação do cartão, com rota "
                       "diária longa. Requerer hodômetro por abastecimento, diário de bordo e parâmetros do cartão"),
            "fonte": "extrato de transações da fatura (data/sei_texto, data/sei_arquivo)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, len(processos), cob, achados, "data/sei_texto + data/sei_arquivo × SIAFE")
