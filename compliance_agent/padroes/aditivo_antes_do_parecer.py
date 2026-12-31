# -*- coding: utf-8 -*-
"""Termo aditivo já assinado pela empresa e pela autoridade quando o parecer jurídico ainda examinava a minuta.

ORIGEM (caso do vault): CBMERJ, aditivos de 2020 a 2024 assinados antes do parecer (termos em papel, fora do alcance desta leitura). Lidos no original:
FUNARJ, SEI-180002/001293/2026: o termo (145901102) tem a assinatura da empresa e do presidente em 06/11/2026, e o parecer (147186788), de 24/11/2026, aceita a
minuta «DESDE QUE, antes da assinatura do Termo Aditivo», se junte a anuência da empresa. INEA × RTC, SEI-070002/008296/2022: 2º termo de 09/08/2024 (80658361),
Parecer 207 de 22/08/2024 (81537222).

SINAL: no mesmo processo, o termo aditivo tem a assinatura eletrônica de usuário externo E de autoridade do órgão; todas são anteriores à primeira assinatura
do parecer jurídico cujo assunto é aditivo; o ordinal não diverge; e NENHUM parecer jurídico sobre aditivo é anterior ao termo.
  · forte = mesmo ordinal lido nos dois, até 180 dias depois;   · medio = ordinal não lido num dos dois, até 60 dias depois.
O QUE NÃO CONTA (tudo visto no original): minuta assinada só por quem a redigiu (Vibra, SEI-270131/000550/2023, 75774446); termo pré-assinado só pela empresa (Correios,
SEI-270131/000157/2022, 42143791); parecer do termo seguinte, de apostila ou de distrato; parecer referencial da PGE; «Parecer 21» de fiscal que avalia o serviço (71653340).
INOCENTES NÃO EXCLUÍDAS: parecer referencial ou minuta-padrão que dispensa o do caso; parecer anterior em outro processo ou não capturado; termo refeito depois do
parecer. Pedir a data de eficácia e o parecer que valia na assinatura. Indício, não acusação.
Norma: Lei 14.133/2021 art. 53, caput e §4º; Lei 8.666/1993 art. 38, parágrafo único; Lei 13.019/2014 art. 35, VI (parcerias).
"""
from __future__ import annotations

import re
from datetime import datetime

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C

ID = "aditivo_antes_do_parecer"
MAX_MESMO_ORDINAL, MAX_SEM_ORDINAL = 180, 60
_TIT_TERMO = re.compile(r"termo aditivo|aditivo ao contrato|\d\s?[ºo°]?\s*t\.?\s?a\b", re.I)
_TIT_TERMO_FORA = re.compile(r"minuta|publica|parecer|despacho|solicit|checklist|proposta|extrato|manifest|autoriz|pedido|e-?mail|errata|garantia|empenho", re.I)
_TIT_PARECER = re.compile(r"^(?:anexo |documento )?parecer\b", re.I)
_TIT_PARECER_FORA = re.compile(r"t[eé]cnic|cont[aá]b|conclus|favorab|an[aá]lise para|execu|financ|fiscal|minuta|presta|econ[oô]mic", re.I)
_TIT = re.compile(_TIT_TERMO.pattern + "|" + _TIT_PARECER.pattern, re.I)
_ASS = re.compile(r"assinado eletronicamente por (.{3,160}?),?\s*em\s+(\d{2}/\d{2}/\d{4})[, ]+[àa]s\s+(\d{2}:\d{2})", re.I)
_ORDINAIS = "primeiro segundo terceiro quarto quinto sexto setimo oitavo nono decimo".split()
_ROMANOS = {r: i for i, r in enumerate("i ii iii iv v vi vii viii ix x".split(), 1)}
_ORDINAL = re.compile(r"\b(\d{1,2})\s?[oºa°]?\s*(?:\([^)]{3,20}\)\s*)?(?:(?:termo )?(?:de )?aditivo|t\.?\s?a\b\.?)|\b(" + "|".join(_ORDINAIS)
                      + r")\s+(?:\([^)]{1,9}\)\s*)?(?:termo )?(?:de )?aditivo|\b(" + "|".join(sorted(_ROMANOS, key=len, reverse=True)) + r")\s+termo aditivo|termo aditivo (i{1,3}|iv|v)\b")
_AUTORIDADE = re.compile(r"secretari[oa] de|secretari[oa] exec|subsecretari|president|\bdiretor|ordenador|superintend|comandante|reitor|^secretari[oa]$")
_JURIDICO = re.compile(r"assessoria juridica|procurador|assjur|assejur|procuradoria|diretoria juridica|consultoria juridica")


