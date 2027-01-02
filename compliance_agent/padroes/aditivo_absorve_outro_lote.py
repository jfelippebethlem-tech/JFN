# -*- coding: utf-8 -*-
"""Termo aditivo de "acréscimo quantitativo" que ABSORVE o objeto de OUTRO contrato/lote.

ORIGEM (perícia integral 18/11/2026, conferida na fonte): SEAP × Seleta, SEI-210108/000153/2023, doc 873 — 5º TA
"decorre da absorção parcial do Contrato nº 14/2020, referente ao lote 12", 243.764 refeições/mês trazidas para um
contrato de 289.012, declarado como acréscimo de 14,59%. Mesma redação nos contratos da Cassarotti (000169 e
000163/2023), Qualybem (000158/2023) e Locasem (000165/2023).

MEDIDA EXTRA (02/01/2027, `meses_cobertos`): quantos meses das unidades novas o valor do termo paga, pelas quantidades e preços escritos no próprio termo, contra os que faltavam
para o fim da vigência. Cassarotti (000169/2023): R$ 3.458.495,76 cobrem 1,8 mês e faltavam 4,2; Seleta (000153/2023): 2,3 e faltavam 4,0. Não muda o grau: o acréscimo de objeto alheio já é o vício.
A alta do pago mensal no SIAFE foi testada como custo e descartada: meses sem OB e OB de dois meses dobram a mediana e acendiam a Locasem (000165/2023), cujo termo cobre 5,0 meses.

POR QUE É VÍCIO. O art. 65, I, "b" e §1º da Lei 8.666/93 (art. 125 da Lei 14.133/21) admitem acrescer o objeto
LICITADO até 25%. Trazer para o contrato as unidades de outro lote — que foram licitadas separadamente e tinham outro
contratado — é contratar objeto novo sem licitação; o percentual declarado mede o valor do termo, não o objeto.

SINAL (determinístico): no CORPO de um documento que É termo aditivo (título; nunca minuta, parecer ou extrato):
  • "absorção (parcial|total) do(s) Contrato(s) nº X" / "do lote N", com X ≠ o próprio contrato; ou
  • "assumir a prestação dos serviços nas unidades" (redação SEAP).
GRAU: forte = absorção de contrato/lote IDENTIFICADO + termo declarado como acréscimo/alteração quantitativa;
medio = só a redação "assumir a prestação" ou absorção sem identificar o contrato; fraco = nunca emitido.
EXPLICAÇÕES INOCENTES avaliadas e anotadas no achado: (1) continuidade de serviço essencial (justifica emergencial
ou nova licitação, não aditivo); (2) lote absorvido do MESMO contrato (excluído: X = o próprio contrato); (3) texto
de extrato do DOERJ de outro ato (excluído: trecho precisa estar no corpo do termo, antes da página do Diário).
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.reporting.intel_base import moeda

ID = "aditivo_absorve_outro_lote"

_RE_ABSORCAO = re.compile(
    r"absor[çc][ãa]o\s+(?:parcial\s+|total\s+|integral\s+)?(?:do\s+objeto\s+)?d[oa]s?\s+"
    r"(?P<alvo>contratos?|lotes?)\s*(?:n[º°o.]*\s*)?(?P<lista>(?:\d{1,4}\s*/\s*\d{2,4}|\d{1,3})"
    r"(?:\s*(?:,|e)\s*(?:n[º°o.]*\s*)?(?:\d{1,4}\s*/\s*\d{2,4}|\d{1,3}))*)", re.I)
_RE_ASSUMIR = re.compile(r"assumir\s+a\s+presta[çc][ãa]o\s+dos\s+servi[çc]os\s+n[ao]s?\s+unidades", re.I)
_RE_REF_LOTE = re.compile(r"referente[s]?\s+a[o]?s?\s+lotes?\s*(?:n[º°o.]*\s*)?(\d{1,3}(?:\s*(?:,|e)\s*\d{1,3})*)", re.I)
_RE_QUANTITATIVO = re.compile(r"altera[çc][ãa]o\s+quantitativa|acr[ée]scimo\s+(?:do\s+objeto|quantitativo)|"
                              r"art\.?\s*65,?\s*(?:inciso\s+)?I\b[^.;]{0,30}?\bb\b|art\.?\s*125|art\.?\s*124,?\s*(?:inciso\s+)?I\b",
                              re.I)
_RE_PCT = re.compile(r"percentual\s+de\s+(\d{1,2}(?:,\d{1,4})?)\s*%")
_RE_PROPRIO = re.compile(r"(?:aditivo\s+ao|altera[çc][ãa]o\s+quantitativa\s+do|ao)\s+contrato\s*(?:n[º°o.]*\s*)?"
                         r"(\d{1,4}\s*/\s*\d{2,4})", re.I)
_RE_PROPRIO_TIT = re.compile(r"contrato\s*(?:n[º°o.]*\s*)?(\d{1,4}\s*/\s*\d{2,4})", re.I)
FOLGA = 0.75      # o valor do termo «não cobre» quando paga menos de três quartos dos meses que faltavam
_RE_PRORROGA = re.compile(r"prorrogad[oa]s?\s+(?:o\s+prazo|a\s+vig[êe]ncia)[^;]{0,120}?por\s+(?:mais\s+)?(\d{1,2})\s*\([^)]{3,40}\)\s*mes(?:es)?\s*,?\s*(?:a\s+(?:contar|partir)\s+)?(?:de|do\s+dia)?\s*"
                          rf"({C.DATA_PADRAO})(?:\s*(?:a|at[ée])\s*({C.DATA_PADRAO}))?", re.I)
_ROTULO = r"(desjejum|almo[çc]o|jantar|ceia\s+servidor|ceia(?:\s+interno)?|kit\s+lanche)"
_RE_MENSAIS = re.compile(r"([\d.]{5,})\s+refei[çc][õo]es\s+mensais", re.I)
_RE_LINHA = re.compile(_ROTULO.replace("(", "(?:", 1) + r"\s+([\d.]+(?:,\d+)?)\s+(\d{1,2},\d{2})\s+([\d.]+,\d{2})(?!\d)", re.I)      # quantidade, preço e total
_RE_MENSAL = re.compile(_ROTULO + r"((?:\s+\d[\d.]*(?![\d,])){2,3})", re.I)                                            # por dia (uma ou duas colunas) e por mês
_RE_PRECO = re.compile(_ROTULO + r"\s+(\d{1,2},\d{2})(?!\d)", re.I)
_RE_NUM_CONTRATO = re.compile(r"\d{1,4}\s*/\s*\d{2,4}")


def fim_da_vigencia(texto: str, data: str) -> str | None:
    """Até quando ia o contrato na data do termo, pela última prorrogação escrita no corpo de um termo; None = INDISPONÍVEL. Função pura."""
    fins = []
    for m in _RE_PRORROGA.finditer(texto):
        ini, fim = C.data_br(m.group(2)), C.data_br(m.group(3)) if m.group(3) else None
        if not ini or ini > data or not C.no_corpo(texto, m.start()):
            continue
        if not fim:
            n = int(ini[:4]) * 12 + int(ini[5:7]) - 1 + int(m.group(1))
            fim = f"{n // 12:04d}-{n % 12 + 1:02d}-{min(int(ini[8:]), 28):02d}"
        fins.append(fim)
    fim = max(fins, default=None)
    return fim if fim and fim > data else None


def quantidade_e_custo(termo: str, valor: float | None) -> dict | None:
    """{refeicoes_mes, custo_mensal} das unidades novas, pelas tabelas do próprio termo. None = o termo não traz as duas colunas, ou a soma não bate com o total escrito. Função pura."""
    m = _RE_MENSAIS.search(termo)
    if not m or not valor:
        return None
    mes = C.num_br(m.group(1))
    linhas = [(C.num_br(q), C.num_br(pr), C.num_br(tot)) for q, pr, tot in _RE_LINHA.findall(termo)]
    linhas = [x for x in linhas if abs(x[0] * x[1] - x[2]) <= 0.02 * x[2]]
    if linhas and abs(sum(x[2] for x in linhas) - valor) <= 0.02 * valor:            # quantidade do termo inteiro: dividida pela mensal, dá os meses
        return {"refeicoes_mes": mes, "custo_mensal": round(valor * mes / sum(x[0] for x in linhas), 2)}
    chave = lambda r: re.sub(r"\s+", " ", r.lower().replace("interno", "")).strip()
    qtd = {chave(r): C.num_br(re.findall(r"[\d.]+", n)[-1]) for r, n in _RE_MENSAL.findall(termo)}
    preco = {chave(r): C.num_br(v) for r, v in _RE_PRECO.findall(termo)}
    if qtd and qtd.keys() == preco.keys() and abs(sum(qtd.values()) - mes) <= 0.01 * mes:
        return {"refeicoes_mes": mes, "custo_mensal": round(sum(q * preco[r] for r, q in qtd.items()), 2)}
    return None


def meses_cobertos(valor: float | None, data: str | None, fim: str | None, custo: dict | None) -> dict | None:
    """Quantos meses das unidades novas o valor do termo paga, contra os que faltavam para o fim da vigência. None = falta um dos quatro. Função pura."""
    if not (valor and data and fim and custo):
        return None
    faltam = round((date.fromisoformat(fim) - date.fromisoformat(data)).days / 30.4, 1)
    cobre = round(valor / custo["custo_mensal"], 1)
    return {"custo_mensal_novo": custo["custo_mensal"], "meses_cobertos": cobre, "meses_restantes": faltam, "nao_cobre_o_prazo": cobre < FOLGA * faltam}


def _valor_e_data(texto: str, pos: int) -> dict:
    """O valor e a assinatura do termo que contém `pos`, lidos logo depois da cláusula do objeto."""
    v = C.RE_VALOR_TERMO.search(texto, pos, pos + 12000)
    valor = C.num_br(v.group(1)) if v else None
    clausula = texto[pos:v.start() if v else pos]
    return {"valor_termo": valor, "data": C.data_assinatura_apos(texto, v.end() if v else pos), "custo": quantidade_e_custo(clausula, valor),
            "lotes_citados": sorted({int(n) for n in re.findall(r"\blotes?\s*(?:n[º°o.]*\s*)?(\d{1,2})\b", texto[max(0, pos - 40):pos] + clausula, re.I)})}


def analisar_texto(texto: str, titulo: str = "") -> list[dict]:
    """Ocorrências de absorção no corpo de um termo aditivo. Função pura (testável)."""
    proprios = {C.norm_contrato(m.group(1)) for m in _RE_PROPRIO.finditer(texto[:20000])}
    proprios |= {C.norm_contrato(m.group(1)) for m in _RE_PROPRIO_TIT.finditer(titulo or "")}
    out, vistos = [], set()
    for m in _RE_ABSORCAO.finditer(texto):
        if not C.no_corpo(texto, m.start()):
            continue
        alvo = m.group("alvo").lower()
        # peça que compila vários termos: o "próprio" é também o contrato nomeado logo antes da cláusula
        perto = {C.norm_contrato(x.group(1)) for x in _RE_PROPRIO.finditer(texto[max(0, m.start() - 2000):m.start()])}
        if alvo.startswith("contrato"):
            nums = {C.norm_contrato(x) for x in _RE_NUM_CONTRATO.findall(m.group("lista"))}
            outros = nums - proprios - perto
            if not outros:
                continue      # absorção de parte do PRÓPRIO contrato não é o vício
            lotes = []
            ml = _RE_REF_LOTE.search(texto, m.end(), m.end() + 200)
            if ml:
                lotes = re.findall(r"\d{1,3}", ml.group(1))
        else:
            outros = set()
            lotes = re.findall(r"\d{1,3}", m.group("lista"))
        janela = texto[max(0, m.start() - 3000): m.end() + 4000]
        pcts = [C.pct_br(p) for p in _RE_PCT.findall(texto[m.end(): m.end() + 4000])]
        chave = (tuple(sorted(outros)), tuple(lotes))
        if chave in vistos:
            continue
        vistos.add(chave)
        out.append({"tipo": "absorcao", "contratos_absorvidos": sorted(outros), "lotes": lotes,
                    "proprio": sorted(proprios | perto), "quantitativo": bool(_RE_QUANTITATIVO.search(janela)),
                    "pct_declarado": pcts[0] if pcts else None, **_valor_e_data(texto, m.end()),
                    "trecho": C.trecho(texto, m.start(), m.end(), 160)})
    if not out:
        for m in _RE_ASSUMIR.finditer(texto):
            if C.no_corpo(texto, m.start()):
                janela = texto[max(0, m.start() - 3000): m.end() + 3000]
                pcts = [C.pct_br(p) for p in _RE_PCT.findall(texto[m.end(): m.end() + 4000])]
                out.append({"tipo": "assumir", "contratos_absorvidos": [], "lotes": [], "proprio": sorted(proprios),
                            "quantitativo": bool(_RE_QUANTITATIVO.search(janela)),
                            "pct_declarado": pcts[0] if pcts else None, **_valor_e_data(texto, m.end()),
                            "trecho": C.trecho(texto, m.start(), m.end(), 200)})
                break
    return out


def grau(oc: dict) -> str:
    if oc["tipo"] == "absorcao" and (oc["contratos_absorvidos"] or oc["lotes"]) and oc["quantitativo"]:
        return "forte"
    return "medio"


def repartir(achados: list[dict]) -> None:
    """Dois termos podem repartir o mesmo lote e escrever, cada um, a quantidade inteira dele: aí valem os meses somados. Escreve a conta na prova. Muda `achados`."""
    medidos = [a for a in achados if "meses_cobertos" in a]
    virg = lambda x: str(x).replace(".", ",")
    for a in medidos:
        par = [b for b in medidos if b is not a and set(a["lotes_citados"]) & set(b["lotes_citados"])]
        soma = round(a["meses_cobertos"] + sum(b["meses_cobertos"] for b in par), 1)
        if par and soma >= a["meses_restantes"]:
            a["nao_cobre_o_prazo"] = False
        a["lote_repartido_com"] = [b["processo"] for b in par]
        a["prova"] += (f"; o termo vale R$ {moeda(a['valor_do_termo'])} e as unidades novas custam R$ {moeda(a['custo_mensal_novo'])} por mês, pelas quantidades e preços dele: "
                       f"cobre {virg(a['meses_cobertos'])} meses e faltavam {virg(a['meses_restantes'])} até {a['fim_da_vigencia']}"
                       + (f"; o lote também entra em {', '.join(a['lote_repartido_com'])}, e somados cobrem {virg(soma)} meses" if par else ""))
        if a["nao_cobre_o_prazo"]:
            a["porque"] += (" O valor do termo não paga as unidades novas até o fim da vigência: o percentual foi calculado para caber no limite, não pelo serviço acrescido. "
                            "Inocente não excluída: saída das unidades já marcada para antes do fim.")


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_termo_aditivo": 0, "termos_lidos": 0, "termos_sem_texto": 0,
             "termos_alheios": 0, "com_ocorrencia": 0}
    achados = []
    for tag, p in idx.items():
        if not any(C.eh_termo_aditivo(d) for d in p["docs"]):
            continue
        funil["com_termo_aditivo"] += 1
        termos, fora = C.termos_do_processo(p)
        funil["termos_alheios"] += fora["alheios"]
        funil["termos_sem_texto"] += fora["sem_texto"]
        funil["termos_lidos"] += len(termos)
        melhores = [(d, oc) for d, t in termos for oc in analisar_texto(t, d.get("titulo") or "")]
        if not melhores:
            continue
        funil["com_ocorrencia"] += 1
        melhores.sort(key=lambda x: (grau(x[1]) != "forte", -(len(x[1]["contratos_absorvidos"]) + len(x[1]["lotes"]))))
        d, oc = melhores[0]
        chave = C.chave_de_tag(tag)
        alvo = ", ".join(f"Contrato {c}" for c in oc["contratos_absorvidos"]) or \
            (", ".join(f"lote {l}" for l in oc["lotes"]) or "unidades de outro contrato")
        fim = max((f for _, t in termos if oc["data"] and (f := fim_da_vigencia(t, oc["data"]))), default=None)
        mc = meses_cobertos(oc["valor_termo"], oc["data"], fim, oc["custo"])
        achados.append(C.achado(
            chave, grau(oc),
            prova=f"doc {d['i']} ({d['titulo'][:90]}) — \"{oc['trecho']}\"",
            porque=(f"Termo aditivo traz para o contrato o objeto de {alvo}"
                    + (f", declarado como acréscimo de {oc['pct_declarado']:.2f}%" if oc["pct_declarado"] is not None else "")
                    + ". Hipóteses inocentes: continuidade de serviço essencial (cabe emergencial/nova licitação, não "
                      "aditivo); absorção do próprio contrato (excluída pelo número). O percentual declarado mede o valor "
                      "do termo, não o objeto: conferir quantitativo e faturamento antes × depois "
                      "(padrão acrescimo_medido_pelo_objeto)."),
            fonte=f"{d['fonte']}:{tag}#{d['i']}",
            contratos_absorvidos=oc["contratos_absorvidos"], lotes_absorvidos=oc["lotes"],
            contrato_proprio=oc["proprio"], pct_declarado=oc["pct_declarado"],
            n_termos_com_ocorrencia=len(melhores), valor_do_termo=oc["valor_termo"], fim_da_vigencia=fim, lotes_citados=oc["lotes_citados"], **(mc or {})))
    funil["com_meses_medidos"] = sum("meses_cobertos" in a for a in achados)
    repartir(achados)
    funil["valor_nao_cobre_o_prazo"] = sum(bool(a.get("nao_cobre_o_prazo")) for a in achados)
    cobertura = {"termos_sem_texto": funil["termos_sem_texto"], "termos_alheios_descartados": funil["termos_alheios"],
                 "nota": "processo sem termo aditivo no acervo não foi avaliado (não é 'sem achado')"}
    return C.resultado(ID, funil["com_termo_aditivo"], cobertura, achados, funil)
