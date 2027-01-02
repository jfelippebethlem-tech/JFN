# -*- coding: utf-8 -*-
"""Contrato de emergência prorrogado por aditivo até passar do teto da lei.

ORIGEM: Instituto Vital Brazil × Betel do Brasil, contrato 4/2023, SEI-080005/000501/2023, geradores. Dispensa de 180 dias assinada em 05/06/2023 por R$ 1.086.000,00 e três prorrogações de R$ 543.000,00
(04/12/2023, 01/03/2024 e 03/06/2024): pelo menos 454 dias. OB pagas no processo: R$ 1.894.550,00. `emergencia_prazo` acha a emergência recontratada em outro contrato; aqui é o mesmo, esticado.

SINAL: o extrato do contrato o diz emergencial, no objeto ou no fundamento (art. 24, IV; art. 75, VIII; art. 29, XV), e as prorrogações publicadas o levam além do teto: 180 dias na Lei 8.666 e na Lei das
Estatais, 365 na Lei 14.133. A conta é piso: termo sem duração escrita só vale até a sua assinatura.
  forte = 30 dias ou mais além do teto; medio = obra, ou menos de 30 dias.
FORA (por código): contratação com licitação ou adesão; «manutenção preventiva e emergencial», que é o atendimento; prorrogação dentro do teto; aditivo de outro contrato com o mesmo número (o número se
repete em cada órgão: na primeira versão 6 achados eram isso); contrato já nascido acima do teto.
MEDIÇÃO (02/01/2027), nos 832 contratos emergenciais com extrato legível: antes, 0. Acendem 6: 2 fortes e 4 médios (obras do DER). Abertos no Diário os 6, contrato e aditivos: 6 certos.
INOCENTES NÃO EXCLUÍDAS: fato superveniente e excepcional que impediu a conclusão; obra suspensa com o prazo devolvido; licitação parada por decisão de terceiro.
LIMITE: 138 extratos sem lei ou sem prazo escrito não entram na conta. Nas obras do DER os pagamentos correm em outros processos: valor pago INDISPONÍVEL.
Norma: Lei 8.666/1993 art. 24, IV; Lei 13.303/2016 art. 29, XV; Lei 14.133/2021 art. 75, VIII.
"""
from __future__ import annotations

import re
from datetime import timedelta

from compliance_agent.fracionamento_emergencia import _RE_ENQ_EMERGENCIA
from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.contrato_assinado_depois_do_inicio import CONSULTA

ID = "emergencia_prorrogada_por_aditivo"
FOLGA = 10                         # diferença de contagem entre meses e dias
_OBJETO = re.compile(r"(?:contrata[çc][ãa]o|obras?|loca[çc][ãa]o|aquisi[çc][ãa]o|dispensa)(?: (?:em|de) (?:car[áa]ter|regime))? emergencia\w*", re.I)
_LICITOU = re.compile(r"preg[ãa]o|concorr[êe]ncia|tomada de pre|ades[ãa]o|ata de registro|\bP\.?E\.? ?(?:SRP|n|\d)", re.I)
_ESTATAL = re.compile(r"vital bra[sz]il|\bIVB\b|\bEMOP\b|CEDAE|CEASA|RIOTRILHOS|\bCENTRAL\b|CODIN|PESAGRO|EMATER|PRODERJ S|IMPRENSA OFICIAL", re.I)
_OBRA = re.compile(r"\bobras?\b|conten[çc][ãa]o|constru[çc][ãa]o d|\breforma", re.I)


def teto(x: dict) -> int | None:
    """180 dias na Lei 8.666 (art. 24, IV) e na Lei das Estatais (art. 29, XV); 365 na 14.133 (art. 75, VIII). Sem lei escrita, None."""
    if _ESTATAL.search(x["partes"]) or re.search(r"13\.?303|8\.?666", x["texto"]):
        return 180
    return 365 if re.search(r"14\.?133", x["texto"]) else None


def emergencial(x: dict) -> bool:
    """Extrato de contrato (não de termo) que se diz emergencial no objeto ou no fundamento, e sem licitação."""
    return bool(not x["termo"] and x["contrato"] and x["assinatura"] and not _LICITOU.search(x["texto"]) and (_OBJETO.search(x["campos"].get("OBJETO", "")) or _RE_ENQ_EMERGENCIA.search(x["campos"].get("FUNDAMENTO", ""))))


