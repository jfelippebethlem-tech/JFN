# -*- coding: utf-8 -*-
"""Autorização do pagamento assinada depois de a Ordem Bancária já ter sido emitida.

ORIGEM (caso do vault): DER × Omega, SEI-330002/049477/2025: OB em 26/12/2025 e o despacho «AUTORIZO a liquidação da despesa, com o competente pagamento» (122670510)
em 13/01/2026. A mesma ordem trocada apareceu no Fundo Estadual de Saúde, onde o despacho cita a própria nota de liquidação: SEI-080001/014322/2024, despacho
91764443, de 27/01/2025, autoriza a execução da programação de desembolso da 2024NL09917; a OB 2024OB19013, de R$ 6.000.000,00, é de 19/12/2024.

SINAL: despacho com assinatura eletrônica em que a autoridade escreve «autorizo» a execução da programação de desembolso, a liquidação ou o pagamento.
  · forte = o despacho cita a nota de liquidação e a última OB paga dessa mesma NL é de 5 dias úteis antes ou mais;
  · medio = 3 ou 4 dias úteis; ou o despacho não cita NL, mas todas as OBs do processo saíram em até 10 dias, a última 3 dias úteis ou mais antes do primeiro «autorizo».
  · forte também = o aviso do banco nos autos (TED «lançado a débito em sua conta corrente») mostra que o dinheiro saiu antes do «autorizo», no dia anterior ou
    no mesmo dia, com o aviso impresso antes da hora da assinatura. Aqui um dia basta: é o débito, e não só a emissão da OB. Origem (perícia, 01/01/2027):
    IPEM, SEI-150014/001110/2026 (TED em 03/07, autorizo em 06/07/2026), 001861/2026 e 000921/2026 (aviso às 10:42, autorizo às 14:43 do mesmo dia).
    Acervo inteiro: fortes de 44 para 49, nenhum achado perdido; quatro entraram por esta prova (os três e 002249/2024, R$ 1.031.096,16) e um porque a pasta cresceu.
O fecho do despacho («Rio de Janeiro, 28 abril de 2026») datado de até o dia da última OB baixa um degrau e vai escrito na prova: o texto pode ter existido antes e
só a assinatura ter atrasado (SEI-080001/012707/2026, 130659696: fecho 28/04, OB 04/05, assinatura 14/05/2026).
Um ou dois dias úteis não acendem: é o tempo normal entre emitir a OB, assinar e enviar ao banco.
Vale o PRIMEIRO «autorizo» de cada NL: o despacho repetido não conta (SEI-080001/019314/2024, 90112792 e 90929082).
FORA (por código): autorização de compra, de adiantamento ou de cancelar a OB (SEI-330002/016847/2026, 140056913); despacho que só narra o autorizo de outro
(SEI-050001/001591/2025, 122250845); valor escrito mais de 20% distante de todas as OBs.
INOCENTES NÃO EXCLUÍDAS: autorização dada antes no próprio SIAFE ou por delegação, com o despacho só formalizando; OB emitida e enviada ao banco depois do despacho; assinatura
em lote; despacho redigido antes e assinado depois. O achado prova a ordem das datas, não pagamento indevido. Pedir a trilha da OB no SIAFE (emissão, assinatura digital do ordenador e envio ao banco).
Norma: Lei 4.320/1964 arts. 62 e 64; Lei estadual 287/1979 arts. 90 a 92; Decreto-Lei 200/1967 art. 80 (responsabilidade do ordenador).
"""
from __future__ import annotations

import re
from datetime import datetime

from compliance_agent.detectores.e2_prazos import dias_uteis
from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.prazo_edital_pncp import feriados

