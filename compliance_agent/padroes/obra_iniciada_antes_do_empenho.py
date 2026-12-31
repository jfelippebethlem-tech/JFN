# -*- coding: utf-8 -*-
"""Obra ou serviço com ordem de início anterior ao primeiro empenho do contrato.

ORIGEM (leitura dos autos, 26/12/2026): DER × LASC, SEI-330002/030655/2024 — ordem de início de 11/09/2025 (doc 116585074), primeiro
empenho de 16/09/2025, R$ 50.000,00, para medição de R$ 1.869.045,73 até 30/09. DER × ENEX, SEI-330002/027928/2025 — ordem de
01/10/2025 (doc 116843001), primeiro empenho de 14/10/2025. EMOP × LLX, SEI-330003/003231/2025 — boletim com início em
08/10/2025, empenho de 01/12/2025; EMOP × RR Fênix, SEI-330003/003243/2025 (122744810), início em 18/12/2025 e empenho em 29/12/2025.

DIFERE de `empenho_depois_da_medicao` (valor da medição igual à soma dos empenhos) e de `despesa_sem_previo_empenho` (confissão
nos autos): aqui se compara a DATA DE INÍCIO escrita pelo órgão com a data do primeiro empenho do processo do contrato.

SINAL: a peça de início (ordem, memorando, boletim de cadastramento, cronograma da EMOP, relatório de conclusão) traz a data, e o
empenho mais antigo do processo do contrato, mesmo que depois anulado, é posterior.
  · forte = mais de 3 dias e um credor só no processo;
  · medio = até 3 dias, ou mais de um credor;
  · fraco = início em janeiro ou fevereiro (abertura do orçamento).
SÓ JULGA O PROCESSO DO CONTRATO (o que tem contrato em `contratos_siga`): o de pagamento pode ter empenho próprio e tardio, com o do
contrato em outro lugar (FB Chaves, SEI-330003/002184/2025, empenho de 04/08/2025 em SEI-330003/001421/2025).
SÓ JULGA ONDE HÁ COBERTURA: `ne_siafe` falta por unidade e por ano (EMOP, DER e SEIOP: só 2025, medido 26/12/2026). A unidade tem de
ter empenho na base no mês do início e no mês do contrato; sem isso o processo sai no funil, nunca como «sem empenho».
EXPLICAÇÕES INOCENTES: empenho do contrato em outro processo; data do boletim é só o marco do prazo; ordem de início retificada.
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent.padroes import _aditivos_comum as C

ID = "obra_iniciada_antes_do_empenho"
FOLGA_DIAS, MIN_NE_NO_MES = 3, 5
_RE_TIT = re.compile(r"ordem\s+de\s+in[ií]cio|in[ií]cio\s+d[eoa]s?\s+(?:servi|obra)|boletim|cadastr|cronograma|conclus[ãa]o\s+d[ea]\s+obra", re.I)
_D = r"(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b"
_RE_INICIO = [re.compile(x, re.I) for x in (
    _D + r"\s+\d{1,2}/\d{1,2}/\d{2,4}\s+(?:-?\d{1,3},\d{2}\s*%\s*)?DATA DE IN[IÍ]CIO\s+DATA DE T[EÉ]RMINO",      # o mesmo boletim, no PDF nativo: as datas vêm antes do rótulo
    r"DATA DE IN[IÍ]CIO\s+DATA DE T[EÉ]RMINO.{0,40}?" + _D,                       # boletim de cadastramento da EMOP
    r"Obra iniciada\W+" + _D,                                                    # relatório de conclusão da EMOP
    r"\bIN[IÍ]CIO\s*\.{2,}\s*:\s*" + _D,                                         # cronograma da EMOP
    r"DATA DE IN[IÍ]CIO(?: D[AO]S? (?:OBRAS?|SERVI[ÇC]OS?))?\s*:\s*" + _D,
    r"\bIN[IÍ]CIO\s*:\s*" + _D,                                                  # memorando do DER
    r"dar in[ií]cio\b[^.]{0,80}?\ba partir de\s+" + _D)]
_RE_PROCESSO = re.compile(r"\d{6}\s*/\s*[\d.]{1,7}\s*/\s*20\d{2}")
_RE_OBRA_EMOP = re.compile(r"C\.\s*OBRA\s*\.*\s*:\s*(\d{6})\.\d\s*/\s*(\d{2})\b", re.I)    # «001421.0/25» = SEI-330003/001421/2025


def _dia(s: str | None) -> date | None:
    try:
        d, m, a = map(int, (s or "")[:10].split("/"))
        return date(a, m, d)
    except ValueError:
        return None


def _iso(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def inicio_declarado(texto: str) -> date | None:
    """Data de início escrita na peça. Data impossível (OCR) = None: não se adivinha dígito."""
    t = re.sub(r"\s+", " ", texto or "")
    for rx in _RE_INICIO:
        if m := rx.search(t):
            d, mes, a = map(int, m.groups())
            try:
                return date(a + 2000 if a < 100 else a, mes, d)
            except ValueError:
                return None
    return None


def processos_citados(texto: str) -> list[str]:
    """Processos escritos na peça, o da obra no código da EMOP primeiro."""
    emop = [f"330003/{n}/20{a}" for n, a in _RE_OBRA_EMOP.findall(texto or "")]
    return emop + [k for x in _RE_PROCESSO.findall(texto or "") if (k := C.chave_processo(re.sub(r"(?<=\d)\.(?=\d)", "", x)))]


def primeiro_empenho(linhas: list[dict]) -> dict | None:
    """O mais antigo contabilizado. Vale o que foi anulado depois: naquele dia havia empenho."""
    v = [{**r, "dia": d} for r in linhas if r["status"] == "Contabilizado" and r["tipo"] != "Anulação" and (d := _dia(r["data"]))]
    return min(v, key=lambda r: (r["dia"], r["numero"])) if v else None


def coberta(ne_no_mes: dict[tuple[str, int, int], int], ug: str, dia: date) -> bool:
    return ne_no_mes.get((ug, dia.year, dia.month), 0) >= MIN_NE_NO_MES


def julgar(inicio: date, linhas: list[dict], contrato: date, ne_no_mes: dict[tuple[str, int, int], int]) -> tuple[str, dict | None]:
    """(grau ou motivo de ficar fora, primeiro empenho). Função pura."""
    ne = primeiro_empenho(linhas)
    if not ne:
        return "sem_empenho_na_base", None
    if not coberta(ne_no_mes, ne["ug"], inicio) or not coberta(ne_no_mes, ne["ug"], contrato):
        return "sem_cobertura", ne
    if ne["dia"] <= inicio:
        return "empenho_previo", ne
    if inicio.month <= 2:
        return "fraco", ne
    um_credor = len({r["credor"] for r in linhas}) == 1
    return ("forte" if (ne["dia"] - inicio).days > FOLGA_DIAS and um_credor else "medio"), ne


def _base() -> tuple[dict[str, list[dict]], dict[tuple[str, int, int], int], dict[str, date]]:
    ne: dict[str, list[dict]] = {}
    mes: dict[tuple[str, int, int], int] = {}
    contrato: dict[str, date] = {}
    con = C.con_ro()
    try:
        for num, ug, dt, v, proc, st, tipo, cred in con.execute(
                "SELECT numero, ug_emitente, data_emissao, valor, processo, status, tipo_alt, credor FROM ne_siafe"):
            if d := _dia(dt):
                mes[(ug, d.year, d.month)] = mes.get((ug, d.year, d.month), 0) + 1
            if k := C.chave_processo(proc):
                ne.setdefault(k, []).append({"numero": num, "ug": ug, "data": dt or "", "valor": float(v or 0), "status": st,
                                             "tipo": tipo or "", "credor": re.sub(r"\D", "", str(cred or ""))})
        for proc, dt in con.execute("SELECT processo, COALESCE(NULLIF(data_assinatura, ''), data_contratacao) FROM contratos_siga"):
            k, d = C.chave_processo(proc), _dia(dt) or _iso(dt)
            if k and d:
                contrato[k] = min(d, contrato.get(k, d))
    finally:
        con.close()
    return ne, mes, contrato


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    ne, mes, contratos = _base()
    funil = dict.fromkeys(("processos", "com_peca", "com_inicio", "sem_contrato_na_base", "sem_empenho_na_base", "sem_cobertura", "empenho_previo", "achados"), 0)
    funil["processos"] = len(idx)
    vistos: dict[str, tuple] = {}
    for tag, p in idx.items():
        pecas = [d for d in p["docs"] if not d.get("alheio") and _RE_TIT.search(d["titulo"] or "")]
        funil["com_peca"] += bool(pecas)
        for d in pecas:
            t = C.ler(d, 15000)
            if not (inicio := inicio_declarado(t)):
                continue
            citados = [*processos_citados(t), C.chave_de_tag(tag)]
            chave = next((k for k in citados if k in contratos), citados[0])
            # a mesma obra tem a ordem em cada medição: fica a data mais recente, a mais favorável ao órgão
            if chave not in vistos or inicio > vistos[chave][0]:
                vistos[chave] = (inicio, d, p["fonte"])
    funil["com_inicio"] = len(vistos)
    achados = []
    for chave, (inicio, d, fonte) in vistos.items():
        if chave not in contratos:
            funil["sem_contrato_na_base"] += 1
            continue
        grau, e = julgar(inicio, ne.get(chave, []), contratos[chave], mes)
        if grau in funil:
            funil[grau] += 1
            continue
        funil["achados"] += 1
        dias = (e["dia"] - inicio).days
        achados.append(C.achado(
            chave, grau,
            prova=(f"doc {d['i']} ({d['titulo'][:60]}) — início em {inicio:%d/%m/%Y}; primeiro empenho {e['numero']}, "
                   f"de {e['dia']:%d/%m/%Y}, {dias} dia(s) depois"),
            porque=("O órgão deu início à obra ou ao serviço antes de empenhar (Lei 4.320/1964, art. 60). "
                    "Conferir se há empenho do contrato em outro processo e se a data de início foi retificada."),
            fonte=f"peça de início ({fonte}) × nota de empenho (SIAFE)", inicio=inicio.isoformat(), empenho=e["numero"], dias=dias))
    return C.resultado(ID, funil["com_inicio"], {"nota": "só julga unidade e mês com empenho em ne_siafe; o resto está no funil"}, achados, funil)