def _duracao(x: dict) -> int | None:
    return next((n for k in ("PRAZO", "VIGÊNCIA", "OBJETO") if (n := E.dias(x["campos"].get(k)))), None)


def ler(x: dict, outros: list[dict]) -> dict | None:
    """O contrato emergencial `x` com `termos` de prorrogação, `fim`, `total` de dias, `teto` e `excesso`, ou None. Função pura."""
    if not emergencial(x):
        return None
    limite, prazo = teto(x), _duracao(x)
    if not limite or not prazo or prazo > limite + FOLGA:
        return None
    termos, fim = {}, x["assinatura"] + timedelta(days=prazo)
    for t in sorted((t for t in outros if t["termo"] and t["assinatura"] and t["assinatura"] > x["assinatura"] and E.mesmo_contrato(t, x)), key=lambda t: t["assinatura"]):
        if re.search("prorrog", t["cabecalho"] + t["campos"].get("OBJETO", ""), re.I) and not re.search("apostil|rescis", t["cabecalho"], re.I):
            termos[t["assinatura"]] = t
    for t in termos.values():
        fim = max(fim, t["assinatura"]) + timedelta(days=_duracao(t) or 0)
    total = (fim - x["assinatura"]).days
    if not termos or total <= limite + FOLGA:
        return None
    return {**x, "processo": x["processo"] or next((t["processo"] for t in termos.values() if t["processo"]), None), "termos": list(termos.values()), "fim": fim, "total": total, "teto": limite, "excesso": total - limite}


def julgar(r: dict) -> str:
    """Obra emergencial pode depender de chuva, acesso e desapropriação: não passa de médio."""
    return "medio" if _OBRA.search(r["campos"].get("OBJETO", "")) or r["excesso"] < 30 else "forte"


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = C.con_ro()
    try:
        todos = [x for x in E.ultimos(E.publicados(con, CONSULTA)) if x["contrato"]]
    finally:
        con.close()
    por_numero, lidos, emergenciais, sem_prazo = {}, [], 0, 0
    for x in todos:
        por_numero.setdefault(x["contrato"], []).append(x)
    for x in todos:
        if emergencial(x):
            emergenciais, sem_prazo = emergenciais + 1, sem_prazo + (not teto(x) or not _duracao(x))
            if (r := ler(x, por_numero[x["contrato"]])) and not (so and (not r["processo"] or C.tag_de(r["processo"]) not in so)):
                lidos.append(r)
    lidos = lidos[:limite]
    achados = [{
        "processo": r["processo"], "grau": julgar(r), "dias": r["total"], "contrato": r["contrato"], "fato": f"{r['processo']}|{r['contrato']}",
        "prova": C.mascarar_cpf(f"DOERJ de {r['publicado']:%d/%m/%Y}, contrato {r['contrato']} ({E.partes_publicas(r['partes'])}): assinado em {r['assinatura']:%d/%m/%Y} por {_duracao(r)} dias; «OBJETO: {r['campos'].get('OBJETO', '')[:170]}». Prorrogações: "
                                + "; ".join(f"{t['cabecalho'][:45].strip()}, assinada em {t['assinatura']:%d/%m/%Y} (DOERJ de {t['publicado']:%d/%m/%Y}), {f'{n} dias' if (n := _duracao(t)) else 'sem duração no extrato'}" for t in r["termos"])),
        "porque": (f"o contrato nasceu de dispensa por emergência, que a lei não deixa prorrogar, e os aditivos o levaram a pelo menos {r['total']} dias, {r['excesso']} além do teto de {r['teto']}. Inocentes não excluídas: "
                   "fato superveniente e excepcional que impediu a conclusão, que o TCU aceita em casos restritos; obra suspensa com prazo devolvido; licitação parada por decisão de terceiro. Pedir a justificativa de cada aditivo, o parecer jurídico e o andamento da licitação"),
        "fonte": "extratos do contrato e dos aditivos no Diário Oficial × OB do SIAFE"} for r in lidos if r["processo"]]
    C.completar_com_ob(achados)
    return C.resultado(ID, emergenciais, {"contratos_emergenciais": emergenciais, "sem_lei_ou_prazo_escrito": sem_prazo, "sem_processo": sum(not r["processo"] for r in lidos)}, achados, "publicacoes_doerj × SIAFE")