def assinaturas(texto: str) -> dict | None:
    """{primeira, ultima, cargos} das assinaturas eletrônicas; None sem nenhuma. Só o cargo é guardado, nunca o nome."""
    t = re.sub(r"\s+", " ", texto or "")
    achadas = []
    for quem, dia, hora in _ASS.findall(t):
        try:
            quando = datetime.strptime(f"{dia} {hora}", "%d/%m/%Y %H:%M")
        except ValueError:
            continue
        if possivel(quando.date()):
            achadas.append((quando, C.norm(quem).split(", ", 1)[-1][:80]))
    if not achadas:
        return None
    ds = [a for a, _ in achadas]
    return {"primeira": min(ds), "ultima": max(ds), "cargos": {q for _, q in achadas}}


def firmado(a: dict) -> bool:
    """A empresa (usuário externo) e uma autoridade do órgão assinaram; senão é minuta ou termo pré-assinado."""
    return any("usuario externo" in c for c in a["cargos"]) and any(_AUTORIDADE.search(c) for c in a["cargos"])


def ordinais(texto: str) -> set[int]:
    return {int(a) if a else _ORDINAIS.index(b) + 1 if b else _ROMANOS[c or d] for a, b, c, d in _ORDINAL.findall(C.norm(texto))}


def ler_parecer(texto: str) -> dict | None:
    """{em: primeira assinatura, ordinal: o maior do assunto} do parecer JURÍDICO cujo assunto (primeiros 2.500 caracteres) é aditivo; apostila,
    distrato e parecer referencial ficam de fora."""
    n, a = C.norm(texto), assinaturas(texto)
    if not a or not _JURIDICO.search(n[:3000]) or not re.search(r"aditiv", n[:2500]) or re.search(r"referencial|apostilament|distrato|rescis", n[:1800]):
        return None
    return {"em": a["primeira"], "ordinal": max(ordinais(n[:4000]), default=None)}


def julgar(ultima: datetime, ordinal_termo: int | None, pareceres: list[dict]) -> dict | None:
    """`ultima` = última assinatura do termo; `pareceres` = todos os jurídicos sobre aditivo do processo. {grau, parecer, dias} ou None."""
    if not pareceres or any(p["em"] <= ultima for p in pareceres):
        return None
    p = min(pareceres, key=lambda p: p["em"])
    dias = (p["em"].date() - ultima.date()).days
    lidos = bool(ordinal_termo and p["ordinal"])
    if (lidos and ordinal_termo != p["ordinal"]) or dias > (MAX_MESMO_ORDINAL if lidos else MAX_SEM_ORDINAL):
        return None
    return {"grau": "forte" if lidos else "medio", "parecer": p, "dias": dias}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    tit = lambda d: str(d.get("titulo") or "")  # noqa: E731
    termos = [d for d in sel if _TIT_TERMO.search(tit(d)) and not _TIT_TERMO_FORA.search(tit(d))]
    docs = [d for d in sel if _TIT_PARECER.search(tit(d)) and not _TIT_PARECER_FORA.search(tit(d))]
    if not termos or not docs:
        return [], {}
    pareceres = [{**p, "doc": C.numero_doc(d)} for d in docs if (p := ler_parecer(C.ler(pasta, man, d, teto=300000)))]
    if not pareceres:
        return [], {}
    comparados, achados = 0, []
    for d in termos:
        texto = C.ler(pasta, man, d, teto=300000)
        a = assinaturas(texto)
        if not a or not firmado(a) or "clausula" not in C.norm(texto[:20000]):
            continue
        comparados = 1
        r = julgar(a["ultima"], max(ordinais(tit(d)) or ordinais(texto[:1500]), default=None), pareceres)
        if r:
            achados.append({"processo": C.processo(pasta.name), "termo": C.numero_doc(d), "em": a["ultima"], **r})
    return achados, {"processos_com_termo_e_parecer_assinados": comparados}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": b["processo"], "grau": b["grau"], "dias_antes_do_parecer": b["dias"],
        "prova": (f"{b['termo']}: termo aditivo assinado pela empresa e pela autoridade do órgão, a última assinatura em {b['em']:%d/%m/%Y %H:%M}; "
                  f"{b['parecer']['doc']}: o parecer jurídico só foi assinado em {b['parecer']['em']:%d/%m/%Y %H:%M}, {b['dias']} dia(s) depois; "
                  "não há parecer jurídico anterior sobre aditivo entre os documentos lidos"),
        "porque": ("o exame jurídico é prévio à assinatura. Inocentes não excluídas: parecer referencial ou minuta-padrão que dispensa o do caso; parecer anterior "
                   "fora dos autos lidos. Pedir o parecer que valia na data da assinatura e a data de eficácia do termo"),
        "fonte": "termo aditivo e parecer nos autos (SEI) × OB do SIAFE (piso)"} for b in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_termo_e_parecer_assinados", 0), cob, achados, "data/sei_arquivo × SIAFE")
