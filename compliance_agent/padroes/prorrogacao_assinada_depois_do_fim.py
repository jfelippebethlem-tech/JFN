# -*- coding: utf-8 -*-
"""Prorrogação assinada quando o período novo já corria: o contrato tinha acabado, e contrato extinto não se prorroga.

ORIGEM: UERJ × Elevator, contrato 43/2024, SEI-260006/020129/2024, R$ 58.212,00 por 30 dias. O termo 01, de 04/10/2024, prorroga desde 10/08/2024; o termo 02, de 13/03/2025, prorroga desde 01/10/2024.
O detector X8 faz a mesma pergunta aos contratos do PNCP; aqui a fonte é o extrato do Diário Oficial do Estado, que o PNCP não cobre.

SINAL: o termo de prorrogação tem assinatura posterior ao início do período que concede.
  forte = 30 dias ou mais; medio = de 10 a 29, ou 30 ou mais com construtora ou contrato de escopo; fraco = o resto.
FORA (por código): termo anterior que ainda cobria o dia da assinatura (sem duração escrita, conta-se um ano: CBMERJ 169/2022); o mesmo termo já assinado antes; republicação que corrige o início; prazo só
de execução; obra; locação de imóvel; convênio, apostila, ratificação.
MEDIÇÃO (02/01/2027), nos 15.063 extratos de termo com assinatura legível: antes, 0. Acendem 20: 3 fortes, 6 médios, 11 fracos. Abertos no Diário os 3 fortes, com o contrato e os outros termos: 3 certos
(dois são do mesmo contrato). A UERJ 19/2024 (Laborpec) tem 57 dias. Na SECID 12/2025 o próprio extrato diz «prorrogação extemporânea», mas é construtora: médio.
INOCENTES NÃO EXCLUÍDAS: data errada no extrato; termo anterior não publicado; contrato de escopo, cuja vigência se estende até a conclusão (Lei 14.133, art. 111).
LIMITE: 20 achados sem número de processo ficam só na cobertura. Os pagamentos correm em outros processos: valor pago INDISPONÍVEL.
Norma: Lei 8.666/1993 art. 57, §2º; Lei 14.133/2021 arts. 107 e 111.
"""
from __future__ import annotations

import re
from datetime import timedelta

from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.contrato_assinado_depois_do_inicio import CONSULTA, inicio

ID = "prorrogacao_assinada_depois_do_fim"
MEDIO_DIAS, FORTE_DIAS, MAX_DIAS = 10, 30, 180
_NAO_PRORROGA = re.compile(r"apostil|ratifica|conv[êe]nio|coopera|est[áa]gio|compromisso|ajuste de contas|ata de registro|cess[ãa]o|permiss|rescis|distrat|comodato|sub-?roga|fomento|colabora", re.I)
_ESCOPO = re.compile(r"\bobras?\b|constru[çc][ãa]o d|\breforma|pavimenta|conten[çc][ãa]o|projetos? (?:b[áa]sico|executivo)", re.I)

_SO_EXECUCAO = re.compile(r"(?:prazo|per[íi]odo) de execu[çc][ãa]o", re.I)
_FORA = re.compile(r"im[óo]vel|8\.?245", re.I)      # a locação se rege pela Lei 8.245/1991
_CONSTRUTORA = re.compile(r"constru|engenharia|\bobras\b|empreendimentos", re.I)


def ler(x: dict) -> dict | None:
    """O extrato do termo com `inicio` (do período novo), `dias` até a assinatura e `trecho`, ou None. Função pura."""
    objeto = x["campos"].get("OBJETO", "")
    if not x["termo"] or not x["contrato"] or not x["assinatura"] or _NAO_PRORROGA.search(x["cabecalho"]) or not re.search("prorrog", x["cabecalho"] + objeto, re.I) or _ESCOPO.search(objeto) or _FORA.search(x["texto"]) or not E.assinatura_plausivel(x):
        return None
    i = inicio(x, ("OBJETO", "PRAZO", "VIGÊNCIA"))
    dito = objeto + " " + (i[1].split(":", 1)[1] if i else "")
    if _SO_EXECUCAO.search(dito) and not re.search("vig[êe]ncia", dito, re.I):
        return None                                    # prazo de execução não extingue o contrato
    if not i or not 1 <= (dias := (x["assinatura"] - i[0]).days) <= MAX_DIAS:
        return None
    return {**x, "inicio": i[0], "dias": dias, "trecho": i[1]}


