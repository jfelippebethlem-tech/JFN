# -*- coding: utf-8 -*-
"""Contrato com prazo de entrega de um mês ou mais, pago inteiro em até 15 dias da assinatura.

ORIGEM: mapa da perícia por tipo (02/01/2027). Instituto Vital Brazil × MDL Souza, contrato 021/2022: linhas de blíster por R$ 70.480.000,00, três meses de prazo, assinado em 09/09/2022
e pago em 15/09/2022 (2022OB01472 e 2022OB01473). Outros já conhecidos que a regra acha: livros da Educação (R$ 80 milhões no dia seguinte) e bicicletas elétricas (R$ 2.882.500,00 em 10 dias).

SINAL: extrato do Diário Oficial (contrato, não termo) de R$ 300 mil ou mais, com prazo de 30 dias ou mais; até três OBs da mesma unidade à empresa, entre a assinatura e 15 dias depois,
somam de 80% a 105% do contrato; e a OB se liga ao contrato: mesmo processo, mesmo valor (0,5%) ou OB sem processo escrito de R$ 1 milhão ou mais.
  forte = em até 7 dias e R$ 1 milhão ou mais, com mesmo processo ou mesmo valor; medio = o resto.
FORA (por código): patrocínio, evento, curso, passagem, cartão e assinatura digital, que se pagam antes ou na data; empresa paga pela unidade em muitas ordens (serviço contínuo).
INOCENTES NÃO EXCLUÍDAS: bem de pronta entrega recebido nos dias seguintes; contrato assinado depois da entrega; pagamento antecipado previsto no edital, com garantia.
Norma: Lei 4.320/1964, arts. 62 e 63, §2º, III; Lei 14.133/2021, art. 145 (pagamento antecipado é exceção, com garantia); Lei 13.303/2016, art. 31.
"""
from __future__ import annotations

import re
from collections import defaultdict

from compliance_agent.nome_empresa import nome_empresa
from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.emergencia_seguida_de_tac import _chave_das_partes, processo_sei

ID = "pago_inteiro_logo_apos_assinar"
PISO, GRANDE = 300_000.0, 1_000_000.0
JANELA, CURTO, PRAZO_MIN, MAX_OBS = 15, 7, 30, 3
CONSULTA = "contrato AND (prazo OR meses OR dias)"
_ANTES_POR_NATUREZA = re.compile(r"patroc|evento|feira|curso|passage|cart[ãõ]|congresso|inscri|festiv|show|assinatura d[ae] (?:plataforma|jornal|revista|base)|licen[çc]a|subscri", re.I)


def prazo(x: dict) -> int | None:
    return next((n for k in ("PRAZO", "VIGÊNCIA") if (n := E.dias(x["campos"].get(k)))), None)


def julgar(x: dict, obs: list[dict]) -> dict | None:
    """Extrato `x` e as OBs pagas à empresa ({dia, valor, ug, processo, ob}) → {grau, dias, pago, obs, laco} ou None. Função pura."""
    if x["termo"] or not x["contrato"] or not x["assinatura"] or (x["valor"] or 0) < PISO or (prazo(x) or 0) < PRAZO_MIN or _ANTES_POR_NATUREZA.search(x["campos"].get("OBJETO", "")):
        return None
    perto = [o for o in obs if 0 <= (o["dia"] - x["assinatura"]).days <= JANELA]
    for ug in sorted({o["ug"] for o in perto}):
        da = [o for o in perto if o["ug"] == ug]
        ligadas = [o for o in da if x["processo"] and processo_sei(o["processo"]) == x["processo"]] or da
        pago = round(sum(o["valor"] for o in ligadas), 2)
        if len(ligadas) > MAX_OBS or not 0.8 <= pago / x["valor"] <= 1.05:
            continue
        mesmo = ligadas is not da
        exato = abs(pago / x["valor"] - 1) <= 0.005
        if not (mesmo or exato or pago >= GRANDE and all(not o["processo"] for o in ligadas)):
            continue
        dias = (max(o["dia"] for o in ligadas) - x["assinatura"]).days
        return {"grau": "forte" if dias <= CURTO and pago >= GRANDE and (mesmo or exato) else "medio", "dias": dias, "pago": pago, "obs": ligadas, "laco": "mesmo processo" if mesmo else "mesmo valor" if exato else "OB sem processo escrito"}
    return None


