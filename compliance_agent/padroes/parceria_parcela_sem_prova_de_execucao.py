# -*- coding: utf-8 -*-
"""Terceira parcela da parceria paga sem a prova de execução que o próprio termo exige.

ORIGEM (leitura direta, 27/12/2026):
  · Grupo Conexão G × SEDSODH, SEI-310001/003319/2025: o termo (127333982) só libera a 3ª parcela depois das contas da
    1ª; o pedido de 17/12/2026 (149163287) não cita contas, percentual nem relatório; paga em 21/12/2026.
  · Residências inclusivas (SEDSODH, Edital 01/2025): mesma regra, com 65%, e nenhuma prova nas liberações.

SINAL: há a cláusula "a terceira ficará condicionada à comprovação/apresentação…", o processo tem três ou mais
parcelas pagas (OB com mais de 10 dias entre si) e, entre um pagamento e o seguinte, NENHUM documento traz a prova: percentual executado,
contas parciais apresentadas ou aprovadas, extrato, relação de pagamentos ou execução físico-financeira.
`medio`: nem relatório há na janela; `fraco`: há relatório de monitoramento, mas nada sobre o dinheiro gasto.

EXPLICAÇÕES INOCENTES AVALIADAS
  · as contas podem correr em outro processo ou no CONVERJ → por isso nunca passa de medio; se o processo CITA as
    contas aprovadas ou o percentual, fica fora (Oficina do Parque 180001/002411/2026; IPROSA 310001/005613/2025);
  · «saldo da primeira parcela»: a OB completa a parcela anterior (Cultura Presente, 180001/004159/2025) → é somada a ela;
  · captura que termina antes do pagamento não diz nada → a parcela fica fora;
  · uma parcela partida em duas fontes gera duas OB no mesmo dia → OB a até 10 dias conta como a mesma parcela;
  · termo, edital, minuta, parecer e plano repetem a cláusula → não valem como prova, só como regra.

NORMA: Decreto estadual 44.879/2014, art. 15, § 4º; Lei 13.019/2014, arts. 48 e 49. Indício, não acusação.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes._comum import con_ro
from compliance_agent.padroes._mrosc_comum import plano, tags_de_entidade, universo

ID = "parceria_parcela_sem_prova_de_execucao"

# Sobre texto normalizado (minúsculas, sem acento, espaço único).
_CLAUSULA = re.compile(r"terceira (parcela )?ficara condicionada a (comprovacao|apresentacao)")
_PERCENTUAL = re.compile(
    r"(correspond\w+ a|atingi\w+|execut\w+|execucao de|equivalente a|percentual de|utilizou)[^.;]{0,90}?"
    r"(?<!\d)\d{2}([.,]\d+)? ?%")
_PROVA = re.compile(
    r"prestac(ao|oes) de contas (parcial|parciais|da (1|primeira)|do (1|2|3|4|primeiro|segundo|terceiro|mes|period))|"
    r"(aprov\w+|analis\w+|apresent\w+)[^.;]{0,60}prestac(ao|oes) de contas|"
    r"prestac(ao|oes) de contas[^.;]{0,60}(aprovad|apresentad|analisad|encaminhad|entregue)|"
    r"extratos? bancari|relacao de pagamentos|demonstrativo d\w+ (execu|receita|despesa)|execucao fisico[- ]?financeira|"
    r"conciliacao bancaria")
# Documento que só repete a regra ou promete: não prova nada.
_FORA = re.compile(r"\btermo d|minuta|parecer|promo[cç]|edital|nota t[eé]cnica|estudo t[eé]c|refer[eê]ncia|"
                   r"conv[eê]nio n|plano de trab|di[aá]rio|publica|\blei\b|decreto|resolu|contrato|proposta", re.I)
_SALDO = re.compile(r"saldo (pendente |remanescente |restante )?(de r\$ ?[\d.,]+ (\([^)]*\) )?)?(referente a|da|de) "
                    r"(primeira|segunda|1a?|2a?) parcela")
_RELATORIO = re.compile(r"relat[oó]rio", re.I)
_DIAS_MESMA_PARCELA = 10
_DIAS_CAPTURA = 15   # último documento até 15 dias antes da OB: a liberação está na captura


def clausula(texto: str) -> str | None:
    t = C.norm(plano(texto))
    m = _CLAUSULA.search(t)
    return C.trecho(t, m.start(), m.end(), 160) if m else None


def prova(titulo: str, texto: str) -> str | None:
    """Prova de execução num documento de liberação. Quem cita a cláusula só prova se der o percentual medido."""
    if _FORA.search(titulo or ""):
        return None
    t = C.norm(plano(texto))
    if _CLAUSULA.search(t):
        t = re.sub(r"(no minimo,? )?(de )?65 ?%", " ", t)
        m = _PERCENTUAL.search(t)
    else:
        m = _PROVA.search(t) or _PERCENTUAL.search(t)
    return C.trecho(t, m.start(), m.end(), 60) if m else None


def parcelas(obs: list[dict], saldos: list = ()) -> list[dict]:
    """OB agrupadas em parcelas: [{data, valor, obs}] em ordem de pagamento. `saldos`: datas dos despachos que mandam
    pagar o saldo da parcela anterior — a OB seguinte a um deles completa a parcela, não abre outra."""
    out: list[dict] = []
    com_data = [(d, o) for o in obs if (d := C.data_br(o["data_emissao"]))]
    for d, o in sorted(com_data, key=lambda x: x[0]):
        if out and ((d - out[-1]["data"]).days <= _DIAS_MESMA_PARCELA or any(out[-1]["data"] < s <= d for s in saldos)):
            out[-1]["valor"] += float(o["valor"] or 0)
            out[-1]["obs"].append(o["numero_ob"])
        else:
            out.append({"data": d, "valor": float(o["valor"] or 0), "obs": [o["numero_ob"]]})
    return out


def _datados(pasta, man, sel) -> list[tuple]:
    """[(data, doc, texto)] pela numeração do SEI; documento sem data herda a maior data dos anteriores."""
    linhas = []
    for d in sel:
        m = re.search(r"\((\d{8,9})\)\s*$|\b(\d{8,9})\s*$", str(d.get("titulo") or ""))
        linhas.append((int(m[1] or m[2]) if m else 0, d, C.ler(pasta, man, d)))
    out, ultima = [], None
    for num, d, t in sorted(linhas, key=lambda x: x[0]):
        dt = C.data_do_atesto(t) if num else None
        ultima = max(filter(None, (ultima, dt)), default=None)
        out.append((dt or ultima, d, t))
    return out


def _processo(pasta, man, sel):
    cob, regra, provas, saldos, relatorios = {"parcerias_avaliadas": 1}, None, [], [], []
    linhas = _datados(pasta, man, sel)
    for dt, d, t in linhas:
        if regra is None and (c := clausula(t)):
            regra = f"{C.numero_doc(d)} — \"{c}\""
        if not dt:
            continue
        titulo = str(d.get("titulo") or "")
        if prova(titulo, t):
            provas.append(dt)
        if _RELATORIO.search(titulo) and not _FORA.search(titulo):
            relatorios.append(dt)
        if _SALDO.search(C.norm(plano(t))):
            saldos.append(dt)
    if not regra:
        return [], cob
    datas = [dt for dt, _, _ in linhas if dt]
    return [{"processo": C.processo(pasta.name), "grau": "medio", "prova": regra, "valor_pago_ob": None,
             "_provas": provas, "_saldos": saldos, "_relatorios": relatorios,
             "_ate": max(datas, default=None),
             "porque": ("Inocente avaliada: as contas podem correr em outro processo ou no CONVERJ. Pedir a prestação "
                        "de contas e o percentual executado antes de cada parcela a partir da terceira."),
             "fonte": "SEI (manifesto + texto) · OB SIAFE _ob_paga"}], {**cob, "com_a_clausula": 1}


def sem_prova(ps: list[dict], provas: list, ate) -> list[dict]:
    """Parcelas da 3ª em diante sem prova datada entre o pagamento anterior e o seu. Captura mais velha que o
    pagamento não diz nada: a parcela fica fora."""
    out = []
    for ant, p in zip(ps[1:], ps[2:]):
        if ate and (p["data"] - ate).days <= _DIAS_CAPTURA and not any(ant["data"] < d <= p["data"] for d in provas):
            out.append(p)
    return out


def _com_terceira_parcela(achados: list[dict], obs: dict[str, list[dict]]) -> list[dict]:
    out = []
    for a in achados:
        provas, ate = a.pop("_provas"), a.pop("_ate")
        saldos, relatorios = a.pop("_saldos"), a.pop("_relatorios")
        ps = parcelas(obs.get(a["processo"], []), saldos)
        sem = sem_prova(ps, provas, ate)
        if not sem:
            continue
        ant = {p["data"]: q["data"] for q, p in zip(ps, ps[1:])}
        nada = [p for p in sem if not any(ant[p["data"]] < d <= p["data"] for d in relatorios)]
        a["grau"], sem = ("medio", nada) if nada else ("fraco", sem)
        a["parcelas_pagas"] = len(ps)
        a["parcelas_sem_prova"] = len(sem)
        a["valor_sem_prova"] = round(sum(p["valor"] for p in sem), 2)
        a["prova"] += (f" · {len(ps)} parcelas pagas; {len(sem)} delas "
                       f"{'sem relatório nem contas' if nada else 'com relatório, mas sem contas'} no processo, "
                       f"R$ {C.fmt(a['valor_sem_prova'])} ("
                       + ", ".join(f"{p['obs'][0]} em {p['data']:%d/%m/%Y}" for p in sem[:3]) + ")")
        out.append(a)
    return out


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    if so is None:   # a cláusula já define a parceria: soma quem os títulos não revelam, mas recebe como entidade
        so = sorted({*universo(None, limite), *tags_de_entidade()})[: limite or None]
    achados, cob, _ = C.varrer_acervo(None, _processo, so=so)
    con = con_ro()
    try:
        obs = C.obs_pagas(con, [a["processo"] for a in achados]) if achados else {}
    finally:
        con.close()
    achados = _com_terceira_parcela(achados, obs)
    C.completar_com_ob(achados)
    cob["universo_definicao"] = "parcerias pelos títulos + processos com OB paga a entidade sem fins lucrativos"
    return C.resultado(ID, cob.get("parcerias_avaliadas", 0), cob, achados,
                       "data/sei_arquivo/*/manifest.json + texto; ob_orcamentaria_siafe (_ob_paga)")
