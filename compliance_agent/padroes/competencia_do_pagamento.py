# -*- coding: utf-8 -*-
"""Competência × pagamento: o mesmo mês pago duas vezes, e serviço de um ano pago no orçamento de outro.

ORIGEM: pedido nº 45 do dono (temas do FlexVision, 27/12/2026). O que já existia e por que não bastava: `duplicidade_competencia` só roda por par
credor × unidade na perícia e não lê o histórico da OB; `pagamento_competencia_futura` só vê a OB emitida antes do mês que quita.

SINAIS (a competência é a do SIAFE; o histórico da OB, do espelho TFE, é lido só como texto)
  · `mes_pago_duas_vezes`: duas OB pagas ao mesmo credor, pela mesma unidade, no mesmo valor e na mesma competência, com notas de
    liquidação diferentes e 8 dias ou mais entre elas.
    `medio` quando os dois históricos citam a MESMA nota fiscal e a série não tem mês sem pagamento; `fraco` quando a nota é a mesma
    mas falta mês na série — se o valor é avulso, o mês vizinho — (o texto pode ter sido copiado do mês anterior). Sem a nota nos dois textos não há achado, só contagem.
  · `ano_anterior_sem_dea`: serviço de um exercício pago com empenho de exercício seguinte, fora do elemento 92 (despesa de exercícios anteriores).
    `medio` quando o histórico confirma o mês do serviço; `fraco` quando ele não diz, em dezembro e em reajuste, repactuação ou restituição de glosa.

A RAZÃO (ordem do dono, 02/01/2027: «Dois pagamentos no mesmo mês tem que saber no processo as razões disso»): todo par é levado aos autos, e
ali se lê o que instruiu cada liquidação. Mês, nota ou parcela diferente nos autos: explicado, fora. A mesma nota nas duas: `medio`, mesmo com
histórico mudo. Sem os papéis: «razão INDISPONÍVEL», com o que falta, e o processo vai em `capturar` para ser buscado no SEI.

FORA, por código: nota que o histórico diz dividida em partes; histórico que dá notas, meses, parcelas ou unidades diferentes; três OB iguais ou mais (unidades e lotes); OB do mesmo dia, da mesma
liquidação ou de liquidações vizinhas; órgão público, tributo, concessionária e seguro; repasse do piso da enfermagem; OB com guia de devolução ou reemitida.
EXPLICAÇÕES INOCENTES que ficam: histórico copiado do mês anterior; competência digitada errada; duas parcelas iguais da mesma nota; dois
contratos iguais na unidade. Só a nota fiscal nos autos fecha. Norma: Lei 4.320/1964, arts. 35, 37, 60, 62 e 63; Lei 14.133/2021, art. 141.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from functools import lru_cache

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import _razao_segundo_pagamento as RZ

ID = "competencia_do_pagamento"
MIN_VALOR = 10_000.0
MIN_DIAS = 8

_COMP = re.compile(r"(\d{2})/(\d{4})")
_MES_NUM = re.compile(r"(?<![\d/])(0?[1-9]|1[0-2])\s?[/.]\s?(20\d{2})(?!\d)")
_MES_NOME = re.compile(C.MES + r"\s*(?:/|-|de)?\s*(?:de\s*)?(20\d{2}|\d{2})(?!\d)", re.I)
_NOTA = re.compile(r"\b(?:NFS?-?[Ee]?S?|NOTAS? FISCA(?:L|IS)|DOCUMENTO ?\(S\)|DANFE)(?:[ :.\-]|N[º°o.]*(?=[\s\d])|[º°])*"
                   r"((?:\d{1,9}(?![\d/]|NE|NL|OB|PD)(?:-E\b)?(?:\s*\([^)]{0,40}\))?(?:\s*(?:,|;|/|\be\b|\bE\b)\s*)?)+)", re.I)
_CONTRATO = re.compile(r"(?:CONTRATO|CTT|TERMO(?: DE)?(?: \w+)?|CREDENCIAMENTO|ATA|PREG[AÃ]O|EDITAL)\s*(?:N[º°o.]*\s*)?\d{1,4}/\d{2,4}", re.I)   # «06/2025» de contrato não é mês
_PARCELA = re.compile(r"(\d{1,3})\s?[ªaº°]\s*PARCELA|PARCELA\s*(?:N[º°.]*\s*)?(\d{1,3})", re.I)
_UNIDADE = re.compile(r"\bUNIDADE:?\s+([A-Z0-9][\w .]{1,30})", re.I)
_FORA_TEXTO = re.compile(r"piso (?:salarial )?(?:nacional )?da? enfermagem|assist[eê]ncia financeira complementar|RESOLU[CÇ][AÃ]O SES|DARF|\bGPS\b|\bINSS\b|\bIRRF\b|seguro", re.I)
_EM_PARTES = re.compile(r"\bCOMPLEMENTO\b|- PARTE\b|\bPARTE DA (?:NF|NOTA)|COM (?:2|DUAS) NL", re.I)       # a própria OB diz que a nota foi dividida
_RETROATIVO = re.compile(r"repactua|reajust|reequil[ií]brio|retroativ|glosa|reconhecimento de d[ií]vida", re.I)
_CNAE_FORA = ("35", "36", "37", "53", "61", "65")
# 41/42/43/45/81/85: transferências; 13/47/91/93: tributo, sentença e indenização (o TAC paga serviço antigo por natureza)
_BEM = {"30", "32", "52"}         # na compra, a competência costuma ser a da nota ou a do pedido: só conta se o histórico disser o mês
_ELEMENTO_FORA = {"13", "41", "42", "43", "45", "47", "81", "85", "86", "91", "92", "93"}


def _mes(comp: str | None) -> int | None:
    m = _COMP.fullmatch((comp or "").strip()[-7:])
    return int(m[2]) * 12 + int(m[1]) - 1 if m and 1 <= int(m[1]) <= 12 else None


def _rotulo(i: int) -> str:
    return f"{i % 12 + 1:02d}/{i // 12}"


def ler_historico(texto: str | None) -> dict[str, set]:
    """O que o histórico da OB diz (número de 8 dígitos ou mais é documento do SEI, não nota): notas, meses, parcelas e unidades. Conjunto vazio = não diz."""
    t = re.sub(r"(?<![\d.,])(\d{1,3})\.(\d{3})(?![\d,]|\.\d)", r"\1\2", re.sub(r"\s+", " ", texto or ""))
    meses = {int(a) * 12 + int(m) - 1 for m, a in _MES_NUM.findall(_CONTRATO.sub(" ", t))}
    meses |= {int(a if len(a) == 4 else "20" + a) * 12 + C.mes_num(m) - 1 for m, a in _MES_NOME.findall(t) if C.mes_num(m)}
    notas = {int(n) for g in _NOTA.findall(t) for n in re.findall(r"\d+", re.sub(r"\([^)]*\)", " ", g))}
    return {"notas": {n for n in notas if 0 < n < 10_000_000}, "meses": meses, "parcelas": {int(a or b) for a, b in _PARCELA.findall(t)},
            "unidades": {C.norm(u) for u in _UNIDADE.findall(t)}}


def _meses_do_servico(h: dict, comp: int) -> set:
    """Meses que o histórico dá ao serviço: com a competência do SIAFE entre eles, ela vale; senão, os que ele diz."""
    return {comp} if comp in h["meses"] else h["meses"]


def mes_dobrado(a: dict, b: dict, meses_da_serie: set[int]) -> tuple[str, str] | None:
    """(grau, motivo) de duas OB iguais na mesma competência; None quando o histórico as distingue."""
    if _EM_PARTES.search(a["historico"] or "") or _EM_PARTES.search(b["historico"] or ""):
        return None
    ha, hb = ler_historico(a["historico"]), ler_historico(b["historico"])
    for campo in ("notas", "parcelas", "unidades", "meses"):
        if ha[campo] and hb[campo] and not ha[campo] & hb[campo]:
            return None
    comp = _mes(a["competencia"])
    completa = len(meses_da_serie) == 1 or set(range(min(meses_da_serie), comp + 2)) <= meses_da_serie
    mesma = ha["notas"] & hb["notas"]
    if mesma:
        nota = ", ".join(str(n) for n in sorted(mesma)[:4])
        return ("medio", f"os dois históricos citam a nota fiscal {nota}") if completa else \
            ("fraco", f"os dois históricos citam a nota fiscal {nota}, mas a série tem mês sem pagamento: o texto pode ter sido copiado")
    return None                                     # sem a mesma nota nos dois textos o par não é indício: fica contado na cobertura


def _liquidadas_juntas(a: str, b: str) -> bool:
    """A mesma liquidação, ou números vizinhos: a nota foi dividida de propósito (duas turmas, dois empenhos)."""
    return a == b or (a[:6] == b[:6] and a[6:].isdigit() and b[6:].isdigit() and abs(int(a[6:]) - int(b[6:])) <= 3)


def pares_iguais(obs: list[dict]) -> list[tuple[dict, dict, set[int]]]:
    """Pares de OB do mesmo credor, unidade, competência e valor, com os meses pagos no mesmo processo (ou, sem ele, ao credor na unidade)."""
    serie, grupo, meses_do_valor = defaultdict(set), defaultdict(list), defaultdict(set)
    for o in obs:
        if (m := _mes(o["competencia"])) is None:
            continue
        serie[(o["credor"], o["ug"])].add(m)
        serie[o["processo"]].add(m)
        if o["valor"] >= MIN_VALOR:
            grupo[(o["credor"], o["ug"], m, round(o["valor"], 2))].append(o)
            meses_do_valor[(o["credor"], o["ug"], round(o["valor"], 2))].add(m)
    out = []
    for (credor, ug, m, valor), g in grupo.items():
        if len(g) != 2 or _liquidadas_juntas(g[0]["nl"], g[1]["nl"]):
            continue
        a, b = sorted(g, key=lambda o: C.data_br(o["data"]))
        if (C.data_br(b["data"]) - C.data_br(a["data"])).days >= MIN_DIAS:
            do_processo = serie[a["processo"]] if a["processo"] and a["processo"] == b["processo"] else set()
            meses = do_processo if len(do_processo) > 1 else serie[(credor, ug)]
            if meses_do_valor[(credor, ug, valor)] == {m} and m + 1 in meses:
                meses = meses & {m - 1, m, m + 1}               # valor avulso, não mensalidade: só o mês vizinho explicaria a repetição
            out.append((a, b, meses))
    return out


def ano_anterior(o: dict, ano_ne: int, elemento: str) -> tuple[str, str] | None:
    """(grau, motivo) da OB de serviço de um ano paga com empenho de ano posterior fora do elemento 92."""
    comp = _mes(o["competencia"])
    if comp is None or ano_ne <= comp // 12 or elemento in _ELEMENTO_FORA or o["tipo_ob"] != "Orçamentária":
        return None
    if _FORA_TEXTO.search(o["historico"] or ""):
        return None
    ditos = _meses_do_servico(ler_historico(o["historico"]), comp)
    if not ditos and elemento in _BEM:
        return None
    if not ditos:
        return "fraco", "o histórico não diz o mês do serviço: a competência pode ter o ano digitado errado"
    if all(m // 12 < ano_ne for m in ditos):
        if m := _RETROATIVO.search(o["historico"] or ""):
            return "fraco", f"o histórico confirma o mês do serviço, mas fala em {m[0].lower()}: a dívida pode ter nascido depois"
        if comp % 12 == 11:
            return "fraco", "o histórico confirma dezembro: a cobrança chega em janeiro, mas o empenho e os restos a pagar eram do ano do serviço"
        return "medio", "o histórico confirma o mês do serviço"
    return None                                     # o texto fala do ano do empenho: ano da competência digitado errado


_SEM_GUIA = "COALESCE(gd, '') NOT GLOB '*20[0-9][0-9]GD[0-9]*'"            # a coluna tem lixo de coleta: só vale o número da guia
_COLS = ("numero_ob, ug_emitente ug, data_emissao data, nl, credor, nome_credor nome, competencia, processo, tipo_ob, valor, ug_liquidante "
         "FROM ob_orcamentaria_siafe WHERE {paga} AND length(credor) = 14 AND " + _SEM_GUIA)
_SQL_PARES = ("SELECT DISTINCT credor, ug_emitente FROM (SELECT credor, ug_emitente FROM ob_orcamentaria_siafe WHERE {paga} "
              "AND length(credor) = 14 AND " + _SEM_GUIA + " AND valor >= ? GROUP BY credor, ug_emitente, competencia, valor HAVING COUNT(*) = 2 AND COUNT(DISTINCT nl) = 2)")
_SQL_ANO = ("SELECT " + _COLS + " AND valor >= ? AND tipo_ob = 'Orçamentária' AND substr(data_emissao, 7, 4) > substr(competencia, -4) "
            "AND competencia LIKE '%/____'")


def _fornecedor():
    est = sqlite3.connect(f"file:{C.RAIZ / 'data' / 'receita_estab.db'}?mode=ro", uri=True, timeout=30)
    visto: dict[str, bool] = {}

    def serve(credor: str) -> bool:
        b = credor[:8]
        if b not in visto:
            n = est.execute("SELECT natureza_cod FROM empresas WHERE cnpj_basico = ?", (b,)).fetchone()
            c = est.execute("SELECT cnae_principal FROM estabelecimentos WHERE cnpj_basico = ? AND matriz_filial = '1'", (b,)).fetchone()
            visto[b] = bool(n and n[0]) and not str(n[0]).startswith("1") and not str(c[0] if c else "").startswith(_CNAE_FORA)
        return visto[b]
    return serve


def _historico(con, o: dict) -> str:
    """Só o texto: valor e situação da OB vêm sempre do SIAFE."""
    r = con.execute("SELECT observacao FROM ordens_bancarias WHERE numero_ob = ? AND ug_codigo = ? AND favorecido_cpf = ?",
                    (o["numero_ob"], o["ug"], o["credor"])).fetchone()
    return (r[0] if r else "") or ""


def _achado(sinal: str, grau: str, motivo: str, obs: list[dict], porque: str) -> dict:
    o = obs[-1]
    return {"processo": o["processo"] or None, "grau": grau, "sinal": sinal, "ug": o["ug"], "credor": o["nome"], "cnpj": o["credor"],
            "competencia": o["competencia"], "valor_pago_ob": round(sum(x["valor"] for x in obs), 2), "obs": [x["numero_ob"] for x in obs],
            "outro_processo": obs[0]["processo"] if obs[0]["processo"] != o["processo"] else None,
            "prova": " | ".join(f"{x['numero_ob']} de {x['data']}, R$ {C.fmt(x['valor'])}, liquidação {x['nl']}: "
                                f"«{C.mascarar_cpf(x['historico'])[:160]}»" for x in obs),
            "porque": f"{porque} Base do sinal: {motivo}. Indício: conferir nos autos a nota fiscal e o atesto de cada pagamento",
            "fonte": "OB, NL e NE do SIAFE; histórico do TFE"}


def razao_nos_autos(a: dict, b: dict, papeis=RZ.papeis) -> dict:
    """A razão do segundo pagamento, lida no processo de cada OB."""
    if not (a["processo"] and b["processo"]):
        return {"razao": "INDISPONÍVEL: a OB não traz o número do processo", "explica": None, "prova": ""}
    return RZ.razao(*(papeis(x["processo"]) for x in (a, b)), a["nl"], b["nl"], a["numero_ob"], b["numero_ob"])


def varrer(limite: int | None = None) -> dict:
    from compliance_agent.cruzamentos_intel import _ob_paga
    con, serve = C.con_ro(), _fornecedor()
    con.row_factory = sqlite3.Row
    cob = defaultdict(int)
    achados, capturar, paga = [], {}, _ob_paga(con)
    papeis = lru_cache(maxsize=64)(lambda p: RZ.papeis(p) or None)
    try:
        pares = []
        for credor, ug in con.execute(_SQL_PARES.format(paga=paga) + (f" LIMIT {int(limite)}" if limite else ""), (MIN_VALOR,)).fetchall():
            if serve(credor):
                cob["fornecedor_x_unidade"] += 1
                pares += pares_iguais([dict(r) for r in con.execute(
                    "SELECT " + _COLS.format(paga=paga) + " AND credor = ? AND ug_emitente = ?", (credor, ug))])
        for a, b, serie in pares:
            cob["pares_iguais"] += 1
            a["historico"], b["historico"] = _historico(con, a), _historico(con, b)
            cob["pares_sem_historico"] += not (a["historico"] and b["historico"])
            cob["pares_sem_nota_no_historico"] += not all(ler_historico(x["historico"])["notas"] for x in (a, b))
            if any(_FORA_TEXTO.search(x["historico"]) for x in (a, b)):
                continue
            r, z = mes_dobrado(a, b, serie), razao_nos_autos(a, b, papeis)
            cob["explicados_nos_autos"] += z["explica"] is True
            if z["explica"]:
                continue
            if z["explica"] is None:
                cob["razao_indisponivel"] += 1
                for x in (a, b):
                    if x["processo"] and papeis(x["processo"]) is None:
                        k = capturar.setdefault(x["processo"], {"processo": x["processo"], "valor": 0.0, "achado": False})
                        k["valor"], k["achado"] = round(k["valor"] + x["valor"], 2), k["achado"] or bool(r)
            else:
                r = ("medio", z["razao"])
            if r:
                achados.append({**_achado("mes_pago_duas_vezes", *r, [a, b],
                                          f"{b['nome']} recebeu duas vezes R$ {C.fmt(b['valor'])} pela competência {b['competencia']}, com notas de liquidação "
                                          f"diferentes. Razão do segundo pagamento nos autos: {z['razao']}."),
                                "razao_nos_autos": z["razao"], "prova_dos_autos": z["prova"]})
        for o in [dict(r) for r in con.execute(_SQL_ANO.format(paga=paga), (MIN_VALOR,))]:
            if not serve(o["credor"]):
                continue
            cob["pagas_em_ano_seguinte"] += 1
            r = con.execute("SELECT n.numero, n.natureza FROM nl_siafe l JOIN ne_siafe n ON n.numero = l.ne AND n.ug_emitente = l.ug_emitente "
                            "WHERE l.numero = ? AND l.ug_emitente IN (?, ?)", (o["nl"], o["ug"], o["ug_liquidante"])).fetchone()
            if not r:
                cob["sem_empenho_na_base"] += 1
                continue
            o["historico"] = _historico(con, o)
            if v := ano_anterior(o, int(r[0][:4]), str(r[1] or "")[4:6]):
                achados.append(_achado("ano_anterior_sem_dea", *v, [o],
                                       f"Serviço de {o['competencia']} pago com o empenho {r[0]}, de natureza {r[1]}: despesa de exercício encerrado "
                                       "corre pelo elemento 92, com reconhecimento da dívida (Lei 4.320/1964, art. 37)."))
    finally:
        con.close()
    d = C.resultado(ID, cob["pares_iguais"] + cob["pagas_em_ano_seguinte"], dict(cob), achados, "OB × NL × NE do SIAFE × Receita; histórico do TFE; autos")
    return {**d, "capturar": sorted(capturar.values(), key=lambda k: (not k["achado"], -k["valor"]))}
