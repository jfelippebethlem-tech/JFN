# -*- coding: utf-8 -*-
"""INSS não retido porque «o serviço é prestado pelos próprios sócios», quando quem trabalhou não é sócio (26/12/2026). Sem IA.

A contratante retém 11% da nota de serviço por cessão de mão de obra (Lei 8.212/1991, art. 31; IN RFB 2.110/2022, arts. 110 e 112,
XXIII para a saúde). O art. 115, III, dispensa só o serviço de profissão regulamentada prestado «pessoalmente pelos sócios, sem o
concurso de empregados ou de outros contribuintes individuais». Aqui a declaração do processo é confrontada com a folha ou escala
do MESMO processo e com o quadro da Receita, o de hoje e o já visto (defesa do quadro desatualizado).

  forte        menos de 10% de quem trabalhou é ou foi sócio
  a_conferir   parte é sócia: a empresa pode ser mesmo dos médicos, mas nem todos são

Sociedade em conta de participação é defesa comum (`scp`): pelo art. 991 do Código Civil a atividade é exercida só pelo sócio
ostensivo, e o participante não entra no quadro. `base_11` é 11% do bruto, teto da retenção: NÃO é prejuízo, pois a retenção
antecipa tributo que a empresa pode ter recolhido, e material pode sair da base. Falta provar a cessão de mão de obra.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable

from compliance_agent.identidade_pessoa import normalizar_nome

MIN_PESSOAS = 5         # com menos gente lida, a peça pode ser só um recorte da equipe
POUCOS = 0.10
SEM_RETENCAO = 0.95     # 1,2% de IR deixa 98,8%; com os 11% a empresa recebe no máximo 89%
_RX = (("aceite", re.compile(r"CONSIDERANDO A DECLARACAO DE SOCIOS.{0,120}NAO RETENCAO")),
       ("scp", re.compile(r"SOCIOS? PARTICIPANTES?.{0,120}CONTA DE PARTICIPACAO")),
       ("declara", re.compile(r"PRESTAD\w+ (?:PESSOALMENTE |EXCLUSIVAMENTE )?PEL\w+ (?:PROPRIOS )?SOCIOS")))


def declaracao(texto: str) -> str | None:
    t = normalizar_nome(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", texto or ""))
    return next((tipo for tipo, rx in _RX if rx.search(t)), None)


def _socios(fonte: sqlite3.Connection, raiz: str) -> set[str]:
    linhas = fonte.execute("SELECT doc_socio FROM socios_receita WHERE cnpj_basico = ? UNION SELECT doc_socio FROM socio_historico "
                           "WHERE cnpj_basico = ?", (raiz, raiz))
    return {m[1] for (d,) in linhas if (m := re.fullmatch(r"\*{3}(\d{6})\*{2}", d or ""))}


def cruzar(fonte: sqlite3.Connection, alvos: Iterable[dict], pecas: Iterable[tuple], pessoas: Iterable[tuple]) -> dict:
    """`alvos` = {processo, cnpj_raiz, empresa, bruto, pago, inss}: `pago` é a OB à empresa, `inss` a OB da retenção.
    `pecas` = (processo, doc_id, texto); `pessoas` = (processo, doc_id, cpf6, peca), como em `tac_pessoa`."""
    diz, gente, folha = defaultdict(lambda: defaultdict(set)), defaultdict(set), set()
    for proc, doc, texto in pecas:
        if tipo := declaracao(texto):
            diz[proc][tipo].add(doc)
    for proc, _doc, cpf6, peca in pessoas:
        if peca in ("folha", "escala"):
            gente[proc].add(cpf6)
            if peca == "folha":
                folha.add(proc)
    itens, sem_pessoas, sem_quadro = [], 0, 0
    for a in alvos:
        p = a["processo"]
        d = diz.get(p, {})
        if not (d.get("declara") or d.get("aceite")) or a["inss"] or a["pago"] < SEM_RETENCAO * a["bruto"]:
            continue
        quem, quadro = gente.get(p, set()), _socios(fonte, a["cnpj_raiz"])
        if len(quem) < MIN_PESSOAS:
            sem_pessoas += 1
            continue
        if not quadro:
            sem_quadro += 1
            continue
        socias = len(quem & quadro)
        if socias == len(quem):
            continue
        itens.append({**a, "nivel": "forte" if socias < POUCOS * len(quem) else "a_conferir", "pessoas": len(quem), "socias": socias,
                      "quadro": len(quadro), "presenca": p in folha, "scp": bool(d.get("scp")),
                      "docs": sorted(d.get("declara", set()) | d.get("aceite", set())), "base_11": round(a["bruto"] * 0.11, 2)})
    itens.sort(key=lambda x: (x["nivel"] != "forte", -x["bruto"]))
    return {"itens": itens, "sem_pessoas": sem_pessoas, "sem_quadro": sem_quadro}
