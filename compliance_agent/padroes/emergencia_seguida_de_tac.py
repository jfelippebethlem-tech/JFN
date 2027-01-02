# -*- coding: utf-8 -*-
"""Contrato emergencial que venceu e a mesma empresa seguiu no mesmo serviço, paga por Termo de Ajuste de Contas.

ORIGEM: `emergencia_prazo.apurar` já calculava isto (`nao_acabou`, 26/12/2026) e nenhuma regra usava: `EMG-ESPEROU` olha antes do contrato, e `EMG-RECONTRATADA` só vê a
segunda dispensa. Caso de prova: Bravo na Fundação Saúde, SEI-080002/004743/3/2024, contrato até 30/11/2025 e onze termos mensais a partir de 02/12/2025.

SINAL: contrato enquadrado como emergência no TCE-RJ; depois do fim da vigência (com os aditivos), termo de ajuste da mesma empresa, na mesma unidade e no mesmo serviço;
nenhum outro contrato dela cobre o mês; e a OB do termo foi paga.
  Segundo braço, `no_diario` (02/01/2027): o contrato emergencial lido no extrato do Diário, para quem não está no SIGA (estatal). Caso de prova: Instituto Vital Brazil ×
  Betel, geradores, SEI-080005/000501/2023: 180 dias em 06/2023, três prorrogações e termo mensal até 11/2026.
  forte = três termos pagos ou mais (a falta de contrato virou rotina); medio = um ou dois, ou existe contrato da empresa que não diz a unidade.
O termo que serve a dois lotes conta uma vez, no lote que venceu por último. Valor = OB paga à empresa nos processos dos termos, nunca o valor publicado.
FORA (por código): termo dentro da vigência ou coberto por contrato que cita a unidade; termo sem OB paga. Processo de uma vez só, sem contrato antes, fica em `pago_por_tac`.
INOCENTES NÃO EXCLUÍDAS: licitação parada por juiz ou tribunal; contrato novo assinado e ainda fora do SIGA; serviço de saúde que não pode parar, o que explica o
pagamento e não a falta de licitação. O TAC indeniza; não cura a omissão em licitar.
Norma: Lei 14.133/2021, art. 75, VIII e §6º (um ano, sem prorrogar nem recontratar; apurar quem deu causa); STF, ADI 6.890; TCE-RJ, proc. 214.260-5/17.
MEDIÇÃO (02/01/2027): 1.430 contratos emergenciais, 59 com termo depois do fim, 51 acesos (30 fortes, 21 médios), R$ 141.351.344,42 pagos por OB em 328 processos de termo.
Nos 30 fortes procurei contrato novo da empresa no PNCP e no SIGA: nenhum dos que abri é da unidade do termo antes de ele acabar. Só 3 processos de termo têm texto
nesta máquina (Conserv, MTB, Supplex): dois dizem «sem cobertura contratual válida»; o da Supplex usa o próprio contrato emergencial como preço de referência.
Braço do Diário (02/01/2027): 770 contratos emergenciais com processo, 36 sem outro contrato que cubra, 25 acesos (21 fortes, 4 médios), R$ 34.585.513,79 por OB em 168 processos;
contrato e termo lidos lado a lado nos fortes: mesma unidade e mesmo serviço, e em vários o primeiro termo começa no dia em que o contrato venceu. 176 com outro contrato: não avaliados.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from functools import lru_cache

from compliance_agent import emergencia_prazo as EP
from compliance_agent import tac_irregularidades as TI
from compliance_agent import tac_pago as TP
from compliance_agent.detectores.emergencia_e_prazo import processo_sei
from compliance_agent.nome_empresa import nome_empresa
from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import emergencia_prorrogada_por_aditivo as PA
from compliance_agent.padroes._comum import con_ro

ID = "emergencia_seguida_de_tac"
ROTINA = 3                      # termos pagos a partir dos quais a falta de contrato deixa de ser transição


def sem_repetir(casos: list[dict]) -> list[dict]:
    """Cada termo fica só no contrato que venceu por último: três lotes da MTB citavam o mesmo termo. Função pura."""
    dono: dict[tuple, tuple] = {}
    for c in casos:
        for t in c["termos"]:
            k = (t["processo"], t["numero"])
            dono[k] = max(dono.get(k, ("", "")), (c["fim"], c["contratacao"]))
    out = [{**c, "termos": [t for t in c["termos"] if dono[(t["processo"], t["numero"])] == (c["fim"], c["contratacao"])]} for c in casos]
    return [c for c in out if c["termos"]]


def termos_pagos(c: dict, obs: dict[str, list[dict]]) -> tuple[list[dict], float]:
    """(termos com OB paga à empresa do contrato, soma paga nos processos deles, cada processo uma vez). Função pura."""
    pagos, por_processo = [], {}
    for t in c["termos"]:
        p = processo_sei(t["processo"])
        v = sum(float(o["valor"] or 0) for o in obs.get(p, []) if re.sub(r"\D", "", str(o["credor"] or "")).startswith(c["cnpj"][:8]))
        if p and v:
            pagos.append({**t, "processo": p})
            por_processo[p] = v
    return sorted(pagos, key=lambda t: t["de"]), round(sum(por_processo.values()), 2)


@lru_cache(maxsize=None)
def _chave_das_partes(partes: str) -> str:
    """As partes do extrato sem acento, espaço nem preposição, na grafia de `nome_empresa`."""
    return re.sub(r"\b(E|DE|DO|DA|DOS|DAS)\b|[^A-Z0-9]", "", TP._maiusculas(re.sub(r"(?<=\w)- (?=\w)", "", partes)))


def no_diario(x: dict, termos: list[dict], contratos: list[dict]) -> tuple[list[dict], date, list[str]] | None:
    """Contrato emergencial `x` do Diário → (termos da mesma empresa, órgão e serviço depois do fim, o fim, outros contratos que podem cobrir), ou None. Função pura."""
    dias = PA._duracao(x)
    if not dias or not PA.emergencial(x):
        return None
    fim = x["assinatura"] + timedelta(days=dias)
    for a in sorted((a for a in contratos if a["termo"] and a["assinatura"] and a["assinatura"] > x["assinatura"] and E.mesmo_contrato(a, x)), key=lambda a: a["assinatura"]):
        fim = max(fim, a["assinatura"]) + timedelta(days=PA._duracao(a) or dias)        # sem duração no extrato, supõe a do contrato
    partes, orgaos, objeto = _chave_das_partes(x["partes"]), E._proprias(x["partes"]), TP._maiusculas(x["campos"].get("OBJETO", ""))
    palavras = TI._palavras(objeto) - EP._FORMULA
    meus = []
    for t in termos:
        if len(t["chave"]) < 6 or t["chave"] not in partes:      # primeiro o nome: são 15 mil termos por contrato
            continue
        o = E._proprias(t["orgao"] or "")
        if not o or not o <= orgaos or len(palavras & TI._palavras(t["objeto"])) < 2:
            continue
        rx, de = TI._rx_unidade(TI._lugar(t["objeto"])), TI._janela(t)[0] if t["periodo"] else t["assinado"]
        if de and de >= fim and (not rx or rx.search(objeto)):
            meus.append({**t, "de": str(de)})
    if not meus:
        return None
    outros = sorted({k["contrato"] for k in contratos if k["contrato"] and k["contrato"] != x["contrato"] and not k["termo"] and k["assinatura"] and k["assinatura"] > x["assinatura"]
                     and meus[0]["chave"] in _chave_das_partes(k["partes"]) and orgaos & E._proprias(k["partes"]) and len(palavras & TI._palavras(k["campos"].get("OBJETO", ""))) >= 2})
    return sorted(meus, key=lambda t: t["de"]), fim, outros


def so_os_limpos(casos: list[tuple]) -> tuple[list[tuple], int]:
    """(casos sem outro contrato que possa cobrir, cada termo num contrato só: o que venceu por último; quantos ficaram de fora). Na Fundação Saúde a
    empresa tem dezenas de contratos e o extrato não diz a unidade: 144 casos só de dúvida em 02/01/2027. Função pura."""
    usados, out, fora = set(), [], 0
    for x, meus, fim, outros in sorted(casos, key=lambda c: c[2], reverse=True):
        if outros:
            fora += 1
            continue
        livres = [t for t in meus if (t["processo"], t["numero"]) not in usados]
        usados |= {(t["processo"], t["numero"]) for t in livres}
        if livres:
            out.append((x, livres, fim))
    return out, fora


def julgar_no_diario(x: dict, meus: list[dict], fim: date, obs: dict[str, list[dict]]) -> dict | None:
    """Só contam os termos com OB paga à empresa; cada processo uma vez. Função pura."""
    pagos = {}
    for t in meus:
        p = processo_sei(t["processo"])
        v = sum(float(o["valor"] or 0) for o in obs.get(p, []) if nome_empresa(o.get("nome_credor") or "") == t["chave"])
        if p and v:
            pagos[p] = (t, v)
    if not pagos or not x["processo"]:
        return None
    valor = round(sum(v for _, v in pagos.values()), 2)
    lista = ", ".join(f"{t['numero']} ({p}, {_br(t['de'])})" for p, (t, _) in list(pagos.items())[:4])
    return {"processo": x["processo"], "grau": "forte" if len(pagos) >= ROTINA else "medio", "sinal": "no_diario", "contrato": x["contrato"], "fato": f"{x['processo']}|{x['contrato']}",
            "empresa": meus[0]["empresa"], "fim_do_contrato": str(fim), "termos_pagos": len(pagos), "termos_publicados": len(meus), "valor_pago_nos_termos": valor, "processos_dos_termos": list(pagos),
            "prova": (f"DOERJ de {x['publicado']:%d/%m/%Y}, contrato emergencial {x['contrato']} ({E.partes_publicas(x['partes'])}), assinado em {x['assinatura']:%d/%m/%Y}; com os aditivos publicados, até "
                      f"{fim:%d/%m/%Y}. Depois disso, {len(meus)} termo(s) de ajuste publicados e {len(pagos)} com OB paga, R$ {C.fmt(valor)}: {lista}" + (", e outros" if len(pagos) > 4 else "")),
            "porque": ("a emergência acabou no papel e seguiu sem contrato nem disputa, com a mesma empresa. Pedir a licitação que deveria ter substituído o contrato e a apuração de quem deu causa "
                       "(Lei 14.133/2021, art. 75, §6º; nas estatais, Lei 13.303/2016, art. 29, §2º). Inocentes não excluídas: licitação parada por decisão de terceiro; contrato novo não publicado. Não prova dano"),
            "fonte": "Diário Oficial (contrato, aditivos e termos) × OB do SIAFE"}


def _br(iso: str) -> str:
    return f"{date.fromisoformat(iso):%d/%m/%Y}"


def julgar(c: dict, obs: dict[str, list[dict]]) -> dict | None:
    """O contrato e as OBs dos termos → achado, ou None sem termo pago. Função pura."""
    pagos, valor = termos_pagos(c, obs)
    if not pagos or len(c["cnpj"]) < 8:
        return None
    duvida = c.get("contratos_a_conferir") or []
    lista = ", ".join(f"{t['numero']} ({t['processo']}, {_br(t['de'])} a {_br(t['ate'])})" for t in pagos[:4])
    return {"processo": processo_sei(c["sei_norm"]) or c["sei_norm"], "grau": "forte" if len(pagos) >= ROTINA and not duvida else "medio",
            "contratacao": c["contratacao"], "fato": c["contratacao"], "empresa": c["empresa"], "fim_do_contrato": c["fim"], "termos_pagos": len(pagos),
            "valor_pago_nos_termos": valor, "processos_dos_termos": [t["processo"] for t in pagos],
            "prova": (f"contratação {c['contratacao']} (SIGA), {c['empresa']}, emergência contratada em {_br(c['contratado'])} e vencida em {_br(c['fim'])}. Depois disso, "
                      f"{len(pagos)} termo(s) de ajuste com OB paga, R$ {C.fmt(valor)}: {lista}" + (", e outros" if len(pagos) > 4 else "")
                      + (f". Conferir se cobrem a unidade: contratos {', '.join(duvida)}" if duvida else "")),
            "porque": ("a emergência acabou no papel e seguiu sem contrato nem disputa, com a mesma empresa. Pedir a licitação que deveria ter substituído o contrato e a apuração de quem "
                       "deu causa (Lei 14.133/2021, art. 75, §6º). Inocentes não excluídas: licitação parada por decisão de terceiro; contrato novo ainda fora do SIGA. Não prova dano"),
            "fonte": "TCE-RJ (enquadramento) × SIGA (vigência) × Diário Oficial (termos) × OB do SIAFE"}


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    con = con_ro()
    try:
        base = EP.apurar(con)
        casos = sem_repetir(base["nao_acabou"])
        ja = {p for c in casos for t in c["termos"] if (p := processo_sei(t["processo"]))}
        contratos = [x for x in E.ultimos(E.publicados(con, PA.CONSULTA)) if x["contrato"] and x["assinatura"]]
        termos = TI.termos(con)
        diario = [(x, *r) for x in contratos if x["processo"] and (r := no_diario(x, termos, contratos)) and not {processo_sei(t["processo"]) for t in r[0]} & ja]
        diario, com_outro = so_os_limpos(diario)
        obs = C.obs_pagas(con, sorted(ja | {p for _, ts, _ in diario for t in ts if (p := processo_sei(t["processo"]))}))
    finally:
        con.close()
    achados = [a for c in casos if (a := julgar(c, obs))] + [a for d in diario if (a := julgar_no_diario(*d, obs))]
    if so is not None:
        alvo = {C.processo(t) for t in so}
        achados = [a for a in achados if a["processo"] in alvo]
    achados.sort(key=lambda a: (a["grau"] != "forte", -a["valor_pago_nos_termos"]))
    achados = achados[: limite or None]
    C.completar_com_ob(achados)
    cob = {"contratos_emergenciais": base["emergenciais"], "com_termo_depois_do_fim": len(base["nao_acabou"]), "no_diario": len(diario), "no_diario_com_outro_contrato": com_outro, "sem_ob_paga": len(casos) - sum(1 for c in casos if julgar(c, obs))}
    return C.resultado(ID, base["emergenciais"], cob, achados, "compliance.db: compras_diretas_tcerj, contratos_siga, doerj_tac, ob_orcamentaria_siafe (_ob_paga)")