def _pagas(con) -> dict[str, list[dict]]:
    """{nome da empresa: OBs pagas}."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    out = defaultdict(list)
    for nome, cred, d, v, ug, p, ob in con.execute(f"SELECT nome_credor, credor, data_emissao, valor, ug_emitente, processo, numero_ob FROM ob_orcamentaria_siafe WHERE {_ob_paga(con)} AND valor >= ?", (PISO * 0.8 / MAX_OBS,)):
        if len(re.sub(r"\D", "", cred or "")) == 14 and (dia := C.data_br(d)) and len(k := nome_empresa(nome)) >= 8:
            out[k].append({"dia": dia, "valor": float(v), "ug": ug, "processo": p or "", "ob": ob})
    return out


def empresa_do_extrato(partes: str, por_inicio: dict[str, list[str]]) -> str | None:
    """O nome mais comprido, entre os credores, que aparece nas partes do extrato. Função pura."""
    s = _chave_das_partes(partes)
    return max((k for i in range(len(s) - 7) for k in por_inicio.get(s[i:i + 8], ()) if s.startswith(k, i)), key=len, default=None)


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = C.con_ro()
    try:
        contratos = [x for x in E.ultimos(E.publicados(con, CONSULTA)) if x["contrato"] and not x["termo"] and x["assinatura"] and (x["valor"] or 0) >= PISO]
        pagas = _pagas(con)
    finally:
        con.close()
    por_inicio = defaultdict(list)
    for k in pagas:
        por_inicio[k[:8]].append(k)
    achados, sem_credor, sem_processo = [], 0, 0
    for x in contratos[:limite]:
        k = empresa_do_extrato(x["partes"], por_inicio)
        sem_credor += not k
        if not k or not (r := julgar(x, pagas[k])):
            continue
        p = x["processo"] or next((processo_sei(o["processo"]) for o in r["obs"] if o["processo"]), None)
        if not p:
            sem_processo += 1
            continue
        if so and C.tag_de(p) not in so:
            continue
        achados.append({
            "processo": p, "grau": r["grau"], "contrato": x["contrato"], "fato": f"{p}|{x['contrato']}", "valor_do_contrato": x["valor"], "pago_total": r["pago"], "dias_ate_pagar": r["dias"], "ug": r["obs"][0]["ug"],
            "prova": C.mascarar_cpf(f"DOERJ de {x['publicado']:%d/%m/%Y}, contrato {x['contrato']} ({E.partes_publicas(x['partes'])}): assinado em {x['assinatura']:%d/%m/%Y}, prazo de {prazo(x)} dias, R$ {C.fmt(x['valor'])}; "
                                    f"«OBJETO: {x['campos'].get('OBJETO', '')[:160]}». Pago em até {r['dias']} dia(s), R$ {C.fmt(r['pago'])}: " + "; ".join(f"{o['ob']} de {o['dia']:%d/%m/%Y}, R$ {C.fmt(o['valor'])}" for o in r["obs"]) + f" ({r['laco']})"),
            "porque": ("o pagamento depende da entrega provada, e o contrato dava um mês ou mais para entregar. Pedir a nota fiscal, o termo de recebimento com data, a garantia se houve antecipação e a pesquisa de preço. "
                       "Inocentes não excluídas: bem de pronta entrega; contrato assinado depois da entrega; antecipação prevista no edital, com garantia. Não prova que o bem deixou de ser entregue"),
            "fonte": "extrato do contrato no Diário Oficial × OB do SIAFE"})
    achados.sort(key=lambda a: (a["grau"] != "forte", -a["pago_total"]))
    return C.resultado(ID, len(contratos), {"contratos_lidos": len(contratos), "empresa_sem_ob_no_siafe": sem_credor, "sem_processo": sem_processo}, achados, "publicacoes_doerj × SIAFE")
