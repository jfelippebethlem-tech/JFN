# -*- coding: utf-8 -*-
"""CRONOLOGIA DO ATO — a data escrita DENTRO da peça, não a da juntada.

`cadeia_processo` afere a ordem legal pela data do TÍTULO ou, na falta, pelo ID do documento no SEI — que mede
quando a peça foi JUNTADA. A fraude de calendário mais eloquente não aparece aí. Caso que originou o módulo
(SEEDUC × EUREKA, Contrato 39/2024, R$ 125.949.837,44, lido em 25/09/2026):

    30/12/2024 20:18  contrato assinado            (dotação "do corrente exercício de 2024")
    31/12/2024        NL 2024NL26909 — "passivo reconhecido e LIQUIDADO", valor integral
    08/01/2025 12:57  ordem de fornecimento (e-mail, "considerando a publicação")
    08/01/2025 14:56  NF 1.780 pelo valor integral
    08/01/2025        conferência, aceite e atesto de todo o material

Pelo ID do SEI a NL (91016913) vem DEPOIS da NF (90442592) — "em ordem". Pela data de emissão escrita na NL, a
liquidação é 8 dias ANTERIOR à ordem de fornecimento: liquidou-se o que ainda não tinha sido pedido. A Nota
Patrimonial "de 31/12/24" cita o processo SEI-…/2025, que não existia em 2024 — o documento foi gerado com data
retroativa no período de encerramento do exercício.

CORREÇÃO (revisão de 13/11/2026, aplicada em 26/12/2026): a leitura acima estava ERRADA. No encerramento do exercício o
SIAFE data o documento em 31/12, mas o rodapé diz quando ele foi feito: «Emitido/contabilizado por … em 09/01/25». A
liquidação da Eureka veio um dia DEPOIS da ordem. Vale a data do rodapé (88 de 88 NL/NP medidas o trazem); sem ele, um
31/12 não sustenta 🔴. O que sobra é o exercício: fato de 2025 liquidado em 2024.

Regras (todas determinísticas; cada achado cita as duas peças e as duas datas):
  • liquidacao_antes_da_entrega — NL emitida antes da NF, da ordem ou do aceite (Lei 4.320/1964, art. 63, §2º:
    a liquidação se baseia nos comprovantes da entrega). 🔴
  • liquidada_no_exercicio_anterior — lançada em janeiro com data de 31/12, e a ordem ou o aceite também são do ano
    novo: despesa de um exercício apropriada no outro (Lei 4.320/1964, arts. 35 e 36). 🟡
  • ato_anterior_ao_processo — NL/NP/NE com lançamento anterior à CRIAÇÃO do processo que a contém (data do
    catálogo público). 🔴 — só quando a data de criação é conhecida.
  • conferencia_antes_da_ordem — termo de recebimento com conferência ANTERIOR à ordem de fornecimento: ou o
    material chegou antes de ser pedido, ou o termo foi copiado sem nova conferência. 🟡
  • entrega_no_dia_da_ordem — NF e aceite no MESMO dia da ordem. Sozinho não é irregular (estoque pronto); é o
    que dá peso aos outros. 🟡 (atributo)

HONESTIDADE: data que não se lê não vira cronologia (INDISPONÍVEL ≠ 0). Peça ausente é lacuna, não inversão.
Indício a verificar nos autos; presunção de legitimidade.
"""
from __future__ import annotations

import re
from datetime import date

_D4 = r"(\d{2})/(\d{2})/(\d{4})"


def _dt(d: str, m: str, a: str) -> date | None:
    a = int(a)
    if a < 100:
        a += 2000
    if not 2000 <= a <= 2035:          # OCR: "27/08/7024", "31/03/2625" viraram 1.826.177 dias de inversão
        return None
    try:
        return date(a, int(m), int(d))
    except ValueError:
        return None


def _primeira(rx: re.Pattern, texto: str) -> date | None:
    m = rx.search(texto or "")
    return _dt(*m.groups()) if m else None


