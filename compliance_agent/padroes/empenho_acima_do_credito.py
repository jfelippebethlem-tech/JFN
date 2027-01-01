# -*- coding: utf-8 -*-
"""Nota de empenho cujo próprio quadro «Saldo Dotação» imprime saldo NEGATIVO depois do empenho.

ORIGEM (vigia do Sonnet, 23/12/2026): SEI-150001/001811/2026 — 2026NE00145: 57.333.789,41 − 70.483.656,00 −
95.202,64 = −13.245.069,23, impresso na nota. O Opus viu, o Sonnet não: é conta, e conta quem faz é o código.

NORMA: Lei 4.320/1964 art. 59 (o empenho não pode exceder o limite dos créditos concedidos); CF art. 167, II.

SINAL: o quadro atual do SIAFE-Rio traz seis números em ordem fixa (indisponível antes, disponível, pré-empenhado,
bloqueado, valor da NE, saldo após), conferida no PDF da nota de origem. O saldo soma o indisponível, que pode ter
qualquer sinal (positivo em 1/3 das notas). Só vale quadro em que disponível + indisponível − NE = saldo ao centavo.
GRAU: medio = a NE, sozinha, passa do crédito disponível impresso e o saldo fica abaixo de −R$ 1.000,00; fraco = só o crédito
indisponível deixa o saldo negativo, ou o estouro é menor que isso. Nunca forte.
EXPLICAÇÕES INOCENTES: contingenciamento posterior à dotação (por isso fraco); quadro calculado na impressão, depois de
remanejamento; descentralização de crédito pendente. Anulação (a conta fecha somando) não entra.
MEDIDO em 5.000 notas do acervo: o quadro atual fecha em 3.682 de 3.687; negativas, 67 (1,8%). O quadro antigo (até 2023) não
imprime o valor da NE: fica fora da base e é contado em `quadro_antigo`, nunca lido como regular.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _aditivos_comum as C

ID = "empenho_acima_do_credito"
PISO = 1_000_00          # centavos. Saldo de −R$ 2,00 numa nota de R$ 1,00 (SEI-260006/053876/2026) é ajuste, não estouro: a perícia leu e nada viu
_RE_TIT_NE = re.compile(r"nota\s+de\s+empenho|\bNE\b", re.I)
_RE_VALOR = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}(?!\d)")
_RE_ANTIGO = re.compile(r"C\s?r\s?[ée]\s?d\s?i\s?t\s?o\s+d\s?i\s?s\s?p\s?o\s?n")
_RE_NUM = re.compile(r"\b\d{4}NE\d{3,6}\b")


def _centavos(s: str) -> int:
    return int(re.sub(r"[.,]", "", s))


def quadro(texto: str) -> dict | None:
    """O quadro «Saldo Dotação» do formato atual, em centavos; None se ausente, antigo ou se a conta não fecha."""
    i = texto.find("Saldo Dotação")
    if i < 0:
        return None
    bloco = re.split(r"Observa|Emitido", texto[i:i + 420])[0]
    v = [_centavos(x) for x in _RE_VALOR.findall(bloco)]
    if "Créd. Disp." not in bloco or len(v) != 6:
        return None
    indisponivel, disponivel, _pre, _bloq, ne, saldo = v
    if ne <= 0 or disponivel + indisponivel - ne != saldo:
        return None
    m = _RE_NUM.search(texto)
    return {"ne": m.group(0) if m else None, "disponivel": disponivel, "indisponivel": indisponivel, "valor": ne,
            "saldo": saldo}


def avaliar(q: dict | None) -> str | None:
    if not q or q["saldo"] >= 0:
        return None
    return "medio" if q["valor"] > q["disponivel"] and q["saldo"] <= -PISO else "fraco"


def _reais(c: int) -> str:
    return ("-" if c < 0 else "") + f"R$ {abs(c) / 100:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "notas_de_empenho": 0, "quadro_lido": 0, "saldo_negativo": 0}
    cob = {"sem_texto": 0, "quadro_antigo": 0, "outro_documento_ou_conta_nao_fecha": 0}
    achados, processos = [], 0
    for tag, p in idx.items():
        lidas, negativas = 0, {}
        for d in p["docs"]:
            if d.get("alheio") or not _RE_TIT_NE.search(d["titulo"] or ""):
                continue
            funil["notas_de_empenho"] += 1
            t = C.ler(d, 12000)
            q = quadro(t)
            if q is None:
                cob["sem_texto" if len(t) < 80 else "quadro_antigo" if _RE_ANTIGO.search(t) else
                    "outro_documento_ou_conta_nao_fecha"] += 1
                continue
            lidas += 1
            if g := avaliar(q):
                negativas.setdefault(q["ne"] or d["i"], (g, d, q))
        funil["quadro_lido"] += lidas
        processos += bool(lidas)
        if not negativas:
            continue
        funil["saldo_negativo"] += len(negativas)
        itens = sorted(negativas.values(), key=lambda x: (x[0] != "medio", x[2]["saldo"]))
        prova = "; ".join(
            f"doc {d['i']} ({d['titulo'][:60]}) — NE {q['ne'] or 's/nº'}: disponível {_reais(q['disponivel'])}, "
            f"indisponível {_reais(q['indisponivel'])}, valor da NE {_reais(q['valor'])}, saldo após a NE "
            f"{_reais(q['saldo'])}" for _, d, q in itens[:4])
        g = itens[0][0]
        porque = ("O valor da nota passa do crédito disponível impresso nela mesma" if g == "medio" else
                  "O crédito indisponível deixa negativo o saldo impresso na própria nota")
        achados.append(C.achado(
            C.chave_de_tag(tag), g, prova=prova, fonte=f"notas de empenho dos autos ({p['fonte']})", n_notas=len(itens),
            porque=(porque + " (Lei 4.320/1964, art. 59). Indício a conferir no SIAFE: contingenciamento, quadro "
                    "calculado na impressão ou crédito descentralizado explicam. Empenho não é pagamento.")))
    return C.resultado(ID, processos, cob, achados, funil)
