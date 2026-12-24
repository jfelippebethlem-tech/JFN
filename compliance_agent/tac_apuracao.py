# -*- coding: utf-8 -*-
"""TAC pago sem prova de que se apurou quem deu causa ao serviço sem contrato (24/12/2026). Sem IA.

Pagar por termo de ajuste exige apurar a responsabilidade de quem deixou o serviço correr sem contrato (Lei 14.133/2021, art. 149;
Decreto estadual 47.283/2020, art. 4º, III; Enunciado 08 da PGE-RJ). O parecer jurídico cobra a sindicância em quase todo processo; o que
falta saber é se ela foi ABERTA. Aqui, por documento: `instaurada` (diz que foi aberta, por qual processo ou comissão) ou `pedida` (só
cobra, recomenda ou promete). Por processo lido: nenhum documento `instaurada` = indício, a conferir.

Limites ditos ao leitor: a apuração pode correr em outro processo sem ser citada neste (na Fundação Saúde, a Portaria 2.696 criou comissão
permanente para os TACs de 2026), por isso o nível nunca passa de médio: é falta de prova no processo, não prova de omissão; documento restrito ou não lido que possa trazê-la (despacho, parecer, portaria) = não avaliado.
"""
from __future__ import annotations

import re
import unicodedata

_SEI = r"SEI ?[-NO.]* ?\d{6} ?/ ?\d{4,6} ?/ ?20\d\d"
_RX_INSTAURADA = re.compile("|".join((
    r"COMISSAO (?:PERMANENTE )?DE SINDICANCIA",
    r"SINDICANCIA(?: ADMINISTRATIVA)? (?:JA )?(?:FOI|FORA|ESTA SENDO|ENCONTRA-SE) (?!NECESS)\w+",
    # o «D» final é o quesito do checklist da PGE («foi instaurada sindicância para apuração de responsabilidades dos agentes…?»)
    r"(?:FOI|FORA) (?:DEVIDAMENTE )?(?:INSTAURAD|PUBLICAD|ABERT|PROVIDENCIAD|DETERMINAD)\w*(?: \S+){0,12} SINDICANCIA(?! PARA APURACAO DE RESPONSABILIDADES D)",
    r"SINDICANCIA[^?]{0,160}" + _SEI, _SEI + r"[^?]{0,120}SINDICANCIA",
    r"(?:INSTAURAD|ABERT)\w+(?: \S+){0,14} APURA\w+ (?:\S+ ){0,8}RESPONSABILI\w+[^?]{0,100}" + _SEI,
    r"APOS A INSTAURACAO DE SINDICANCIA", r"INSTAURAR (?:A )?SINDICANCIA(?: \S+){0,12} DESIGNA")))
_RX_PEDIDA = re.compile(r"SINDICANCIA|APURA\w+ (?:\S+ ){0,3}RESPONSABILI\w+ (?:\S+ ){0,3}(?:AGENTE|SERVIDOR|QUEM)")
RX_PODE_TRAZER = re.compile(r"DESPACHO|PARECER|PORTARIA|SINDIC|AUDITORIA|CORREG|OFICIO", re.I)


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper())


def apuracao(texto: str, processo: str) -> tuple[str, str] | None:
    """(`instaurada` | `pedida`, trecho) do documento, ou None se ele não fala do assunto."""
    t = _norm(texto).replace(processo, "")
    if "SINDICANCIA" not in t and "APURA" not in t:
        return None
    m = None if "CHECKLIST" in t[:300] else _RX_INSTAURADA.search(t)
    estado = "instaurada" if m else "pedida"
    m = m or _RX_PEDIDA.search(t)
    return (estado, re.sub(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)", "", t[max(0, m.start() - 120):m.end() + 160])) if m else None


def sem_apuracao(processos: list[tuple], achados: list[tuple], pendentes: list[tuple], cadeias: list[dict]) -> dict:
    """`processos` = (processo, cnpj_raiz, empresa, pago, docs lidos); `achados` = (processo, doc_id, estado, trecho);
    `pendentes` = (processo, título) dos documentos restritos ou não lidos; `cadeias` de `tac_pago.cadeias`."""
    por: dict[str, dict[str, list]] = {}
    for p, doc, estado, trecho in achados:
        por.setdefault(p, {}).setdefault(estado, []).append((doc, trecho))
    cego = {p for p, titulo in pendentes if RX_PODE_TRAZER.search(_norm(titulo))}
    elo = {p: c for c in cadeias for p in c["processos"]}
    r = {"lidos": len(processos), "com_apuracao": 0, "nao_avaliados": 0, "itens": []}
    for p, raiz, empresa, pago, lidos in processos:
        if por.get(p, {}).get("instaurada"):
            r["com_apuracao"] += 1
        elif p in cego or not lidos:
            r["nao_avaliados"] += 1
        else:
            pedidas, c = por.get(p, {}).get("pedida", []), elo.get(p)
            r["itens"].append({"processo": p, "cnpj_raiz": raiz, "empresa": empresa, "pago": round(float(pago), 2), "lidos": lidos,
                               "nivel": "medio", "cadeia": c["meses"] if c else 0,
                               "pedida_em": [d for d, _ in pedidas][:20], "trecho": pedidas[-1][1] if pedidas else ""})
    r["itens"].sort(key=lambda x: (not x["cadeia"], -x["pago"], x["processo"]))
    return r
