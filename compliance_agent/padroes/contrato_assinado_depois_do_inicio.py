# -*- coding: utf-8 -*-
"""Contrato assinado depois de o prazo começar: o serviço correu sem contrato e o instrumento veio regularizar.

ORIGEM: CEDAE × CTIS, contrato 146/2022, SEI-150001/018651/2022, R$ 2.760.780,00 contratados. O extrato do DOERJ de 19/12/2022 diz que o prazo conta de 20/08/2022, «antes da assinatura do
contrato em virtude da situação de emergência»; a assinatura é de 13/12/2022, 115 dias depois. A doutrina chama de contrato verbal o que corre antes da assinatura, e a lei o dá por nulo.

SINAL: no extrato do contrato, a data em que o prazo começa vem 10 dias ou mais antes da data de assinatura.
  forte = 30 dias ou mais, com OB paga à mesma empresa no processo entre o início e a assinatura, ou com o extrato dizendo que a execução veio antes; medio = 30 dias ou mais sem essa prova, ou
  concessionária; fraco = menos de 30 dias sem OB.
FORA (por código): termo aditivo e instrumento que não é contrato; assinatura posterior à publicação ou mais de seis meses antes dela; mesmo dia e mês de outro ano (SEDSODH 20/2026: ano digitado errado);
início condicionado à publicação; data só da execução ou do reajuste; extrato depois republicado com a correção; contratado sem tipo de empresa.
MEDIÇÃO (02/01/2027), nos 19.245 extratos de contrato com assinatura legível: antes, 0. Acendem 12: 1 forte, 9 médios, 2 fracos. Lidos os 12 no extrato do Diário: as datas são as escritas.
O forte foi aberto inteiro e está certo. A UERJ 133/2026 (refeições, R$ 6.498.488,64, 120 dias) fica em médio por falta de OB no processo.
INOCENTES NÃO EXCLUÍDAS: data errada no extrato; início só nominal, sem serviço antes da assinatura (DEGASE 3/2026: a única OB é posterior); locação de imóvel; curso em andamento.
LIMITE: depende do que o extrato escreve; 3 achados sem número de processo ficam só na cobertura. A CEDAE não está no SIAFE: o valor pago é INDISPONÍVEL.
Norma: Lei 8.666/1993 arts. 60, parágrafo único, e 62; Lei 14.133/2021 arts. 91, 94 e 95, §2º.
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import _pagamento_comum as C

ID = "contrato_assinado_depois_do_inicio"
MIN_DIAS, MEDIO_DIAS, MAX_DIAS = 10, 30, 1500
_DATA = r"(\d{1,2}/\d{1,2}/\d{4}|\d{1,2}[º°o]?\s+de\s+[A-Za-zç]+\s+de\s+\d{4})"
_INICIO = re.compile(r"(?:a contar|contad[oa]s?|a partir|com in[íi]cio|retroagi\w*[^.;]{0,40}?|retroativ\w+[^.;]{0,20}?)\s*,?\s*(?:(?:a partir|a contar|d[eoa]|em|[aà]|ao|dia|data)\s+){0,5}" + _DATA, re.I)
_FAIXA = re.compile(r"^\W{0,3}(?:de\s+)?" + _DATA + r"\s+(?:a|at[ée]|à)\s+" + _DATA, re.I)
_NAO_E_CONTRATO = re.compile(r"aditivo|aditamento|apostil|ratifica|conv[êe]nio|coopera|est[áa]gio|compromisso|ajuste de contas|ata de registro|cess[ãa]o|permiss|rescis|distrat|comodato|sub-?roga|fomento|colabora", re.I)
_OBJETO_FORA = re.compile(r"apostil|termo aditivo|aditamento|rerratifica|altera[çc][ãa]o (?:do|d[ao]s?|quantitativa)|acr[ée]scimo|prorroga", re.I)
_CONDICAO = re.compile(r"posterior|data d[ae] (?:sua )?publica|in[íi]cio da execu[çc][ãa]o|iniciando-se|suspens", re.I)
_REAJUSTE = re.compile(r"reajust|repactua|efeitos financeiros", re.I)
CONSULTA = 'contrato AND (contar OR partir OR contado OR contados OR inicio OR retroagindo OR retroativo OR retroativos OR vigencia OR emergencial OR prorrogar OR prorrogacao)'      # o rótulo «assinatura» sai com letras espaçadas: não serve de busca
_COMUNS = {"ltda", "eireli", "empresa", "servicos", "comercio", "estado", "janeiro", "secretaria", "fundacao", "instituto", "brasil", "consorcio", "construcoes", "engenharia", "consultoria", "solucoes", "industria"}
_CONFESSA = re.compile(r"antes da (?:sua )?assinatura|retroa", re.I)
CONCESSIONARIA = re.compile(r"\bCEG\b|\bLIGHT\b|\bENEL\b|\bAMPLA\b|CEDAE|[ÁA]GUAS D|ENERGISA|CORREIOS|NATURGY", re.I)


def _do_prazo(s: str):
    """A primeira data de início que não seja só do prazo de execução."""
    fim = 0
    for m in _INICIO.finditer(s):
        antes, fim = s[fim:m.start()], m.end()
        if re.search("vig[êe]ncia", antes, re.I) or not re.search("execu[çc][ãa]o", antes, re.I):
            return m
    return None


def inicio(x: dict, campos: tuple[str, ...] = ("PRAZO", "VIGÊNCIA", "ASSINATURA")) -> tuple[date, str] | None:
    """(início declarado, trecho). Cláusula «desde que posterior à publicação», outra data para a execução e efeito só de reajuste não são retroação."""
    for campo in campos:
        s = x["campos"].get(campo, "")
        m = _do_prazo(s) or (_FAIXA.search(s) if campo in ("PRAZO", "VIGÊNCIA") else None)
        if m:
            d = E.data(m[1])
            return (d, f"{campo}: {s[max(0, m.start() - 150):m.end() + 90]}") if d and not _CONDICAO.search(s) and not _REAJUSTE.search(s[max(0, m.start() - 300):m.start()]) else None
    return None


def ler(x: dict) -> dict | None:
    """O extrato com `inicio`, `dias` (da data de início à assinatura) e `trecho`, ou None. Função pura."""
    if x["termo"] or not x["contrato"] or not x["assinatura"] or not E.assinatura_plausivel(x) or not E.e_empresa(x["partes"]) or _NAO_E_CONTRATO.search(x["cabecalho"]) or _OBJETO_FORA.search(x["campos"].get("OBJETO", "")[:200]):
        return None
    i = inicio(x)
    if not i or not MIN_DIAS <= (dias := (x["assinatura"] - i[0]).days) <= MAX_DIAS or (i[0].day, i[0].month) == (x["assinatura"].day, x["assinatura"].month):
        return None                                    # mesmo dia e mês de outro ano: ano digitado errado
    return {**x, "inicio": i[0], "dias": dias, "trecho": i[1]}


def julgar(r: dict, obs: list[dict]) -> tuple[str, list[dict]]:
    """(grau, OBs pagas entre o início e a assinatura). Função pura."""
    antes = [o for o in obs if r["inicio"] <= o["dia"] < r["assinatura"]]
    if r["dias"] < MEDIO_DIAS and not antes:
        return "fraco", antes
    return ("forte" if (antes or _CONFESSA.search(r["trecho"])) and not CONCESSIONARIA.search(r["partes"]) else "medio"), antes


def _mesma_empresa(credor: str | None, partes: str) -> bool:
    """Alguma palavra distintiva do credor da OB está nas partes do extrato."""
    alvo = re.sub(r"\W", "", C.norm(partes))
    return any(p in alvo for p in re.findall(r"[a-z0-9]{4,}", C.norm(credor or "")) if p not in _COMUNS)


def _obs(con, lidos: list[dict]) -> dict[str, list[dict]]:
    brutas = C.obs_pagas(con, [r["processo"] for r in lidos if r["processo"]])
    return {p: [{"numero": o["numero_ob"], "dia": d, "valor": float(o["valor"] or 0), "credor": o["nome_credor"]} for o in os if (d := C.data_br(o["data_emissao"]))] for p, os in brutas.items()}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = C.con_ro()
    try:
        cob, lidos = {"extratos_de_contrato_com_assinatura": 0, "sem_processo": 0}, []
        for x in E.ultimos(E.publicados(con, CONSULTA)):
            cob["extratos_de_contrato_com_assinatura"] += bool(not x["termo"] and x["contrato"] and x["assinatura"])
            if (r := ler(x)) and not (so and (not r["processo"] or C.tag_de(r["processo"]) not in so)):
                lidos.append(r)
        lidos = lidos[:limite]
        cob["sem_processo"] = sum(not r["processo"] for r in lidos)
        lidos = [r for r in lidos if r["processo"]]
        obs = _obs(con, lidos)
    finally:
        con.close()
    achados = []
    for r in lidos:
        grau, antes = julgar(r, [o for o in obs.get(r["processo"], []) if _mesma_empresa(o["credor"], r["partes"])])
        pago = f"; {len(antes)} OB antes da assinatura, R$ {C.fmt(sum(o['valor'] for o in antes))} ({', '.join(o['numero'] for o in antes[:4])})" if antes else "; nenhuma OB anterior à assinatura achada neste processo (INDISPONÍVEL, não zero)"
        achados.append({
            "processo": r["processo"], "grau": grau, "dias": r["dias"], "contrato": r["contrato"], "fato": f"{r['processo']}|{r['contrato']}",
            "prova": C.mascarar_cpf(f"DOERJ de {r['publicado']:%d/%m/%Y}, contrato {r['contrato']} ({E.partes_publicas(r['partes'])}): assinado em {r['assinatura']:%d/%m/%Y}, com prazo desde {r['inicio']:%d/%m/%Y}; «{r['trecho'][:260]}»{pago}"),
            "porque": (f"o prazo começou {r['dias']} dias antes de existir contrato assinado: nesse intervalo o serviço só podia correr sem cobertura, e o instrumento veio regularizar. Inocentes não excluídas: data errada no extrato; "
                       "início só nominal, sem serviço antes da assinatura; contrato de adesão de concessionária; curso ou evento já em andamento. Pedir o contrato assinado, o parecer jurídico e o primeiro atesto"),
            "fonte": "extrato do contrato no Diário Oficial × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob["extratos_de_contrato_com_assinatura"], cob, achados, "publicacoes_doerj × SIAFE")