ID = "autorizo_depois_da_ob"
FORTE_DIAS, MEDIO_DIAS, JANELA_OB = 5, 3, 10      # os dois primeiros em dias úteis
_TIT = re.compile(r"autoriz|despacho de encaminhamento|solicita[çc][ãa]o de liquida|^\s*\d{7,9}\s*$", re.I)
_FORA = re.compile(r"minuta|publica|aquisi|anexo", re.I)
_AUTORIZO = re.compile(r"\bautorizo\b[^.]{0,140}(?:programac\w+ de desembolso|liquidac|pagamento)")
_NAO = re.compile(r"adiantamento|\b(?:ao|do|no|o|pelo|apos) autorizo\b|autorizo (?:do|da|de) |autorizo[^.]{0,60}(?:aquisic|cancelamento|anulac|estorno)")
_NL = re.compile(r"\b(20\d{2}nl\d{5})\b")
_VALOR = re.compile(r"r\$\s*((?:\d{1,3}\.)*\d{1,3},\d{2})")
_FECHO = re.compile(r"rio de janeiro\s*,\s*(\d{1,2})\s+(?:de\s+)?" + C.MES + r"\s+(?:de\s+)?(20\d{2})")      # o Fundo de Saúde escreve «28 abril de 2026»
_ASS = re.compile(r"assinado eletronicamente por .{3,160}?,?\s*em\s+(\d{2}/\d{2}/\d{4})(?:,? as (\d{2}:\d{2}))?")
_TIT_BANCO = re.compile(r"comprovante|aviso|transfer", re.I)
_BANCO = re.compile(r"\bdata (\d{2}/\d{2}/\d{4}) valor r\$ ?([\d.]+,\d{2}) d importe referente a ted\b.{0,400}?lancado a debito em sua conta")
_IMPRESSO = re.compile(r"\b(\d{2}/\d{2}/\d{4}) ?(\d{2}:\d{2}):\d{2}")
_PERTO_DA_OB = 0.02      # IPEM: TED de R$ 61.900,00 para a OB de R$ 61.001,00 (a diferença voltou uma semana depois)


def uteis(ini, fim) -> int:
    return dias_uteis(ini, fim, feriados(ini.year) | feriados(fim.year))


def ler(texto: str) -> dict | None:
    """{em, nls, valor} do despacho que autoriza o pagamento; `em` = primeira assinatura."""
    t = C.norm(texto)
    m = next((m for m in _AUTORIZO.finditer(t) if not _NAO.search(t[max(0, m.start() - 60):m.end()])), None)
    ass = [(d, h) for x, h in _ASS.findall(t) if (d := C.data_br(x)) and possivel(d)]
    dias = [d for d, _ in ass]
    if not m or not dias:
        return None
    perto = t[m.start():m.start() + 500]
    v = _VALOR.search(perto)
    fechos = [d for f in _FECHO.findall(t[m.start():]) if (d := C.data_ymd(f[2], C.mes_num(f[1]), f[0])) and d <= min(dias)]
    return {"em": min(dias), "hora": min(h for d, h in ass if d == min(dias)), "fecho": fechos[0] if fechos else None, "nls": {x.upper() for x in _NL.findall(perto)}, "valor": C.num(v[1]) if v else None}


def ler_debito(texto: str) -> dict | None:
    """{dia, valor, impresso} do aviso do banco de que a TED foi debitada na conta do órgão."""
    t = C.norm(texto)
    m, i = _BANCO.search(t), _IMPRESSO.search(t)
    if not m or not (dia := C.data_br(m[1])):
        return None
    return {"dia": dia, "valor": C.num(m[2]), "impresso": datetime.strptime(f"{i[1]} {i[2]}", "%d/%m/%Y %H:%M") if i else None}


def _ja_debitado(b: dict, d: dict) -> bool:
    """O débito é de antes do «autorizo»; no mesmo dia, só se o aviso foi impresso antes da hora da assinatura."""
    if b["dia"] != d["em"]:
        return b["dia"] < d["em"]
    i = b["impresso"]
    return bool(i and d["hora"] and i.date() == d["em"] and f"{i:%H:%M}" < d["hora"])


def _grau(base: str, d: dict, obs: list[dict]) -> str:
    """Fecho datado de até a última OB baixa um degrau."""
    escrito_antes = d.get("fecho") and d["fecho"] <= max(o["dia"] for o in obs)
    return {"forte": "medio", "medio": "fraco"}[base] if escrito_antes else base


