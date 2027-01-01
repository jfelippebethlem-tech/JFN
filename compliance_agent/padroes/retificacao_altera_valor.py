# -*- coding: utf-8 -*-
"""Termo de retificação / rerratificação / apostila que MUDA VALOR ("onde se lê R$ A … leia-se R$ B"), e valor em
número que discorda do extenso no próprio termo.

ORIGEM (perícias integrais 18/11/2026): INEA × Brasform, SEI-070002/006481/2024 — "Leia-se ... R$ 20.617.970,44"
replicando na renovação o acréscimo de 2024; INEA × Lytoranea, 006627/2024 doc 254 — apostila "Onde lê-se … R$
1.293.367,35" → "R$ 5.715.379,35"; INEA × Geo Ambiental, 005897/2024 doc 472 — "R$ 1.815.002,86 (cinco milhões,
setecentos e quinze mil, trezentos e setenta e nove reais e trinta e cinco centavos)".

POR QUE IMPORTA. Valor de contrato só muda por termo aditivo (L8 art. 65; L14.133 art. 124); apostila serve a
reajuste previsto e empenho (L8 art. 65 §8º; L14.133 art. 136). Retificação que troca o número é alteração de valor
sem o rito do aditivo; e número × extenso divergente deixa o valor juridicamente incerto (prevalece o extenso, CC
art. 1.025 por analogia de praxe) — o pago pode ter seguido o número errado.

GRAU: medio para ambos (indício; pede a memória de cálculo); fraco = nunca emitido. Não há "forte" automático:
erro material corrigido é explicação inocente frequente.
EXPLICAÇÕES INOCENTES: correção de erro de digitação sem efeito financeiro (pede conferir NL/OB); reajuste
apostilado (permitido) — o achado registra se o termo cita reajuste; redução do valor (CBMERJ × Geometrie, contratos
98 a 101/2022: as quatro apostilas baixaram o preço).
FORA (01/01/2027, lidos no original depois de a perícia não confirmar): o «leia-se» que repete o valor e só o detalha, sem número maior
(IVB × NTSEC, 080004/002339/2026; GSI × CS Brasil, 430002/002573/2026); número mal digitado que só ganha o algarismo que faltava (INEA,
070002/017278/2026: «71.443.87,35»); errata de EDITAL impressa na mesma página do Diário Oficial (080004/002452/2026: é dos Bombeiros, não do IVB).
MEDIDO: dos 298 pares do acervo (173 achados), 57 só repetiam o valor; quatro processos ficam sem nada a apontar (todos IVB) e 53 da GSI perdem um dos pares.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.reporting.intel_base import moeda

ID = "retificacao_altera_valor"
_RE_TIT = re.compile(r"retifica|rerratifica|re-ratifica|apostil|aditivo|aditamento", re.I)
_RE_TIT_NAO = re.compile(r"minuta|rascunho|parecer|despacho|of[íi]cio|memorando|e-?mail|solicita|publica[çc]|extrato|"
                         r"check|an[áa]lise|informa[çc]|proposta|atestad|nota\s+fiscal", re.I)
# o "onde se lê" tem de falar do VALOR DO CONTRATO/TERMO — retificação do valor de NF num atestado (SEAPPA
# 020001/000657/2026: "Valor das Notas Fiscais: R$ 371.829,46 ...") não altera contrato
_RE_ONDE_CONTRATO = re.compile(r"valor\s+(?:global|total)|totaliza|termo\s+aditivo|apostil|contratad[ao]|"
                               r"do\s+contrato|reajust", re.I)
_RE_ONDE = re.compile(r"onde\s+(?:se\s+)?l[êe](?:-se)?\s*[:,]?", re.I)
_RE_LEIA = re.compile(r"leia-?\s*se\s*[:,]?", re.I)
_RE_REAJ = re.compile(r"reajust|repactua|IPCA|INCC|IGP-?M|anivers[áa]rio", re.I)
_RE_ERRATA_EDITAL = re.compile(r"\bedital\W{0,5}$", re.I)
_RE_BEM_ESCRITO = re.compile(r"\d{1,3}(?:\.\d{3})*,\d\d|\d+,\d\d")


def _so_faltava_um_algarismo(errado: str, certos: list[str]) -> str | None:
    """«71.443.87,35» → «71.443.387,35»: o certo que, sem um dos algarismos, é o que estava escrito. Número bem escrito não entra."""
    if _RE_BEM_ESCRITO.fullmatch(errado):
        return None
    d = re.sub(r"\D", "", errado)
    return next((c for c in certos if any(n[:i] + n[i + 1:] == d for n in [re.sub(r"\D", "", c)] for i in range(len(n)))), None)


def onde_le_leia_se(texto: str) -> list[dict]:
    """Pares "onde se lê" × "leia-se" cujos valores em R$ diferem. Função pura."""
    out = []
    for m in _RE_ONDE.finditer(texto):
        if not C.no_corpo(texto, m.start()) or _RE_ERRATA_EDITAL.search(texto[max(0, m.start() - 20):m.start()]):
            continue
        ml = _RE_LEIA.search(texto, m.end(), m.end() + 3000)
        if not ml:
            continue
        if not _RE_ONDE_CONTRATO.search(texto[m.end():ml.start()]):
            continue
        fim = _RE_ONDE.search(texto, ml.end(), ml.end() + 3000)
        certos = C._RE_VALOR.findall(texto[ml.end(): fim.start() if fim else ml.end() + 1500])
        antes = [C.num_br(_so_faltava_um_algarismo(v, certos) or v) for v in C._RE_VALOR.findall(texto[m.end():ml.start()])]
        depois = [C.num_br(v) for v in certos]
        antes, depois = [v for v in antes if v], [v for v in depois if v]
        if not antes or not depois or (set(antes) <= set(depois) and max(antes) == max(depois)):
            continue
        out.append({"onde": antes, "leia": depois, "aumenta": max(depois) > max(antes),
                    "reajuste": bool(_RE_REAJ.search(texto[max(0, m.start() - 800): ml.end() + 800])),
                    "trecho": C.trecho(texto, m.start(), min(len(texto), ml.end() + 160), 40)[:500]})
    return out


# 26/12/2026: apostila que FIXA o valor novo sem "onde se lê" nem o valor anterior (Seeduc × Disliv, apostila 33/2023)
_RE_FIXA = re.compile(r"(?:fica(?:m)?\s+(?:retificad|alterad|corrigid)[oa]s?\s+o\s+valor(?!\s+da\s+nota)|"
                      r"visa\s+(?:alterar|retificar|corrigir)\s+o\s+valor\s+do\s+contrato)"
                      r"[^;]{0,300}?\b(?:em|para)\s+R\$\s*([\d.]+,\d{2})", re.I)


def fixa_novo_valor(texto: str) -> list[dict]:
    """Apostila/retificação que declara o valor novo do contrato sem dizer o anterior. Função pura."""
    return [{"valor": C.num_br(m.group(1)), "reajuste": bool(_RE_REAJ.search(texto[max(0, m.start() - 800): m.end() + 800])),
             "trecho": C.trecho(texto, m.start(), m.end(), 40)[:500]}
            for m in _RE_FIXA.finditer(texto) if C.no_corpo(texto, m.start())]


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_termo": 0, "termos_lidos": 0, "retificacoes_de_valor": 0, "novo_valor_sem_anterior": 0,
             "extenso_divergente": 0}
    cob = {"termos_sem_texto": 0, "termos_alheios": 0}
    achados = []
    for tag, p in idx.items():
        docs = [d for d in p["docs"] if _RE_TIT.search(d["titulo"] or "") and not _RE_TIT_NAO.search(d["titulo"] or "")]
        if not docs:
            continue
        funil["com_termo"] += 1
        provas, extra, vistos = [], {"retificacoes": [], "novo_valor": [], "extenso": []}, set()
        for d in docs:
            if d.get("alheio"):
                cob["termos_alheios"] += 1
                continue
            t = C.sem_rodape(C.ler(d))
            if not t.strip():
                cob["termos_sem_texto"] += 1
                continue
            funil["termos_lidos"] += 1
            for r in onde_le_leia_se(t):
                k = ("r", tuple(r["onde"]), tuple(r["leia"]))
                if k in vistos:
                    continue
                vistos.add(k)
                funil["retificacoes_de_valor"] += 1
                extra["retificacoes"].append({"doc": d["i"], **{x: r[x] for x in ("onde", "leia", "aumenta", "reajuste")}})
                provas.append(f"doc {d['i']} ({d['titulo'][:60]}) — \"{r['trecho']}\"")
            for f in fixa_novo_valor(t) if re.search(r"apostil|retifica", t[:1500], re.I) else []:
                k = ("n", f["valor"])
                if k in vistos:
                    continue
                vistos.add(k)
                funil["novo_valor_sem_anterior"] += 1
                extra["novo_valor"].append({"doc": d["i"], "valor": f["valor"], "reajuste": f["reajuste"]})
                provas.append(f"doc {d['i']} ({d['titulo'][:60]}) — \"{f['trecho']}\"")
            for x in C.divergencias_extenso(t):
                if not C.no_corpo(t, x["pos"]):
                    continue
                k = ("e", x["valor"], x["valor_extenso"])
                if k in vistos:
                    continue
                vistos.add(k)
                funil["extenso_divergente"] += 1
                extra["extenso"].append({"doc": d["i"], "valor": x["valor"], "valor_extenso": x["valor_extenso"]})
                provas.append(f"doc {d['i']} ({d['titulo'][:60]}) — \"{x['trecho']}\" [número R$ {moeda(x['valor'])} × "
                              f"extenso R$ {moeda(x['valor_extenso'])}]")
        if not provas:
            continue
        partes = []
        if extra["retificacoes"]:
            partes.append(f"{len(extra['retificacoes'])} retificação(ões) que trocam valor em R$"
                          + (" (alguma cita reajuste — apostila de reajuste é permitida)" if any(r["reajuste"] for r in extra["retificacoes"]) else ""))
        if extra["novo_valor"]:
            partes.append(f"{len(extra['novo_valor'])} termo(s) que fixam novo valor sem dizer o anterior "
                          "(pode ser redução: comparar com o contrato assinado)")
        if extra["extenso"]:
            partes.append(f"{len(extra['extenso'])} valor(es) com número ≠ extenso")
        achados.append(C.achado(
            C.chave_de_tag(tag), "medio", prova="; ".join(provas[:5]),
            porque=("; ".join(partes) + ". Valor de contrato só muda por termo aditivo; erro material corrigido é a "
                    "explicação inocente a afastar com a memória de cálculo e a NL/OB do período."),
            fonte=f"termos/apostilas/retificações do processo ({docs[0]['fonte']})", **extra))
    return C.resultado(ID, funil["com_termo"], cob, achados, funil)