# NL do SIAFE: "…\n2024NL26909\n31/12/24" (número do documento e, logo abaixo, a emissão)
_RX_NL = re.compile(r"\b20\d{2}NL\d+\s*\n\s*(\d{2})/(\d{2})/(\d{2,4})\b")
# rodapé do SIAFE com a data REAL do lançamento; o leitor de PDF às vezes separa letra por letra
_RX_CONTAB = re.compile(r"\s*".join("contabilizadopor") + r".{0,160}?e\s*m\s*(\d\s*\d)\s*/\s*(\d\s*\d)\s*/\s*(\d\s*\d(?:\s*\d\s*\d)?)", re.I | re.S)
# NF-e (DANFE / consulta): "DATA DA EMISSÃO\n08/01/2025" · "Data de Emissão\n08/01/2025 14:56" · "EMISSÃO: 08/01/2025"
_RX_NF = re.compile(r"(?:data\s+d[ae]\s+emiss[ãa]o|\bemiss[ãa]o:)\s*\n?\s*" + _D4, re.I)
# ordem de fornecimento: planilha "Data da Emissão | 2025-01-28" · e-mail "Data Qua, 08/01/2025 12:57"
_RX_OF_ISO = re.compile(r"data\s+da\s+emiss[ãa]o\s*\|\s*(\d{4})-(\d{2})-(\d{2})", re.I)
# ordem saída de planilha: «Data da Emissão 3/6/2025» é mês/dia
_RX_OF_PLAN = re.compile(r"data\s+da\s+emiss[ãa]o\s*\|?\s*(\d{1,2})/(\d{1,2})/(\d{4})\b", re.I)
_RX_OF_MAIL = re.compile(r"^\s*Data\s+\w{3},?\s+" + _D4, re.I | re.M)
_RX_CONF = re.compile(r"data\s+de\s+confer[êe]ncia:\s*" + _D4, re.I)
_RX_ACEITE = re.compile(r"data\s+(?:do\s+)?aceite:\s*" + _D4, re.I)

_T_NL = re.compile(r"nota\s+de\s+liquida|\b20\d{2}NL\d+", re.I)
_T_NF = re.compile(r"nota\s+fiscal|\bnf-?e?\b|\bnfs-?e\b|danfe", re.I)
_T_OF = re.compile(r"ordem[\s_]+(?:de[\s_]+)?(?:fornecimento|servi[çc]o|in[íi]cio|execu[çc][ãa]o)", re.I)
_T_REC = re.compile(r"termo\s+de\s+recebimento|relat[óo]rio\s+de\s+fiscaliza|atestado\s+de\s+recebimento", re.I)
_T_PATRIM = re.compile(r"nota\s+patrimonial|\b20\d{2}NP\d+|nota\s+de\s+empenho|\b20\d{2}NE\d+", re.I)
_RX_NP = re.compile(r"\b20\d{2}N[PE]\d+\s*\n\s*(\d{2})/(\d{2})/(\d{2,4})\b")


# chave de acesso da NF-e: UF, ano e mês da emissão, CNPJ, modelo 55
_RX_CHAVE = re.compile(r"\b\d{2}(\d{2})\s?(\d{2})(?:\s?\d){14}\s?5\s?5")


def _data_da_nota(x: str) -> date | None:
    """Emissão da NF; None quando a leitura não se sustenta (data futura ou fora do mês da chave: OCR, «10/08/2028»)."""
    ds = [d for m in _RX_NF.finditer(x) if (d := _dt(*m.groups())) and d <= date.today()]
    if c := _RX_CHAVE.search(x):
        ds = [d for d in ds if (d.year - 2000, d.month) == (int(c[1]), int(c[2]))]
    return min(ds, default=None)


def _data_da_ordem(x: str) -> date | None:
    if m := _RX_OF_ISO.search(x):
        return _dt(m.group(3), m.group(2), m.group(1))
    if m := _RX_OF_PLAN.search(x):
        a, b, ano = m.groups()
        if a.startswith("0") or b.startswith("0"):
            return _dt(a, b, ano)
        return min((d for d in (_dt(a, b, ano), _dt(b, a, ano)) if d), default=None)      # na dúvida, a que menos acusa
    return _primeira(_RX_OF_MAIL, x)


