# -*- coding: utf-8 -*-
"""Despesa realizada sem prévio empenho (Lei 4.320/64, art. 60: "É vedada a realização de despesa sem prévio empenho").

ORIGEM (perícias integrais 18/11/2026): INEA × Cobrape (SEI-070002/004386/2024 e 004385/2024) — "JUSTIFICATIVA DE
DESPESAS SEM PREVIO EMPENHO ... está sendo efetuado sem seu prévio empenho"; INEA × Lytoranea (006459/2024) e RJL2
(023359/2024: "pois no período não existia o prévio empenho"); SEEDUC × Cesgranrio (030001/047970/2026: NE original
2026NE08145 de 14/05/2026 × NF de 04/05/2026); SEEDUC × Estudo Play e Casa Civil × MRC (NE de reforço após a NF).

TRÊS SINAIS:
  (a) CONFISSÃO nos autos (forte): a própria administração escreve que a despesa foi/está sendo feita sem prévio
      empenho ("justificativa de despesa(s) sem prévio empenho", "efetuad[ao]/realizad[ao]/executad[ao] sem (seu)
      prévio empenho", "não existia/havia o prévio empenho"). EXCLUÍDO o texto NORMATIVO — "é vedada a realização de
      despesa sem prévio empenho", "o art. 60 veda…" (parecer e CI citando a lei), medido 18/11/2026 como a maior parte
      das ocorrências literais no acervo.
  (b) NE ORIGINAL posterior à NF (medio): nota de empenho ORIGINAL juntada no processo emitida depois da emissão da
      nota fiscal do mesmo exercício. Reforço posterior à NF NÃO acende sozinho (o original pode cobrir a despesa) —
      só se o original citado estiver nos autos e também for posterior.
  (c) PERÍODO DECLARADO NA PRÓPRIA NE (medio; fraco se outra NE original dos autos é anterior ao fim do período): a observação da NE original diz
      a competência, e ela terminou antes da emissão. 31/12/2026: a perícia achava isso processo a processo (SEI-310003/000068/2026: água de
      janeiro, NE de 10/02/2026). Só bem, serviço, diária ou obra (339x/449x): fora repasse, folha, exercício anterior e indenização de TAC, que
      tem regra própria. «Rio de Janeiro», data de decreto e de resolução não são competência: o mês precisa vir anunciado.
EXPLICAÇÕES INOCENTES: NE global/estimativa emitida em outro processo (contrato) — por isso (b) exige a NE original
juntada e nunca usa a ausência de NE como prova; reconhecimento de dívida de exercício anterior (art. 37 da L4.320)
é rito próprio — registrado se o texto o cita.
"""
from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.sei.acervo_texto import sem_etiqueta

ID = "despesa_sem_previo_empenho"
_PRE = re.compile(rb"pr[\xc3][\xa9a]vio\s+empenho|previo\s+empenho|PR[\xc3][\x89E]VIO\s+EMPENHO|PREVIO\s+EMPENHO", re.I)
_RE_CONFISSAO = re.compile(
    r"justificativa\s+(?:de\s+|para\s+(?:a\s+)?)?(?:realiza[çc][ãa]o\s+de\s+)?despesas?\s+sem\s+(?:o\s+)?pr[ée]vio\s+empenho|"
    r"(?:efetuad|realizad|executad|prestad|feit)[oa]s?\s+sem\s+(?:o\s+|seu\s+|a\s+emiss[ãa]o\s+d[eo]\s+)?pr[ée]vio\s+empenho|"
    r"n[ãa]o\s+(?:existia|havia|houve)\s+(?:o\s+)?pr[ée]vio\s+empenho", re.I)
_RE_NORMATIVO = re.compile(r"vedad|\bveda\b|proib|n[ãa]o\s+(?:ser[áa]|poder[áa]|se\s+admite)|art(?:igo)?\.?\s*60|"
                           r"4\.?320", re.I)
_RE_TIT_NF = re.compile(r"nota\s+fiscal|\bNF|DANFE|NFS-?e", re.I)
_RE_TIT_NE = re.compile(r"nota\s+de\s+empenho|\bNE\b", re.I)
_RE_NF_DATA = re.compile(r"(?:data\s+(?:e\s+hora\s+)?d[ae]\s+emiss[ãa]o|emiss[ãa]o)\s*:?\s*(\d{2}/\d{2}/\d{4})", re.I)
_RE_NE = re.compile(r"(\d{4})NE(\d{3,6})\s*\n?\s*(\d{2})[/-](\d{2})[/-](\d{2,4})")
_RE_REFORCO_DE = re.compile(r"refor[çc]o\s*:?\s*(\d{4}NE\d{3,6})", re.I)