def coberto(r: dict, termos: list[dict]) -> bool:
    """Outro extrato do mesmo termo (ou de outro com o mesmo início) foi assinado antes, ou a republicação do termo passou o início para o dia da assinatura."""
    for x in termos:
        if x["termo"] and x["ordinal"] and x["ordinal"] == r["ordinal"] and x.get("publicado") and x["publicado"] > r["publicado"] and E.mesmo_contrato(x, r):
            if (i := inicio(x, ("OBJETO", "PRAZO", "VIGÊNCIA"))) and i[0] >= r["assinatura"]:
                return True
        if x is r or not x["termo"] or not x["assinatura"] or x["assinatura"] >= r["assinatura"] or not E.mesmo_contrato(x, r):
            continue
        i = inicio(x, ("OBJETO", "PRAZO", "VIGÊNCIA"))
        n = E.dias(" ".join(x["campos"].get(k, "") for k in ("PRAZO", "VIGÊNCIA", "OBJETO"))) or 365
        if i and i[0] + timedelta(days=n) >= r["assinatura"]:
            return True                                # o período do termo anterior ainda corria
        if x["assinatura"] <= r["inicio"] and (x["ordinal"] and x["ordinal"] == r["ordinal"] or i and abs((i[0] - r["inicio"]).days) <= 3):
            return True
    return False


def julgar(r: dict, outros: list[dict] = ()) -> str:
    """Construtora sem objeto escrito pode ser obra, cuja vigência se estende até a conclusão (14.133, art. 111): não passa de médio."""
    escopo = any(re.search("instala[çc][ãa]o|" + _ESCOPO.pattern, x["campos"].get("OBJETO", ""), re.I) for x in outros if E.mesmo_contrato(x, r))
    if escopo or _CONSTRUTORA.search(r["partes"].replace("- ", "")):
        return "medio" if r["dias"] >= FORTE_DIAS else "fraco"
    return "forte" if r["dias"] >= FORTE_DIAS else "medio" if r["dias"] >= MEDIO_DIAS else "fraco"


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = C.con_ro()
    try:
        todos = [x for x in E.ultimos(E.publicados(con, CONSULTA)) if x["contrato"]]
    finally:
        con.close()
    termos, por_numero = [x for x in todos if x["termo"] and x["assinatura"]], {}
    for x in todos:
        por_numero.setdefault(x["contrato"], []).append(x)
    lidos = [r for x in termos if (r := ler(x)) and not coberto(r, por_numero[r["contrato"]]) and not (so and (not r["processo"] or C.tag_de(r["processo"]) not in so))][:limite]
    cob = {"extratos_de_termo_com_assinatura": len(termos), "sem_processo": sum(not r["processo"] for r in lidos)}
    achados = [{
        "processo": r["processo"], "grau": julgar(r, por_numero[r["contrato"]]), "dias": r["dias"], "contrato": r["contrato"], "fato": f"{r['processo']}|{r['contrato']}|{r['inicio']}",
        "prova": C.mascarar_cpf(f"DOERJ de {r['publicado']:%d/%m/%Y}, {r['cabecalho'][:90]} ({E.partes_publicas(r['partes'])}): assinado em {r['assinatura']:%d/%m/%Y}, para período que começou em {r['inicio']:%d/%m/%Y}; «{r['trecho'][:320]}»"),
        "porque": (f"o período novo já corria havia {r['dias']} dias quando o termo foi assinado: o contrato tinha acabado, e contrato extinto não se prorroga. O serviço desse intervalo ficou sem cobertura. Inocentes não excluídas: "
                   "data errada no extrato; termo anterior, não achado, que cobria o intervalo; contrato de escopo, cuja vigência se estende até a conclusão (Lei 14.133, art. 111). Pedir o contrato, os termos anteriores e o parecer jurídico"),
        "fonte": "extrato do termo aditivo no Diário Oficial × OB do SIAFE"} for r in lidos if r["processo"]]
    C.completar_com_ob(achados)
    return C.resultado(ID, len(termos), cob, achados, "publicacoes_doerj × SIAFE")