def _lancamentos(rx: re.Pattern, x: str) -> list[tuple[date, date | None]]:
    """[(data do documento, data real do lançamento ou None)] de cada NL/NP/NE da peça."""
    ms = list(rx.finditer(x))
    out = []
    for m, prox in zip(ms, ms[1:] + [None]):
        if (dd := _dt(*m.groups())):
            c = _RX_CONTAB.search(x, m.end(), prox.start() if prox else len(x))
            out.append((dd, _dt(*(re.sub(r"\s", "", g) for g in c.groups())) if c else None))
    return out


def datas_do_processo(docs: list[dict]) -> dict:
    """{marco: [(data, titulo)]} lido do TEXTO de cada peça. `docs`: [{titulo, tipo, texto}]."""
    out: dict[str, list] = {"liquidacao": [], "nota_fiscal": [], "ordem": [], "conferencia": [], "aceite": [],
                            "patrimonial": [], "encerramento": [], "sem_lancamento": [], "ordem_sem_data": [], "nota_sem_data": []}
    for d in docs or []:
        t = str(d.get("titulo") or "")
        x = str(d.get("texto") or "")
        tipo = str(d.get("tipo") or "")
        if _T_NL.search(t) or tipo == "nota_liquidacao":
            for dd, real in _lancamentos(_RX_NL, x):
                out["liquidacao"].append((max(dd, real) if real else dd, t))
                if real and real.year > dd.year:
                    out["encerramento"].append((dd, t))
                elif not real and (dd.month, dd.day) == (12, 31):
                    out["sem_lancamento"].append((dd, t))
        elif _T_NF.search(t) or tipo == "nota_fiscal":
            dd = _data_da_nota(x)
            out["nota_fiscal" if dd else "nota_sem_data"].append((dd or date.max, t))
        if _T_OF.search(t) or tipo == "ordem_inicio":
            dd = _data_da_ordem(x)
            out["ordem" if dd else "ordem_sem_data"].append((dd or date.max, t))
        if _T_REC.search(t) or tipo in ("aceite", "fiscalizacao"):
            if (dd := _primeira(_RX_CONF, x)):
                out["conferencia"].append((dd, t))
            if (dd := _primeira(_RX_ACEITE, x)):
                out["aceite"].append((dd, t))
        if _T_PATRIM.search(t):
            for dd, real in _lancamentos(_RX_NP, x):
                out["patrimonial"].append((max(dd, real) if real else dd, t))
    return out


def _fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _citam_o_processo(docs: list[dict], numero: str) -> set[str]:
    """Títulos das peças orçamentárias (NL/NP/NE) cujo TEXTO cita o número deste processo."""
    m = re.search(r"(\d{6})/(\d{6})/(\d{4})", numero or "")
    if not m:
        return set()
    # «SEI-…/2024 / pg.» é o carimbo que o SEI põe em toda página, não o empenho citando o processo
    rx = re.compile(rf"{m[1]}\D{{0,2}}{m[2]}\D{{0,2}}{m[3]}(?!\s*/\s*pg)")
    return {str(d.get("titulo")) for d in docs or []
            if (_T_NL.search(str(d.get("titulo") or "")) or _T_PATRIM.search(str(d.get("titulo") or "")))
            and rx.search(str(d.get("texto") or ""))}