_MES = {m: i + 1 for i, m in enumerate("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split())}
_MES3 = {m[:3]: i for m, i in _MES.items()}
_M, _M3 = "|".join(_MES) + "|marco", "|".join(_MES3)
_UM = rf"(?:(?:{_M})(?!\s*/\s*RJ)|(?:{_M3})(?=[/-]\d)|(?:0?[1-9]|1[0-2])(?=/20\d\d))(?:\s*(?:/|de|-)?\s*(?:20\d\d|\d\d)\b)?"
_RE_COMPETENCIA = re.compile(
    r"(?:compet[eê]ncias?|m[eê]s(?:es)?|per[ií]odo|refer[eê]n(?:te|cia)|\bref\.?|relativ[oa]s?)\s*:?\s*(?:(?:ao?s?|à|de|do|da|em)\s+)?"
    r"(?:(?:compet[eê]ncias?|m[eê]s(?:es)?|per[ií]odo|fatura|parcela)\s*:?\s*)?(?:de\s+|do\s+)?(?:\d\d?\s*(?:a|à|e|até)\s*(\d\d?)\s*(?:de|/)\s*)?"
    rf"({_UM}(?:\s*(?:,|e|a|à|até|/|-|;)\s*(?:o\s+m[eê]s\s+de\s+)?{_UM}){{0,11}})", re.I)
_RE_UM = re.compile(rf"\b(?:({_M})|({_M3})(?=[/-])|(0?[1-9]|1[0-2])(?=/20))(?:\s*(?:/|de|-)?\s*(20\d\d|\d\d)\b)?", re.I)
_RE_PERIODO = re.compile(r"(?<![\d/-])(\d\d?)(?:/(\d\d)(?:/(20\d\d|\d\d))?)?\s*(?:a|à|até)\s*(\d\d?)/(\d\d)/(20\d\d|\d\d)\b", re.I)
_RE_SOLTO = re.compile(rf"\b({_M})\s*/\s*(20\d\d|\d\d)\b", re.I)                       # «no HUPE EM DEZEMBRO/26»: mês solto só com barra e ano
_RE_PRAZO = re.compile(r"\bvig(?:[eê]n|\b)|\bat[eé]\b|prazo|vencimento|data[- ]?base|reajust|assinad|a partir|desde", re.I)
_RE_OBS = re.compile(r"Observa[çc][ãa]o\s+(.*?)(?:\s+Tipifica[çc][ãa]o|\s+Emitido/contab|$)", re.S)
_RE_TAC = re.compile(r"\bTAC\b|ajuste\s+de\s+contas|indeniza|reconhecimento\s+de\s+d[ií]vida", re.I)


def _ano(x: str) -> int:
    return int(x) if len(x) == 4 else 2000 + int(x)


def fim_do_periodo(obs: str, exercicio: int) -> tuple[dt.date, str] | None:
    """(último dia da competência mais recente que o texto anuncia, trecho). Mês sem ano herda o do mês seguinte da lista, ou o exercício."""
    achou = []
    for m in _RE_PERIODO.finditer(obs):                            # intervalo de datas escrito manda sobre o mês: «OUTUBRO/2025 (01 A 09/10/2025)»
        if _RE_PRAZO.search(obs[max(0, m.start() - 40): m.start()]):
            continue
        try:
            fim = dt.date(_ano(m.group(6)), int(m.group(5)), int(m.group(4)))
            ini = dt.date(_ano(m.group(3) or m.group(6)), int(m.group(2) or m.group(5)), int(m.group(1)))
        except ValueError:
            continue
        # intervalo longo é vigência de contrato, não período de execução
        if 0 <= (fim - ini).days <= (186 if re.search(r"per[ií]odo", obs[max(0, m.start() - 25): m.start()], re.I) else 62):
            achou.append((fim, m.group(0)))
    if achou:
        return max(achou)
    for m in _RE_COMPETENCIA.finditer(obs):
        ano = exercicio
        for x in reversed(list(_RE_UM.finditer(m.group(2)))):
            ano = _ano(x.group(4)) if x.group(4) else ano
            mes = _MES.get((x.group(1) or "").lower().replace("marco", "março")) or _MES3.get((x.group(2) or "").lower()) or int(x.group(3) or 0)
            if mes and 2000 < ano < 2100:
                fim = calendar.monthrange(ano, mes)[1]
                achou.append((dt.date(ano, mes, min(fim, int(m.group(1) or fim) or fim)), m.group(0)))      # «1 a 15 de dezembro» acaba no dia 15
    if not achou:
        for m in _RE_SOLTO.finditer(obs):
            if not _RE_PRAZO.search(obs[max(0, m.start() - 40): m.start()]):
                ano, mes = _ano(m.group(2)), _MES[m.group(1).lower().replace("marco", "março")]
                achou.append((dt.date(ano, mes, calendar.monthrange(ano, mes)[1]), m.group(0)))
    return max(achou) if achou else None


def periodo_ja_encerrado(texto: str) -> dict | None:
    """A NE cuja própria observação declara competência terminada antes da emissão, no mesmo exercício. Função pura."""
    t = re.sub(r"\s+", " ", texto)
    m, nat, obs = _RE_NE.search(t), re.search(r"Natureza (\d{6})", t), _RE_OBS.search(t)
    if not (m and nat and obs) or not re.match(r"339[01]|4490", nat.group(1)) or nat.group(1)[-2:] in ("47", "91", "92", "93"):
        return None
    try:
        emissao = dt.date(_ano(m.group(5)), int(m.group(4)), int(m.group(3)))
    except ValueError:
        return None
    r = fim_do_periodo(obs.group(1), emissao.year)
    if not r or r[0] >= emissao or r[0].year < emissao.year or _RE_TAC.search(obs.group(1)):
        return None
    v = re.search(r"\bValor ([\d.]+,\d{2})", t)
    return {"numero": f"{m.group(1)}NE{m.group(2)}", "emissao": emissao, "fim": r[0], "trecho": r[1], "valor": v.group(1) if v else None}


def confissoes(texto: str) -> list[str]:
    """Trechos em que a administração declara despesa sem prévio empenho (não a norma citada). Função pura."""
    out = []
    for m in _RE_CONFISSAO.finditer(texto):
        antes = texto[max(0, m.start() - 120): m.start()]
        if _RE_NORMATIVO.search(antes) and not re.search(r"justificativa", m.group(0), re.I):
            continue
        out.append(C.trecho(texto, m.start(), m.end(), 160))
    return out


# 1º/01/2027, it-campo: 148 de 170 s eram reler 2 milhões de textos que não mudaram (55 min por rodada; com o disco ocupado, estourava o
# prazo de todas as regras). Fica anotado, por processo, quais arquivos têm a frase; só relê se nome, tamanho ou data de algum mudou.
VISTOS = C.RAIZ / "data" / "padroes" / "_previo_empenho_vistos.json"
GRAVAR_A_CADA = 2000


def _pastas_de(tag: str) -> tuple[Path, Path]:
    return C.ARQUIVO / tag / "texto", C.CACHE / f"integra_{tag}"


def com_a_frase(tag: str, vistos: dict) -> list[tuple[Path, bytes]]:
    """[(arquivo, conteúdo)] dos .txt do processo que falam em prévio empenho; `vistos` = {tag: [assinatura, [pasta/arquivo]]}."""
    pastas, ha = _pastas_de(tag), []
    for n, base in enumerate(pastas):
        try:
            with os.scandir(base) as it:
                ha += [(n, e.name, (x := e.stat()).st_size, x.st_mtime_ns) for e in it if e.name.endswith(".txt")]
        except FileNotFoundError:
            continue
    ha.sort()
    assinatura = hashlib.sha1(repr((_PRE.pattern, ha)).encode()).hexdigest()
    sabe = vistos.get(tag)
    alvo = sabe[1] if sabe and sabe[0] == assinatura else [[n, nome] for n, nome, _, _ in ha]
    out, leu = [], True
    for n, nome in alvo:
        try:
            b = (pastas[n] / nome).read_bytes()
        except OSError:                                            # não lido não é «sem a frase»: o processo fica fora da memória
            leu = False
            continue
        if _PRE.search(b):
            out.append((n, nome, b))
    if leu:
        vistos[tag] = [assinatura, [[n, nome] for n, nome, _ in out]]
    return [(pastas[n] / nome, b) for n, nome, b in out]


def _gravar_vistos(vistos: dict) -> None:
    VISTOS.parent.mkdir(parents=True, exist_ok=True)
    tmp = VISTOS.with_suffix(".tmp")
    tmp.write_text(json.dumps(vistos), encoding="utf-8")
    tmp.replace(VISTOS)


def _doc_do_arquivo(docs: list[dict], arq: Path) -> dict | None:
    s = str(arq)
    for d in docs:
        if s in (d.get("caminhos") or []):
            return d
    return None


def nes_dos_autos(docs: list[dict]) -> dict[str, dict]:
    """numero → {data, reforco_de, doc}. Só NE juntada (doc próprio do processo)."""
    out = {}
    for d in docs:
        if d.get("alheio") or not _RE_TIT_NE.search(d["titulo"] or ""):
            continue
        t = C.ler(d, 6000)
        m = _RE_NE.search(t)
        if not m:
            continue
        ano = m.group(5) if len(m.group(5)) == 4 else "20" + m.group(5)
        num = f"{m.group(1)}NE{m.group(2)}"
        mr = _RE_REFORCO_DE.search(t)
        reforco = bool(re.search(r"refor[çc]o", d["titulo"] or "", re.I)) or bool(mr)
        out.setdefault(num, {"data": f"{ano}-{m.group(4)}-{m.group(3)}", "reforco": reforco,
                             "reforco_de": mr.group(1) if mr and mr.group(1) != num else None,
                             "doc": d["i"], "titulo": d["titulo"], "periodo": None if reforco else periodo_ja_encerrado(t)})
    return out


def nfs_dos_autos(docs: list[dict]) -> list[dict]:
    out = []
    for d in docs:
        if d.get("alheio") or not _RE_TIT_NF.search(d["titulo"] or "") or _RE_TIT_NE.search(d["titulo"] or ""):
            continue
        t = C.ler(d, 8000)
        m = _RE_NF_DATA.search(t)
        if m:
            out.append({"data": C.data_br(m.group(1)), "doc": d["i"], "titulo": d["titulo"],
                        "trecho": C.trecho(t, m.start(), m.end(), 30)})
    return out


def ne_posterior(nes: dict, nfs: list[dict]) -> dict | None:
    """Primeira NF do exercício anterior a TODA NE original do exercício juntada. Função pura."""
    for nf in sorted(nfs, key=lambda x: x["data"] or ""):
        ano = (nf["data"] or "")[:4]
        do_ano = {k: v for k, v in nes.items() if k.startswith(ano)}
        if not do_ano:
            continue
        originais = [v | {"numero": k} for k, v in do_ano.items() if not v["reforco"]]
        for k, v in do_ano.items():
            if v["reforco"] and v.get("reforco_de") in nes:
                originais.append(nes[v["reforco_de"]] | {"numero": v["reforco_de"]})
        if not originais:
            continue
        if all(o["data"] > nf["data"] for o in originais):
            o = min(originais, key=lambda x: x["data"])
            return {"nf": nf, "ne": o}
    return None


def achado_do_periodo(chave: str, nes: dict, fonte: str) -> dict | None:
    """Um achado por processo com todas as NE originais emitidas depois do período que declaram."""
    ps = [(v["periodo"], v) for v in nes.values() if v.get("periodo")]
    if not ps:
        return None
    ps.sort(key=lambda x: x[0]["emissao"] - x[0]["fim"], reverse=True)
    # outra NE original, já emitida quando o período corria, pode ter coberto a despesa
    cobre = all(any(not o["reforco"] and not o.get("periodo") and o["data"] <= p["fim"].isoformat() and o["data"][:4] == str(p["fim"].year)
                    for o in nes.values()) for p, _ in ps)
    return C.achado(
        chave, "fraco" if cobre else "medio", sinal="ne_posterior_ao_periodo_declarado",
        prova="; ".join(f"doc {v['doc']} ({v['titulo'][:60]}) — NE {p['numero']} emitida em {p['emissao']:%d/%m/%Y} para \"{p['trecho'][:90]}\", "
                        f"encerrado em {p['fim']:%d/%m/%Y} ({(p['emissao'] - p['fim']).days} dias antes)" + (f", R$ {p['valor']}" if p["valor"] else "")
                        for p, v in ps[:4]) + (f"; e mais {len(ps) - 4} NE" if len(ps) > 4 else ""),
        porque=("A própria nota de empenho original declara um período já encerrado quando foi emitida (Lei 4.320/1964, art. 60). Não é dano por si. "
                "Inocentes não excluídas: NE estimativa em outro processo; abertura tardia do orçamento; conta de consumo medida só no fim do mês."
                + (" Há nos autos outra NE original anterior, que pode ter coberto a despesa." if cobre else "")),
        fonte=fonte, n_docs=len(ps), nes=[p["numero"] for p, _ in ps])


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_frase_previo_empenho": 0, "confissao": 0, "normativo_descartado": 0,
             "com_nf_e_ne_original": 0, "ne_original_posterior_ao_periodo": 0, "ne_original_posterior_a_nf": 0}
    cob = {"nota": "(a) varre todo .txt do processo (arquivo + cache); (b) só processos com NF e NE ORIGINAL juntadas"}
    achados, vistos = [], C._ler_json(VISTOS) or {}
    for i, (tag, p) in enumerate(idx.items(), 1):
        prova_a, docs_a = [], set()
        achou = com_a_frase(tag, vistos)
        if i % GRAVAR_A_CADA == 0 or i == len(idx):                # cortada pelo prazo, a próxima rodada continua daqui
            _gravar_vistos(vistos)
        for arq, b in achou:
            funil["com_frase_previo_empenho"] += 1
            d = _doc_do_arquivo(p["docs"], arq)
            if d is not None and d.get("alheio"):
                continue
            t = sem_etiqueta(b.decode("utf-8", "ignore"))
            cs = confissoes(t)
            if not cs:
                funil["normativo_descartado"] += 1
                continue
            rotulo = f"doc {d['i']} ({d['titulo'][:60]})" if d else f"arquivo {arq.parent.name}/{arq.name}"
            if rotulo in docs_a:
                continue
            docs_a.add(rotulo)
            prova_a.append(f"{rotulo} — \"{cs[0]}\"")
        chave = C.chave_de_tag(tag)
        nes = nes_dos_autos(p["docs"])
        if a := achado_do_periodo(chave, nes, f"NE juntada ({p['fonte']})"):
            funil["ne_original_posterior_ao_periodo"] += 1
            achados.append(a)
        if prova_a:
            funil["confissao"] += 1
            achados.append(C.achado(
                chave, "forte", prova="; ".join(prova_a[:4]), sinal="confissao",
                porque=("A administração registra nos autos que a despesa foi executada sem prévio empenho (L4.320 art. "
                        "60). Texto normativo ('é vedada…') excluído. Não é dano por si: pede a NE posterior, a "
                        "responsabilização (art. 167 II CF) e se houve reconhecimento de dívida."),
                fonte=f"autos ({p['fonte']})", n_docs=len(prova_a)))
            continue
        if not nes:
            continue
        nfs = nfs_dos_autos(p["docs"])
        if not nfs:
            continue
        funil["com_nf_e_ne_original"] += 1
        r = ne_posterior(nes, nfs)
        if not r:
            continue
        funil["ne_original_posterior_a_nf"] += 1
        nf, ne = r["nf"], r["ne"]
        achados.append(C.achado(
            chave, "medio", sinal="ne_posterior_a_nf",
            prova=(f"doc {nf['doc']} ({nf['titulo'][:60]}) — \"{nf['trecho']}\"; doc {ne['doc']} ({ne['titulo'][:60]}) — "
                   f"NE {ne['numero']} emitida {ne['data']}"),
            porque=(f"A NE original {ne['numero']} ({ne['data']}) — única(s) original(is) do exercício juntada(s) — é "
                    f"posterior à NF de {nf['data']}. Explicação inocente a afastar: NE global/estimativa em outro "
                    "processo (o contrato) emitida antes da NF."),
            fonte=f"NF e NE juntadas ({p['fonte']})", nf_data=nf["data"], ne=ne["numero"], ne_data=ne["data"]))
    return C.resultado(ID, len(idx), cob, achados, funil)