def julgar(despachos: list[dict], obs: list[dict], debitos: list[dict] = ()) -> list[dict]:
    """[{grau, dias, despacho, obs}] de um processo. `obs` = OBs pagas com `nl`, `dia` e `valor`; `debitos` = avisos do banco."""
    if despachos and obs and (max(o["dia"] for o in obs) - min(o["dia"] for o in obs)).days <= JANELA_OB:
        d = min(despachos, key=lambda d: (d["em"], d["hora"]))
        for b in debitos:
            suas = [o for o in obs if abs(o["valor"] - b["valor"]) <= _PERTO_DA_OB * b["valor"]]
            if suas and _ja_debitado(b, d):
                return [{"grau": _grau("forte", d, [b]), "dias": uteis(b["dia"], d["em"]), "despacho": d, "obs": suas, "nl": None, "debito": b}]
    out, por_nl = [], {}
    for d in sorted(despachos, key=lambda d: d["em"]):
        for nl in d["nls"]:
            por_nl.setdefault(nl, d)
    for nl, d in por_nl.items():
        dela = [o for o in obs if o["nl"] == nl]
        if dela and (dias := uteis(max(o["dia"] for o in dela), d["em"])) >= MEDIO_DIAS:
            out.append({"grau": _grau("forte" if dias >= FORTE_DIAS else "medio", d, dela), "dias": dias, "despacho": d, "obs": dela, "nl": nl})
    if por_nl or not despachos or not obs:
        return out
    d, fim = min(despachos, key=lambda d: d["em"]), max(o["dia"] for o in obs)
    if (fim - min(o["dia"] for o in obs)).days > JANELA_OB or uteis(fim, d["em"]) < MEDIO_DIAS:
        return []
    if d["valor"] and not any(abs(o["valor"] - d["valor"]) <= 0.2 * d["valor"] for o in [*obs, {"valor": sum(o["valor"] for o in obs)}]):
        return []
    return [{"grau": _grau("medio", d, obs), "dias": uteis(fim, d["em"]), "despacho": d, "obs": obs, "nl": None}]


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    banco = [d for d in sel if not _TIT.search(str(d.get("titulo") or ""))]
    sel = [d for d in sel if _TIT.search(str(d.get("titulo") or ""))]
    ds = [{**r, "doc": C.numero_doc(d)} for d in sel if not _FORA.search(str(d.get("titulo") or "")) and (r := ler(C.ler(pasta, man, d, teto=20000)))]
    bs = [{**r, "doc": C.numero_doc(d)} for d in banco if ds and (r := ler_debito(C.ler(pasta, man, d, teto=6000)))]
    return ([{"processo": C.processo(pasta.name), "despachos": ds, "debitos": bs}] if ds else []), {"processos_com_autorizo_assinado": int(bool(ds))}


def _obs(processos: list[str]) -> dict[str, list[dict]]:
    con = C.con_ro()
    try:
        brutas = C.obs_pagas(con, processos)
    finally:
        con.close()
    return {p: [{"numero": o["numero_ob"], "nl": o["nl"], "valor": float(o["valor"] or 0), "dia": d} for o in os if (d := C.data_br(o["data_emissao"]))] for p, os in brutas.items()}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(re.compile(f"{_TIT.pattern}|{_TIT_BANCO.pattern}", re.I), _do_processo, so, limite)
    obs = _obs([b["processo"] for b in brutos]) if brutos else {}
    cob["processos_sem_ob"] = sum(1 for b in brutos if not obs.get(b["processo"]))
    achados = []
    for b in brutos:
        for r in julgar(b["despachos"], obs.get(b["processo"]) or [], b["debitos"]):
            deb = r.get("debito")
            d, fim = r["despacho"], max(o["dia"] for o in r["obs"])
            soma = round(sum(o["valor"] for o in r["obs"]), 2)
            achados.append({
                "processo": b["processo"], "grau": r["grau"], "dias_uteis_depois_da_ob": r["dias"], "valor_das_ob": soma,
                "fato": f"{b['processo']}|{r['nl'] or 'processo'}",
                "prova": (f"{deb['doc']}: aviso do banco, TED de R$ {C.fmt(deb['valor'])} debitada em {deb['dia']:%d/%m/%Y}"
                          + (f" (impresso {deb['impresso']:%d/%m às %H:%M})" if deb["impresso"] else "")
                          + f"; {d['doc']}: «autorizo» só assinado em {d['em']:%d/%m/%Y}" + (f", às {d['hora']}" if d["hora"] else "")
                          + f"; OB {', '.join(o['numero'] for o in r['obs'][:4])}, R$ {C.fmt(soma)}") if deb else (f"{d['doc']}: «autorizo» assinado em {d['em']:%d/%m/%Y}{', para a ' + r['nl'] if r['nl'] else ''}; OB {', '.join(o['numero'] for o in r['obs'][:4])}, "
                          f"a última em {fim:%d/%m/%Y}, R$ {C.fmt(soma)}: {r['dias']} dias úteis antes da autorização"
                          + (f"; o texto do despacho traz a data de {d['fecho']:%d/%m/%Y}" if d["fecho"] and d["fecho"] < d["em"] else "")),
                "porque": ("a ordem de pagamento é o despacho da autoridade; aqui ele veio depois da OB. Inocentes não excluídas: autorização anterior no SIAFE, OB enviada ao banco "
                           "só depois, assinatura em lote. Prova a ordem das datas, não pagamento indevido. Pedir a trilha da OB no SIAFE"),
                "fonte": "despacho de autorização nos autos (SEI) × OB do SIAFE"})
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_autorizo_assinado", 0), cob, achados, "data/sei_arquivo × SIAFE")
