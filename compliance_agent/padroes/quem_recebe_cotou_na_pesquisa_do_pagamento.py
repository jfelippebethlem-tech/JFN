# -*- coding: utf-8 -*-
"""A empresa que recebe é uma das que cotaram na pesquisa usada para dizer que o preço dela é de mercado.

ORIGEM: SEI-080002/017927/2026 (Fundação Saúde, pagamento sem contrato): a planilha compara o cobrado pela Eco Rio com a média de três cotações, e uma delas é da própria Eco Rio, 67,8% acima do que ela cobra. O órgão
conclui «-32%, abaixo do mercado». Com a cotação de quem recebe dentro da média, a comparação não mede o mercado.

SINAL: a planilha de custos do processo PAGO nomeia quem cotou («PESQUISA DE PREÇOS DO PROCESSO SEI-X – EMPRESA Y – CNPJ Z») e o CNPJ (raiz) é o do credor da OB. medio, sempre: a lei não proíbe pedir cotação a quem já presta.
FORA (por código): contrato do PNCP, banco ou painel de preços e ata, listados na mesma planilha (preço público, não cotação); CNPJ longe do cabeçalho; pago abaixo de R$ 50 mil.
NÃO usa a ordem das colunas: o texto extraído troca a ordem (080002/023181/2026), por isso a regra não diz qual valor é de quem.
Difere de `cobrado_igual_a_propria_cotacao` (o preço é IGUAL ao cotado) e de `pesquisa_de_precos_vencida_reusada` (a pesquisa venceu).
INOCENTES NÃO EXCLUÍDAS: poucas empresas no mercado; o resultado seria o mesmo sem a cotação dela (foi assim na origem: 27% abaixo da média das outras duas).
Norma: Lei 14.133/2021 art. 23, §1º, IV; Decreto estadual 48.816/2023.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "quem_recebe_cotou_na_pesquisa_do_pagamento"
PISO = 50_000.0
_TIT = re.compile(r"planilha|mapa (?:de|comparativ)|quadro|pesquisa de pre|composi", re.I)
_COTOU = re.compile(r"PESQUISA\s+DE\s+PRE[ÇC]OS\s+DO\s+PROCESSO\s+(?:SEI)?\s*-?\s*(\d{6}/\d{6}/20\d\d)((?:(?!PESQUISA\s+DE\s+PRE).){3,160}?)CNPJ\s*:?\s*(\d\d\.?\d{3}\.?\d{3}/\d{4}-?\d\d)", re.I)
_PUBLICO = re.compile(r"PNCP|BANCO\s+DE\s+PRE|PAINEL\s+DE\s+PRE|\bATA\b|CONTRATO", re.I)


def cotantes(texto: str) -> set[tuple[str, str]]:
    """{(processo da pesquisa, CNPJ)} de quem a planilha diz que cotou. Função pura."""
    t = re.sub(r"(?<=\d)\s*/\s*(?=\d)", "/", re.sub(r"(?:\\n|\s)+", " ", texto or ""))
    return {(m.group(1), re.sub(r"\D", "", m.group(3))) for m in _COTOU.finditer(t) if not _PUBLICO.search(m.group(2))}


def grau(credor: str | None, cotou: set[str]) -> str | None:
    """Mesma raiz de CNPJ entre quem recebe e quem cotou. Função pura."""
    return "medio" if credor and len(credor) == 14 and credor[:8] in {c[:8] for c in cotou} else None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    out = [{"processo": C.processo(pasta.name), "doc": C.numero_doc(d), "titulo": str(d.get("titulo") or "")[:80], "cotantes": sorted(cs)}
           for d in sel if (cs := cotantes(C.ler(pasta, man, d, 80_000) or ""))]
    return out, {"processos_lidos": 1, "nomeiam_quem_cotou": int(bool(out))}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, sorted({b["processo"] for b in brutos})) if brutos else {}
    finally:
        con.close()
    achados, cob["sem_ob_paga"] = [], 0
    for b in brutos:
        o = obs.get(b["processo"], [])
        cob["sem_ob_paga"] += not o
        if any(a["processo"] == b["processo"] for a in achados):   # uma planilha basta
            continue
        cnpjs = {c for _, c in b["cotantes"]}
        dela = [x for x in o if grau(re.sub(r"\D", "", str(x.get("credor") or "")), cnpjs)]
        pago = C.pago(dela)
        if pago is None or pago < PISO:
            continue
        raiz = re.sub(r"\D", "", str(dela[0]["credor"]))[:8]
        pesq = sorted({p for p, c in b["cotantes"] if c[:8] == raiz})
        achados.append({"processo": b["processo"], "grau": "medio", "fato": f"{b['processo']}|{pesq[0]}|{raiz}",
                        "prova": f"{b['titulo']}, {b['doc']}: a planilha nomeia {len(cnpjs)} empresa(s) que cotaram, e uma é {dela[0].get('nome_credor') or 'a credora'} (CNPJ raiz {raiz}), que recebeu R$ {C.fmt(pago)} neste processo. Pesquisa: SEI-{', SEI-'.join(pesq)}.",
                        "porque": ("o preço de quem recebe foi dito «de mercado» por uma média que inclui a cotação dela. Abrir a planilha, achar a coluna dela, refazer a média sem essa cotação e ver se a conclusão muda; comparar o que ela cotou com o que cobra. "
                                   "Inocentes não excluídas: poucas empresas no mercado; resultado igual sem a cotação dela. Norma: Lei 14.133/2021 art. 23, §1º, IV; Decreto estadual 48.816/2023"),
                        "fonte": "planilha de custos nos autos (SEI) × SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_lidos", 0), cob, achados, "data/sei_arquivo × SIAFE")
