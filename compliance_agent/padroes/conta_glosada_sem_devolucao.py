# -*- coding: utf-8 -*-
"""O próprio órgão glosou a conta (ou apurou o dano) e a guia de devolução não aparece, ou cobre só parte do valor.

ORIGEM (leitura dos autos, 26/12/2026):
  · FERJEE × SEEL, SEI-300001/000079/2026, Termo de Fomento 02/2026: relatório 142713805 — "identifica o projeto como
    IRREGULAR, no valor total de R$ 1.014.311,70"; a única guia nos autos (143742849) devolve R$ 207,70;
  · Loterj, SEI-150013/001095/2024, adiantamento: nota de auditoria 128183151 — "saldo não comprovado de R$ 5.657,40",
    sem recolhimento, com tomada de contas aberta em outro processo;
  · FUNRIO × FIA, SEI-310005/000164/2023: a própria entidade declara saldo a devolver de R$ 7.156.939,85 (139832242). A conta é do
    Termo 001/2025, pago no SEI-310002/000054/2025: as OBs do processo onde ela foi juntada são de outro termo.

SINAL: valor em reais glosado, julgado irregular, não comprovado ou declarado «a devolver», menos as guias de devolução dos
autos e do SIAFE (GD). Falta mais de R$ 1.000,00:
  · forte: decisão de glosa, irregularidade ou dano, com 30 dias ou mais entre ela e a captura do processo;
  · medio: a mesma decisão há menos de 30 dias, ou despesa sem comprovação numa conta PARCIAL (ainda pode ser sanada).
Falta até R$ 1.000,00: fraco.

EXPLICAÇÕES INOCENTES AVALIADAS (regra no código):
  · cláusula do termo ou da lei que fala em glosa: não traz valor → fora;
  · glosa descontada na nota de um fornecedor (nível de serviço, medição): nada a devolver → fora;
  · contas depois aprovadas, ou pendência dada por sanada, em documento posterior → fora;
  · devolução em outro processo (tomada de contas) ou por GRE que o SIAFE ainda não ligou à OB: não se descarta pelo
    texto; a prova diz a data da captura e pede a guia.

NÃO é sinal: percentual comprovado abaixo de 100% numa conta parcial. A norma do Estado libera a parcela seguinte com
65% comprovados (Resolução Casa Civil 350/2014, art. 46, citada no despacho 121335252).

NORMA: Lei 13.019/2014 arts. 52, 69 § 5º, 70 e 72; Lei 287/1979 (adiantamento). Indício, não acusação.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes._mrosc_comum import eh_parceria, plano

ID = "conta_glosada_sem_devolucao"
MINIMO, PRAZO_DIAS = 1000.0, 30

_V = r"R\$\s*(" + C.MOEDA + r")"
_DECISAO = [re.compile(p, re.I) for p in (
    r"projeto\s+como\s+irregular,\s+no\s+valor\s+total\s+de\s+" + _V,
    r"ocorrido\s+glosas\s+no\s+(?:montante|valor)\s+(?:total\s+)?de\s+" + _V,
    r"saldo\s+n[ãa]o\s+comprovado\s+de\s+" + _V,
    r"\btotal\s+a\s+devolver:?\s+" + _V,
    r"saldo\s+(?:total\s+)?a\s+devolver\s+[àa]\s+concedente(?:,[^.;]{0,90},\s+totaliza)?:?\s+" + _V,
    r"dano\s+ao\s+er[áa]rio\s+(?:apurado\s+)?(?:de|no\s+(?:valor|montante)\s+(?:total\s+)?de)\s+" + _V)]
# «glosa de R$ X» sozinha é, quase sempre, desconto na nota do fornecedor: só conta perto de prestação de contas de parceria
_GLOSA = [re.compile(p, re.I) for p in (
    r"(?:valor|montante|total)\s+(?:total\s+)?(?:da\s+glosa|glosado)\s*(?:de|é\s+de|foi\s+de|:)?\s*" + _V,
    r"glosa(?:s|r)?\s+(?:o\s+valor\s+|o\s+montante\s+|no\s+valor\s+|no\s+montante\s+)(?:total\s+)?de\s+" + _V)]
_DE_CONTAS = re.compile(r"presta[çc][ãa]o\s+de\s+contas|termo\s+de\s+(?:fomento|colabora)|conv[êe]nio|adiantamento", re.I)
_DE_NOTA = re.compile(r"n[íi]ve(?:l|is)\s+de\s+servi|liquida[çc]|nota\s+fiscal|\bnf\b|fatura|medi[çc][ãa]o|servi[çc]o\s+de\s+maneira", re.I)
_PARCIAL = [re.compile(p, re.I) for p in (
    r"despesas\s+n[ãa]o\s+comprovadas\s+pela\s+entidade\s+" + _V,
    r"despesas\s+no\s+montante\s+de\s+" + _V + r"\s*(?:\([^)]{0,160}\))?,?\s*n[ãa]o\s+identificadas\s+ou\s+desacompanhadas")]
_SANADO = re.compile(r"(?:aprovo|aprovada|homologo|homologada)\s+(?:a\s+|com\s+ressalvas\s+a\s+)?presta[çc][ãa]o\s+de\s+contas\s+final|"
                     r"presta[çc][ãa]o\s+de\s+contas\s+(?:final\s+)?(?:foi\s+|est[áa]\s+)?(?:aprovada|regular)\b|"
                     r"(?:pend[êe]ncias|irregularidades|impropriedades)\s+(?:foram\s+)?(?:integralmente\s+|totalmente\s+)?sanadas", re.I)
_CONDICAO = re.compile(r"\b(?:caso|se|quando|ap[óo]s|at[ée]|desde\s+que|n[ãa]o|sem)\b[^.;]{0,60}$", re.I)
_GUIA = re.compile(r"Guia\s+Devolu[çc][ãa]o\b.{0,400}?\b(\d{4}GD\d{5})\b.{0,300}?CONTA\s+[ÚU]NICA\s+(" + C.MOEDA + r")", re.I)
# a conta pode estar juntada em processo diferente do que pagou: o cabeçalho dela diz o termo e o processo
_PAGADOR = re.compile(r"termo\s+de\s+(?:fomento|colabora[çc][ãa]o)\s+n.{0,140}?processo\s+(?:SEI\s*)?(?:n[º°o.]*\s*)?(?:SEI-)?(\d{6}/\d{6}/\d{4})", re.I)
_CNPJ = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
_TITULO = re.compile(r"relat[oó]rio|parecer|despacho|of[ií]cio|auditoria|presta[cç][aã]o de contas|an[aá]lise|glosa|"
                     r"tomada de contas|notifica|nota t[eé]cnica|guia|devolu", re.I)
_CONTAS = re.compile(r"adiantamento|presta[cç][aã]o de contas|tomada de contas|sindic", re.I)


def _de_parceria(janela: str) -> bool:
    return bool(_DE_CONTAS.search(janela)) and not _DE_NOTA.search(janela)


def contestacao(texto: str) -> dict | None:
    """O maior valor que o órgão glosou, julgou irregular ou deu por não comprovado neste documento."""
    t, out = plano(texto), []
    for conclusivo, rxs in ((True, _DECISAO), (True, _GLOSA), (False, _PARCIAL)):
        out += [{"valor": v, "conclusivo": conclusivo, "trecho": C.trecho(t, m.start(), m.end(), 80)}
                for rx in rxs for m in rx.finditer(t) if (v := C.num(m.group(1))) > 0
                and (rxs is not _GLOSA or _de_parceria(t[max(0, m.start() - 400):m.end() + 400]))]
    return max(out, key=lambda s: (s["conclusivo"], s["valor"]), default=None)


def sanado(texto: str) -> bool:
    t = plano(texto)
    return any(not _CONDICAO.search(t[max(0, m.start() - 80):m.start()]) for m in _SANADO.finditer(t))


def guias(texto: str) -> dict[str, float]:
    """{número da GD: valor} das guias de devolução do SIAFE impressas no documento."""
    return {m[1]: C.num(m[2]) for m in _GUIA.finditer(plano(texto))}


def pagador(texto: str) -> dict:
    """O processo que o cabeçalho da conta declara para o termo, e os CNPJs do documento (para conferir o credor)."""
    t = plano(texto)
    m = _PAGADOR.search(t)
    return {"processo_do_termo": f"SEI-{m[1]}", "cnpjs": sorted({re.sub(r"\D", "", c) for c in _CNPJ.findall(t)})} if m else {}


def avaliar(lidos: list[dict], captura=None, devolvido_siafe: float = 0.0) -> dict | None:
    """`lidos`: [{doc, texto}] do processo. Devolve o achado (sem processo) ou None."""
    gds, contas, bons = {}, [], []
    for d in lidos:
        gds.update(guias(d["texto"]))
        data = C.data_do_atesto(d["texto"])
        if c := contestacao(d["texto"]):
            contas.append({**c, "doc": d["doc"], "data": data, "pagador": pagador(d["texto"])})
        elif data and sanado(d["texto"]):
            bons.append(data)
    if not contas:
        return None
    c = max(contas, key=lambda x: (x["conclusivo"], x["data"].toordinal() if x["data"] else 0, x["valor"]))
    if c["data"] and any(b > c["data"] for b in bons):
        return None
    devolvido = max(round(sum(gds.values()), 2), devolvido_siafe)
    falta = round(c["valor"] - devolvido, 2)
    if falta <= 0:
        return None
    dias = (captura - c["data"]).days if captura and c["data"] else None
    grau = "fraco" if falta <= MINIMO else "forte" if c["conclusivo"] and (dias or 0) >= PRAZO_DIAS else "medio"
    guia = f"guias de devolução encontradas: R$ {C.fmt(devolvido)}" if devolvido else "nenhuma guia de devolução nos autos lidos"
    return {"grau": grau, "valor_contestado": c["valor"], "valor_devolvido": devolvido, "valor_sem_devolucao": falta,
            "dias_ate_a_captura": dias, "conclusivo": c["conclusivo"], **c["pagador"], "prova": f"{c['doc']}: “{c['trecho']}” | {guia}",
            "porque": ("O órgão registrou valor glosado, irregular ou sem comprovação e a devolução não aparece no todo. Pode haver "
                       "devolução em outro processo ou justificativa posterior à captura: pedir a guia e a decisão final.")}


def _processo(pasta, man, sel):
    if not (eh_parceria(man) or any(_CONTAS.search(str(d.get("titulo") or "")) for d in C.docs(man))):
        return [], {}
    captura = C.data_ymd(*str(man.get("gerado_em") or "--")[:10].split("-")[:3])
    r = avaliar([{"doc": C.numero_doc(d), "texto": C.ler(pasta, man, d)} for d in sel], captura)
    return ([{"processo": C.processo(pasta.name), **r}] if r else []), {"processos_com_conta_a_prestar": 1}


def _obs_do_termo(con, achados: list[dict]) -> dict[str, list[dict]]:
    """OBs por achado: as do processo que a conta declara, se o credor é um CNPJ dela; senão, as do processo onde ela está."""
    obs = C.obs_pagas(con, [p for a in achados for p in (a["processo"], a.get("processo_do_termo")) if p])
    out = {}
    for a in achados:
        cnpjs, outro = a.pop("cnpjs", []), a.pop("processo_do_termo", None)
        do_termo = [o for o in obs.get(outro, []) if re.sub(r"\D", "", str(o.get("credor") or "")) in cnpjs]
        if outro and outro != a["processo"] and do_termo:
            a["processo_pagador"] = outro
            a["prova"] += f" | termo pago no processo {outro}"
        out[a["processo"]] = do_termo if a.get("processo_pagador") else obs.get(a["processo"], [])
    return out


def _abater_guias_do_siafe(achados: list[dict]) -> list[dict]:
    """A guia que não está nos autos pode estar no SIAFE, ligada à OB do termo: abate e reclassifica. Põe também o valor pago."""
    from compliance_agent.siafe_gd import devolvido_por_ob
    con = C.con_ro()
    try:
        dev, obs = devolvido_por_ob(con), _obs_do_termo(con, achados)
    finally:
        con.close()
    out, coletadas = [], {ug for _, ug in dev}
    for a in achados:
        a.update(valor_pago_ob=C.pago(obs[a["processo"]]), credor=C.credores(obs[a["processo"]]))
        gd = round(sum(dev.get((str(o["numero_ob"]).strip(), str(o["ug_emitente"]).strip()), 0.0) for o in obs.get(a["processo"], [])), 2)
        if gd > a["valor_devolvido"]:
            falta = round(a["valor_contestado"] - gd, 2)
            if falta <= 0:
                continue
            a.update(valor_devolvido=gd, valor_sem_devolucao=falta, grau="fraco" if falta <= MINIMO else a["grau"],
                     prova=f"{a['prova']} | SIAFE: R$ {C.fmt(gd)} devolvidos")
        if ugs := {str(o["ug_emitente"]).strip() for o in obs.get(a["processo"], [])} - coletadas:
            a["prova"] += f" | guias do SIAFE da UG {', '.join(sorted(ugs))}: INDISPONÍVEL (ainda não coletadas)"
        out.append(a)
    return out


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    achados, cob, _ = C.varrer_acervo(_TITULO, _processo, so=so, limite=limite)
    if achados:
        achados = _abater_guias_do_siafe(achados)
    cob["universo_definicao"] = "processos de parceria, adiantamento, prestação ou tomada de contas (títulos do manifesto)"
    return C.resultado(ID, cob.get("processos_com_conta_a_prestar", 0), cob, achados,
                       "texto do processo no SEI; guias de devolução e ordens bancárias do SIAFE")