def analisar(docs: list[dict], *, criado_em: date | None = None, numero_processo: str = "") -> dict:
    """Veredito RESOLVIDO: {grau, achados[], datas, resumo, ressalva}.

    `criado_em`: data de criação do processo (catálogo público), quando conhecida. Sem ela, o limite EXATO é o
    ano do número do processo — mas só vale contra peça que CITA o próprio processo no texto (um processo de 2025
    pode juntar anexos legítimos de 2024; a NL que diz "Processo SEI-…/2025" não pode ser de 2024)."""
    dt = datas_do_processo(docs)
    if not criado_em and (m := re.search(r"/(\d{4})\b", numero_processo or "")):
        citam = _citam_o_processo(docs, numero_processo)
        piso = date(int(m[1]), 1, 1)
        retro = [(d, t) for d, t in dt["liquidacao"] + dt["patrimonial"] if t in citam and d < piso]
        if retro:
            d0, t0 = min(retro)
            criado_em, _limite = piso, t0
    achados: list[dict] = []
    # 🔴 NL antes da ORDEM: a ordem precede tudo — liquidou-se o que nem tinha sido pedido. Comparar a 1ª NL com
    # a 1ª NF confundia MESES em serviço contínuo com várias NLs (030002/000307/2025: NF do 1º mês sem data lida).
    # «a 1ª ordem» e «a 1ª nota» só existem quando todas têm data: 150016/040531/2026 tem 80 ordens e uma só com data
    todas_ordens, todas_notas = not dt["ordem_sem_data"], not dt["nota_sem_data"]
    if dt["liquidacao"] and dt["ordem"] and todas_ordens:
        nl_d, nl_t = min(dt["liquidacao"])
        o_d, o_t = min(dt["ordem"])
        if nl_d < o_d:
            achados.append({
                "tipo": "liquidacao_antes_da_ordem", "grau": "amarelo" if (nl_d, nl_t) in dt["sem_lancamento"] else "vermelho",
                "fundamento": "Lei 4.320/1964, art. 63, §2º — a liquidação se baseia nos comprovantes da entrega",
                "diz": (f"A liquidação ({nl_t}) foi emitida em {_fmt(nl_d)}, {(o_d - nl_d).days} dia(s) ANTES da "
                        f"ordem de fornecimento/serviço ({o_t}, {_fmt(o_d)}): liquidou-se o que ainda não tinha "
                        "sido pedido — ou a NL foi datada retroativamente."),
                "pecas": [nl_t, o_t]})
    if dt["encerramento"] and todas_ordens:
        e_d, e_t = min(dt["encerramento"])
        fato = min((x for k in ("ordem", "conferencia", "aceite") for x in dt[k]), default=None)
        if fato and fato[0].year > e_d.year:
            real = min(d for d, t in dt["liquidacao"] if t == e_t)
            achados.append({
                "tipo": "liquidada_no_exercicio_anterior", "grau": "amarelo",
                "fundamento": "Lei 4.320/1964, arts. 35 e 36 — a despesa pertence ao exercício em que ocorreu",
                "diz": (f"{e_t} foi lançada em {_fmt(real)} com data de {_fmt(e_d)}, mas a ordem ou o recebimento mais antigo "
                        f"dos autos é de {_fmt(fato[0])} ({fato[1]}): despesa de {fato[0].year} liquidada no exercício de {e_d.year}."),
                "pecas": [e_t, fato[1]]})
    # 🟡 NL antes da NF: só num ÚNICO ciclo — toda NF legível posterior à ÚLTIMA NL. Em serviço contínuo com
    # faturamento de dezembro emitido em janeiro (SEGOV × PRIME, 420001/000112/2025) é lançamento por competência
    # no encerramento do exercício: conferir se o fato ocorreu no exercício, não acusar.
    if dt["liquidacao"] and dt["nota_fiscal"] and todas_notas and not any(a["tipo"] == "liquidacao_antes_da_ordem" for a in achados):
        nl_max, nl_t = max(dt["liquidacao"])
        nf_min, nf_t = min(dt["nota_fiscal"])
        if nl_max < nf_min:
            achados.append({
                "tipo": "liquidacao_antes_da_nf", "grau": "amarelo",
                "fundamento": "Lei 4.320/1964, art. 63, §2º, III — comprovante da entrega; conferir a competência",
                "diz": (f"Toda liquidação (a última: {nl_t}, {_fmt(nl_max)}) é anterior à primeira nota fiscal "
                        f"({nf_t}, {_fmt(nf_min)}). Em serviço contínuo pode ser lançamento por competência no "
                        "encerramento do exercício; em compra, é liquidação sem documento fiscal."),
                "pecas": [nl_t, nf_t]})
    if criado_em:
        citam = _citam_o_processo(docs, numero_processo) if numero_processo else None
        retro = [(d, t) for d, t in dt["liquidacao"] + dt["patrimonial"]
                 if d < criado_em and (citam is None or t in citam)]
        if retro:
            d0, t0 = min(retro)
            achados.append({
                "tipo": "ato_anterior_ao_processo",
                "grau": "vermelho" if any(a["tipo"] == "liquidacao_antes_da_ordem" for a in achados) else "amarelo",
                "fundamento": ("data retroativa — o SIAFE aceita lançamento com data de 31/12 no encerramento do "
                               "exercício, o que só é legítimo se o FATO ocorreu no exercício"),
                "diz": (f"{t0} traz emissão em {_fmt(d0)} e cita no próprio texto o processo {numero_processo or ''}"
                        f", que não existia antes de {_fmt(criado_em)}: o documento foi gerado depois, com data "
                        "anterior.").replace(" o processo ,", " este processo,"),
                "pecas": [t0]})
    if dt["conferencia"] and dt["ordem"] and todas_ordens:
        c_d, c_t = min(dt["conferencia"])
        o_d, o_t = min(dt["ordem"])                     # com várias ordens, a 1ª: conferir o lote 1 antes da ordem 2 é normal
        if c_d < o_d:
            achados.append({
                "tipo": "conferencia_antes_da_ordem", "grau": "amarelo",
                "fundamento": "Lei 14.133/2021, art. 140 — recebimento após a execução do que foi pedido",
                "diz": (f"O termo de recebimento ({c_t}) registra conferência em {_fmt(c_d)}, antes da ordem de "
                        f"fornecimento ({o_t}, {_fmt(o_d)}): o material chegou antes de ser pedido, ou o termo foi "
                        "copiado de outra entrega sem nova conferência."),
                "pecas": [c_t, o_t]})
    if dt["ordem"] and dt["nota_fiscal"] and dt["aceite"]:
        o_d = min(d for d, _ in dt["ordem"])
        if any(d == o_d for d, _ in dt["nota_fiscal"]) and any(d == o_d for d, _ in dt["aceite"]):
            achados.append({
                "tipo": "entrega_no_dia_da_ordem", "grau": "amarelo",
                "fundamento": "atributo — dá peso aos demais; sozinho não é irregular (estoque pronto)",
                "diz": f"Ordem, nota fiscal e aceite no mesmo dia ({_fmt(o_d)}).",
                "pecas": []})
    datas = {k: [(_fmt(d), t) for d, t in sorted(v)] for k, v in dt.items() if v and "sem_" not in k}
    ressalva = _RESSALVA
    if not (todas_ordens and todas_notas):
        ressalva += (f" Sem data legível: {len(dt['ordem_sem_data'])} ordem(ns) e {len(dt['nota_sem_data'])} nota(s) fiscal(is); "
                     "a comparação com a primeira delas não foi feita.")
    if not datas:
        return {"grau": "nao_aplicavel", "achados": [], "datas": {},
                "resumo": "Nenhuma data de ato legível nas peças de despesa — a cronologia não é avaliável aqui.",
                "ressalva": ressalva, "fonte": "cronologia_do_ato (determinístico/offline)"}
    grau = "vermelho" if any(a["grau"] == "vermelho" for a in achados) else (
        "amarelo" if achados else "verde")
    return {"grau": grau, "achados": achados, "datas": datas,
            "resumo": ("; ".join(a["diz"] for a in achados) if achados
                       else "Datas dos atos de despesa em ordem compatível (ordem → NF/aceite → liquidação)."),
            "ressalva": ressalva, "fonte": "cronologia_do_ato (determinístico/offline)"}


_RESSALVA = ("datas lidas do TEXTO das peças (emissão da NL/NF, da ordem, conferência/aceite); OCR pode errar um "
             "dígito — conferir no documento. Indício a verificar nos autos, nunca prova; presunção de legitimidade.")


def docs_do_arquivo(dir_processo) -> list[dict]:
    """[{titulo, tipo, texto}] de `data/sei_arquivo/<proc>/` (manifesto + textos)."""
    import json
    from pathlib import Path
    d = Path(dir_processo)
    try:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    out = []
    for x in man.get("docs") or []:
        if not isinstance(x, dict) or not x.get("texto"):
            continue
        try:
            txt = (d / x["texto"]).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        out.append({"titulo": x.get("titulo"), "tipo": x.get("tipo"), "texto": txt})
    return out
