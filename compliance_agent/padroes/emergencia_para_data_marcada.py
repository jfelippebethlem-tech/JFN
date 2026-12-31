# -*- coding: utf-8 -*-
"""Dispensa por emergência para evento que tem data no calendário: o órgão diz que não há tempo de licitar o Carnaval ou o Réveillon.

ORIGEM (31/12/2026): SEGOV × Barra BR. SEI-420001/004392/2024, Réveillon de 2025, R$ 11.367.900,00 (justificativa 90028839, ato 90411302), e
SEI-150002/000410/2025, Carnaval de 2025, R$ 25.656.000,00 (justificativa 94315984, ato 94321713): dois meses depois, a mesma empresa e a
mesma frase, «o curto prazo disponível até a realização do … inviabiliza a tramitação de um processo licitatório regular».

NORMA: Lei 14.133/2021, art. 75, VIII (a emergência é a situação que põe em risco pessoas ou serviços, não a falta de planejamento) e § 6º
(apura-se a responsabilidade de quem deu causa à emergência); art. 12, VII (planejamento das contratações).

SINAL: a justificativa, o termo de referência, o ofício do pedido ou o ato de dispensa funda a contratação em emergência e, na mesma frase,
liga a falta de prazo à data do evento e à licitação. Só festa ou evento de data conhecida: «proximidade do verão» para lancha quebrada do
salvamento marítimo (270121/000524/2021), eleições e ano letivo ficam fora, porque ali a urgência é o equipamento parado ou o serviço.

MEDIÇÃO (31/12/2026, 41.300 pastas; 27.264 processos com peça do pedido): 3 achados, todos verdadeiros, de 2 contratações da mesma empresa
(o terceiro é o pagamento do Carnaval, 420001/001478/2025). É raro no Estado; a regra fica para os próximos.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "emergencia_para_data_marcada"
_TITULO = re.compile(r"justificativa|termo de refer|estudo t[ée]c|\bato\b|autoriza|of[íi]cio|dispensa", re.I)
_EMERGENCIA = re.compile(r"contrata[çc][ãa]o emergencial|dispensa emergencial|situa[çc][ãa]o (?:de )?emerg|art\w*\.?\s*75[^.]{0,30}\bVIII\b", re.I)
_EVENTO = re.compile(r"\b(?:carnaval|r[ée]veillon|semana santa|rock in rio|festas? (?:juninas?|natalinas?|de fim de ano)|natal\b(?!/)|"
                     r"dia das crian[çc]as)", re.I)
_PRAZO = re.compile(r"proximidade|curto (?:espa[çc]o|prazo|lapso)|ex[íi]gu\w+|tempo h[áa]bil", re.I)
_LICITAR = re.compile(r"licita[çc]|licitat[óo]ri|certame|preg[ãa]o", re.I)
_VALOR = re.compile(r"valor total\s*:?\s*R\$\s*([\d.]+,\d{2})", re.I)


def frase(texto: str) -> dict | None:
    """{evento, trecho} da frase em que falta prazo para licitar o evento; None sem ela ou sem emergência no documento."""
    t = re.sub(r"[\s\u200b]+", " ", texto or "")
    if not _EMERGENCIA.search(t):
        return None
    for m in _EVENTO.finditer(t):
        antes, depois = t[max(0, m.start() - 260):m.start()].split(".")[-1], t[m.end():m.end() + 260].split(".")[0]
        f = antes + m[0] + depois
        if _PRAZO.search(f) and _LICITAR.search(f):
            return {"evento": m[0].capitalize(), "trecho": f.strip()}
    return None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    docs, evento, trecho, valor = [], "", "", None
    for d in sel:
        texto = C.ler(pasta, man, d, 120_000)
        f = frase(texto)
        if f:
            docs.append(C.numero_doc(d))
            evento, trecho = evento or f["evento"], trecho or f["trecho"]
            v = _VALOR.search(texto)
            valor = C.num(v[1]) if v else valor
    return ([{"processo": C.processo(pasta.name), "docs": docs, "evento": evento, "trecho": trecho, "valor": valor}] if docs else []), \
        {"processos_com_peca_do_pedido": 1}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TITULO, _do_processo, so, limite)
    C.completar_com_ob(brutos)
    achados = [{
        "processo": b["processo"], "grau": "forte", "valor_pago_ob": b["valor_pago_ob"], "credor": b["credor"], "valor_contratado": b["valor"],
        "fato": " ".join([b["evento"], *b["docs"]]),
        "prova": f"{', '.join(b['docs'][:4])}: «{C.mascarar_cpf(b['trecho'])}»" + (f". Dispensa de R$ {C.fmt(b['valor'])}" if b["valor"] else ""),
        "porque": (f"{b['evento']} tem data conhecida; falta de tempo para licitar é falta de planejamento, e a lei manda apurar quem deu causa. Não "
                   "prova sobrepreço nem favorecimento. Inocentes não excluídas: a tarefa era de outro ente e só chegou ao órgão na véspera; a "
                   "licitação aberta a tempo fracassou. Requerer a data do primeiro pedido, o plano anual de contratações e a apuração do § 6º"),
        "fonte": "peças do pedido nos autos (SEI) × OB do SIAFE"} for b in brutos]
    return C.resultado(ID, cob.get("processos_com_peca_do_pedido", 0), cob, achados, "data/sei_arquivo × SIAFE")
