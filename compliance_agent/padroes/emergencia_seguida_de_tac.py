# -*- coding: utf-8 -*-
"""Contrato emergencial que venceu e a mesma empresa seguiu no mesmo serviço, paga por Termo de Ajuste de Contas.

ORIGEM: `emergencia_prazo.apurar` já calculava isto (`nao_acabou`, 26/12/2026) e nenhuma regra usava: `EMG-ESPEROU` olha antes do contrato, e `EMG-RECONTRATADA` só vê a
segunda dispensa. Caso de prova: Bravo na Fundação Saúde, SEI-080002/004743/3/2024, contrato até 30/11/2025 e onze termos mensais a partir de 02/12/2025.

SINAL: contrato enquadrado como emergência no TCE-RJ; depois do fim da vigência (com os aditivos), termo de ajuste da mesma empresa, na mesma unidade e no mesmo serviço;
nenhum outro contrato dela cobre o mês; e a OB do termo foi paga.
  forte = três termos pagos ou mais (a falta de contrato virou rotina); medio = um ou dois, ou existe contrato da empresa que não diz a unidade.
O termo que serve a dois lotes conta uma vez, no lote que venceu por último. Valor = OB paga à empresa nos processos dos termos, nunca o valor publicado.
FORA (por código): termo dentro da vigência ou coberto por contrato que cita a unidade; termo sem OB paga. Processo de uma vez só, sem contrato antes, fica em `pago_por_tac`.
INOCENTES NÃO EXCLUÍDAS: licitação parada por juiz ou tribunal; contrato novo assinado e ainda fora do SIGA; serviço de saúde que não pode parar, o que explica o
pagamento e não a falta de licitação. O TAC indeniza; não cura a omissão em licitar.
Norma: Lei 14.133/2021, art. 75, VIII e §6º (um ano, sem prorrogar nem recontratar; apurar quem deu causa); STF, ADI 6.890; TCE-RJ, proc. 214.260-5/17.
MEDIÇÃO (02/01/2027): 1.430 contratos emergenciais, 59 com termo depois do fim, 51 acesos (30 fortes, 21 médios), R$ 141.351.344,42 pagos por OB em 328 processos de termo.
Nos 30 fortes procurei contrato novo da empresa no PNCP e no SIGA: nenhum dos que abri é da unidade do termo antes de ele acabar. Só 3 processos de termo têm texto
nesta máquina (Conserv, MTB, Supplex): dois dizem «sem cobertura contratual válida»; o da Supplex usa o próprio contrato emergencial como preço de referência.
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent import emergencia_prazo as EP
from compliance_agent.detectores.emergencia_e_prazo import processo_sei
from compliance_agent.padroes import _pagamento_comum as C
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
        obs = C.obs_pagas(con, sorted({p for c in casos for t in c["termos"] if (p := processo_sei(t["processo"]))}))
    finally:
        con.close()
    achados = [a for c in casos if (a := julgar(c, obs))]
    if so is not None:
        alvo = {C.processo(t) for t in so}
        achados = [a for a in achados if a["processo"] in alvo]
    achados.sort(key=lambda a: (a["grau"] != "forte", -a["valor_pago_nos_termos"]))
    achados = achados[: limite or None]
    C.completar_com_ob(achados)
    cob = {"contratos_emergenciais": base["emergenciais"], "com_termo_depois_do_fim": len(base["nao_acabou"]), "sem_ob_paga": len(casos) - sum(1 for c in casos if julgar(c, obs))}
    return C.resultado(ID, base["emergenciais"], cob, achados, "compliance.db: compras_diretas_tcerj, contratos_siga, doerj_tac, ob_orcamentaria_siafe (_ob_paga)")
