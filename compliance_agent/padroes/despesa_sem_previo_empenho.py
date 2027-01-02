# -*- coding: utf-8 -*-
"""Despesa realizada sem prévio empenho (Lei 4.320/64, art. 60: "É vedada a realização de despesa sem prévio empenho").

ORIGEM (perícias integrais 18/11/2026): INEA × Cobrape (SEI-070002/004386/2024 e 004385/2024) — "JUSTIFICATIVA DE
DESPESAS SEM PREVIO EMPENHO ... está sendo efetuado sem seu prévio empenho"; INEA × Lytoranea (006459/2024) e RJL2
(023359/2024: "pois no período não existia o prévio empenho"); SEEDUC × Cesgranrio (030001/047970/2026: NE original
2026NE08145 de 14/05/2026 × NF de 04/05/2026); SEEDUC × Estudo Play e Casa Civil × MRC (NE de reforço após a NF).

SEIS SINAIS:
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
      Também quando só PARTE do período acabou (competência de até seis meses, primeiro mês encerrado há dez dias ou mais; SEI-420001/002097/2026: NE de 19/02 para janeiro e fevereiro).
  (d) DIÁRIA EMPENHADA DEPOIS DA VIAGEM (medio, 01/01/2027; SEI-050001/001570/2026 e mais oito da mesma UG): a observação da NE de diária não diz as
      datas; elas estão no formulário de solicitação ou no relatório de viagem. Cala se outra NE original de diária é anterior ao fim da viagem.
  (e) EMPENHO DEPOIS DO SERVIÇO QUE A LIQUIDAÇÃO PAGA (medio, 02/01/2027; SEI-030001/018588/2025: energia de março, NE de 06/05/2025): a NL diz a
      competência e cita a NE; a data da NE vem da base do SIAFE ou dos autos. Só fala onde nenhum outro sinal do processo falou. Fraca se havia outro
      empenho do credor até o fim do serviço (na base, citado nos autos ou provado por OB anterior do exercício) ou se a unidade ainda não empenhava
      esse grupo de despesa (UG 530100: primeira NE de obra de 2025 em 07/03). Empenho sem data = INDISPONÍVEL, não acende.
  (f) MEDIDO ANTES DE HAVER EMPENHO (medio, 02/01/2027; SEI-070001/000748/2024): o extrato da conta 622920101 mostra a NE entrando com saldo zero num mês, e o
      relatório da medição desse mês diz que mediu serviço de meses anteriores.
FORA (01/01/2027): NE de anulação não é original; a original do mesmo dia da anulação refaz a anterior e fica fraca; nota fiscal cancelada, sem efeito ou substituída não é marco; no PDF que junta a original e os
reforços dela, vale o cabeçalho da primeira. Em (b), NE do elemento 92 (exercício anterior) é fraca; a do 93 (indenização) segue média.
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
from functools import lru_cache
from pathlib import Path

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.sei.acervo_texto import sem_etiqueta

ID = "despesa_sem_previo_empenho"
_PRE = re.compile(rb"pr[\xc3][\xa9a]vio\s+empenho|previo\s+empenho|PR[\xc3][\x89E]VIO\s+EMPENHO|PREVIO\s+EMPENHO", re.I)
_RE_CONFISSAO = re.compile(
    r"justificativa\s+(?:de\s+|para\s+(?:a\s+)?)?(?:realiza[çc][ãa]o\s+de\s+)?despesas?\s+sem\s+(?:o\s+)?pr[ée]vio\s+empenho|"
    r"(?:efetuad|realizad|executad|prestad|feit)[oa]s?\s+sem\s+(?:o\s+|seu\s+|a\s+emiss[ãa]o\s+d[eo]\s+)?pr[ée]vio\s+empenho|"
    r"n[ãa]o\s+(?:existia|havia|houve)\s+(?:o\s+)?pr[ée]vio\s+empenho", re.I)
# despacho-modelo da Saúde (33 processos, 02/01/2027): defende pagar mesmo sem empenho, não declara o fato; em parte deles a NE é anterior ao serviço
_RE_TESE = re.compile(
    r"aus[êe]ncia\s+(?:d[ae]\s+emiss[ãa]o\s+)?d[eo]\s+pr[ée]vio\s+empenho\s+n[ãa]o\s+(?:afasta|exime|desobriga)", re.I)
_RE_NORMATIVO = re.compile(r"vedad|\bveda\b|proib|n[ãa]o\s+(?:ser[áa]|poder[áa]|se\s+admite)|art(?:igo)?\.?\s*60|"
                           r"4\.?320", re.I)
_RE_TIT_NF = re.compile(r"nota\s+fiscal|\bNF|DANFE|NFS-?e", re.I)
_RE_TIT_NE = re.compile(r"nota\s+de\s+empenho|\bNE\b", re.I)
_RE_ANULACAO = re.compile(r"anula[çc][ãa]o|estorno", re.I)
_RE_TEOR_ANULACAO = re.compile(r"\bAnula[çc][ãa]o\s+\d{4}NE\d+")                      # o campo do SIAFE, quando o título só diz «Nota de empenho»
# 92 tem rito próprio (fraco); 93 é serviço pago sem contrato, que a regra do TAC trata como grave: aqui só se escreve
_DO_ELEMENTO = {
    "92": " Inocente provável: elemento 92, despesa de exercício anterior, cujo empenho sai depois por rito próprio (Lei 4.320/1964, art. 37); conferir o reconhecimento da dívida.",
    "93": " A NE é do elemento 93 (indenização): pagamento de despesa feita sem contrato ou sem empenho, a conferir com o termo de ajuste."}
_RE_NF_SEM_VALOR = re.compile(r"cancela|sem\s+efeito|substitu[íi]d[ao]", re.I)
_RE_NF_DATA = re.compile(r"(?:data\s+(?:e\s+hora\s+)?d[ae]\s+emiss[ãa]o|emiss[ãa]o)\s*:?\s*(\d{2}/\d{2}/\d{4})"
                         r"|data\s+de\s+gera[çc][ãa]o\s+da\s+NFS-?e\b\D{0,90}(\d{2}/\d{2}/\d{4})", re.I)      # no Distrito Federal os rótulos vêm antes dos valores
_RE_NE = re.compile(r"(\d{4})NE(\d{3,6})\s*\n?\s*(\d{2})[/-](\d{2})[/-](\d{2,4})")
_RE_REFORCO_DE = re.compile(r"refor[çc]o\s*:?\s*(\d{4}NE\d{3,6})", re.I)


_MES = {m: i + 1 for i, m in enumerate("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split())}
_MES3 = {m[:3]: i for m, i in _MES.items()}
_M, _M3 = "|".join(_MES) + "|marco", "|".join(_MES3)
_UM = rf"(?:(?:{_M})(?!\s*/\s*RJ)|(?:{_M3})(?=[/-]\d)|(?:0?[1-9]|1[0-2])(?=/20\d\d))(?:\s*(?:/|de|-)?\s*(?:20\d\d|\d\d)\b)?"
_RE_COMPETENCIA = re.compile(
    r"(?:compet[eê]ncias?|\bcomp\.|m[eê]s(?:es)?|per[ií]odo|refer[eê]n(?:te|cia)|\bref\.?|relativ[oa]s?)\s*:?\s*(?:(?:ao?s?|à|de|do|da|em)\s+)?"
    r"(?:(?:compet[eê]ncias?|m[eê]s(?:es)?|per[ií]odo|fatura|parcela)\s*:?\s*)?(?:de\s+|do\s+)?(?:\d\d?\s*(?:a|à|e|até)\s*(\d\d?)\s*(?:de|/)\s*)?"
    rf"({_UM}(?:\s*(?:,|e|a|à|até|/|-|;)\s*(?:o\s+m[eê]s\s+de\s+)?{_UM}){{0,11}})", re.I)
_RE_UM = re.compile(rf"\b(?:({_M})|({_M3})(?=[/-])|(0?[1-9]|1[0-2])(?=/20))(?:\s*(?:/|de|-)?\s*(20\d\d|\d\d)\b)?", re.I)
_RE_PERIODO = re.compile(r"(?<![\d/-])(\d\d?)(?:/(\d\d)(?:/(20\d\d|\d\d))?)?\s*(?:a|à|até)\s*(\d\d?)/(\d\d)/(20\d\d|\d\d)\b", re.I)
_RE_SOLTO = re.compile(rf"\b({_M})\s*/\s*(20\d\d|\d\d)\b", re.I)                       # «no HUPE EM DEZEMBRO/26»: mês solto só com barra e ano
_RE_PRAZO = re.compile(r"\bvig(?:[eê]n|\b)|\bat[eé]\b|prazo|vencimento|data[- ]?base|reajust|assinad|a partir|desde", re.I)
_RE_OBS = re.compile(r"Observa[çc][ãa]o\s+(.*?)(?:\s+Tipifica[çc][ãa]o|\s+Emitido/contab|$)", re.S)
_RE_OBS_NL = re.compile(r"Observa[çc][ãa]o (.*?)(?: Emitido/contab| E m i t i d o|$)")
_RE_TAC = re.compile(r"\bTAC\b|ajuste\s+de\s+contas|indeniza|reconhecimento\s+de\s+d[ií]vida", re.I)
# o cabeçalho do formulário (ou do relatório) até o campo seguinte; fora dele só há data de assinatura e de cálculo
_RE_TIT_VIAGEM = re.compile(r"formul[áa]rio|solicita|relat[óo]rio|requerimento|di[áa]ria|\bNAD\b|viagem|afastamento", re.I)
_RE_VIAGEM = re.compile(r"(?:PER[ÍI]ODO\s+D[AEO]\s+(?:VIAGEM|AFASTAMENTO|DESLOCAMENTO)|DE\s+SA[ÍI]DA(?=\s+\d))"
                        r"(.{6,420}?)(?=\bMEIOS?\s+DE\b|DESCRI|MOTIVO|HOSPEDAGEM|assinad|VALOR|$)", re.I)
_RE_IDA_VOLTA = re.compile(r"\bIDA\b.{0,160}?\bDATA:(.{6,1200}?)(?=DESCRI|MOTIVO|assinad|VALOR|$)", re.I)       # o outro modelo: embarque e desembarque, ou dia a dia
_RE_DIA = re.compile(r"(?<!\d)(\d\d?)[/.-](\d\d)[/.-](20\d\d|\d\d)\b")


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


def primeiro_mes(obs: str, exercicio: int) -> tuple[dt.date, dt.date, str] | None:
    """(fim do primeiro mês, fim do último, trecho) da competência de dois meses ou mais que o texto anuncia. Mês sem ano herda o do seguinte."""
    melhor = None
    for m in _RE_COMPETENCIA.finditer(obs):
        ano, fins = exercicio, []
        for x in reversed(list(_RE_UM.finditer(m.group(2)))):
            ano = _ano(x.group(4)) if x.group(4) else ano
            mes = _MES.get((x.group(1) or "").lower().replace("marco", "março")) or _MES3.get((x.group(2) or "").lower()) or int(x.group(3) or 0)
            if mes and 2000 < ano < 2100:
                fins.append(dt.date(ano, mes, calendar.monthrange(ano, mes)[1]))
        if len(set(fins)) > 1 and (melhor is None or max(fins) > melhor[1]):
            melhor = (min(fins), max(fins), m.group(0))
    return melhor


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
    parcial = bool(r) and r[0] >= emissao
    if parcial:
        u = None if _RE_PERIODO.search(obs.group(1)) else primeiro_mes(obs.group(1), emissao.year)
        r = (u[0], u[2]) if u and (u[1] - u[0]).days <= 150 and (emissao - u[0]).days >= 10 else None           # a estimativa do ano, aberta em fevereiro, não é despesa atrasada
    if not r or r[0] >= emissao or r[0].year < emissao.year or _RE_TAC.search(obs.group(1)):
        return None
    v = re.search(r"\bValor ([\d.]+,\d{2})", t)
    return {"numero": f"{m.group(1)}NE{m.group(2)}", "emissao": emissao, "fim": r[0], "trecho": r[1], "valor": v.group(1) if v else None,
            "parcial": parcial}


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


def _e_anulacao(titulo: str, t: str, m) -> bool:
    return bool(_RE_ANULACAO.search(titulo) or _RE_TEOR_ANULACAO.search(t[:m.end() + 400]))


def dias_de_anulacao(docs: list[dict]) -> set[str]:
    """Datas das NE de anulação juntadas. A original emitida no mesmo dia refaz um empenho que já existia."""
    out = set()
    for d in docs:
        if not d.get("alheio") and _RE_TIT_NE.search(d["titulo"] or ""):
            t = C.ler(d, 6000)
            if (m := _RE_NE.search(t)) and _e_anulacao(d["titulo"], t, m):
                out.add(f"{_ano(m.group(5))}-{m.group(4)}-{m.group(3)}")
    return out


def nes_dos_autos(docs: list[dict]) -> dict[str, dict]:
    """numero → {data, reforco_de, doc}. Só NE juntada (doc próprio do processo)."""
    out = {}
    for d in docs:
        if d.get("alheio") or not _RE_TIT_NE.search(d["titulo"] or ""):
            continue
        t = C.ler(d, 6000)
        m = _RE_NE.search(t)
        if not m or _e_anulacao(d["titulo"], t, m):       # desfazer empenho não é empenhar
            continue
        ano = m.group(5) if len(m.group(5)) == 4 else "20" + m.group(5)
        num = f"{m.group(1)}NE{m.group(2)}"
        fim_cab = re.search(r"Classifica[çc][ãa]o\s+(?:Nota de Reserva|Natureza)|\bNatureza\b", t[m.end():])
        mr = _RE_REFORCO_DE.search(t[:m.end() + fim_cab.start()] if fim_cab else t)       # depois do cabeçalho já é a nota seguinte do mesmo PDF
        reforco = bool(re.search(r"refor[çc]o", d["titulo"] or "", re.I)) or bool(mr)
        out.setdefault(num, {"data": f"{ano}-{m.group(4)}-{m.group(3)}", "reforco": reforco,
                             "reforco_de": mr.group(1) if mr and mr.group(1) != num else None,
                             "doc": d["i"], "titulo": d["titulo"], "periodo": None if reforco else periodo_ja_encerrado(t),
                             "elemento": e.group(1) if (e := re.search(r"Natureza\s+\d{4}(\d{2})", t)) else None,
                             "diaria": bool(re.search(r"Natureza\s+\d{4}1[45]", t))})
    return out


def nfs_dos_autos(docs: list[dict]) -> list[dict]:
    out = []
    for d in docs:
        if d.get("alheio") or not _RE_TIT_NF.search(d["titulo"] or "") or _RE_TIT_NE.search(d["titulo"] or "") or _RE_NF_SEM_VALOR.search(d["titulo"]):
            continue
        t = C.ler(d, 8000)
        m = _RE_NF_DATA.search(t)
        if m:
            out.append({"data": C.data_br(m.group(1) or m.group(2)), "doc": d["i"], "titulo": d["titulo"],
                        "trecho": C.trecho(t, m.start(), m.end(), 30)})
    return out


def ne_posterior(nes: dict, nfs: list[dict], anulacoes: set[str] = frozenset()) -> dict | None:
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
            return {"nf": nf, "ne": o, "refeita": o["data"] in anulacoes}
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
        prova="; ".join(f"doc {v['doc']} ({'NE de diária' if v.get('diaria') else v['titulo'][:60]}) — NE {p['numero']} emitida em {p['emissao']:%d/%m/%Y} para \"{p['trecho'][:90]}\", "
                        + ("parte do período já encerrada: o primeiro mês acabou em " if p.get("parcial") else "encerrado em ") + f"{p['fim']:%d/%m/%Y} ({(p['emissao'] - p['fim']).days} dias antes)" + (f", R$ {p['valor']}" if p["valor"] else "")
                        for p, v in ps[:4]) + (f"; e mais {len(ps) - 4} NE" if len(ps) > 4 else ""),
        porque=("A própria nota de empenho original declara um período já encerrado, no todo ou em parte, quando foi emitida (Lei 4.320/1964, art. 60). Não é dano por si. "
                "Inocentes não excluídas: NE estimativa em outro processo; abertura tardia do orçamento; conta de consumo medida só no fim do mês."
                + (" Há nos autos outra NE original anterior, que pode ter coberto a despesa." if cobre else "")),
        fonte=fonte, n_docs=len(ps), nes=[p["numero"] for p, _ in ps])


def viagem(texto: str) -> tuple[dt.date, dt.date] | None:
    """(primeiro, último dia) do deslocamento que o formulário ou o relatório de viagem declara. Função pura."""
    t = re.sub(r"\s+", " ", texto)
    m = (_RE_VIAGEM.search(t) or _RE_IDA_VOLTA.search(t)) if re.search(r"di[aá]rias?\b|viagem", t, re.I) else None
    ds = []
    for d, mes, a in _RE_DIA.findall(m.group(1)) if m else []:
        try:
            ds.append(dt.date(_ano(a), int(mes), int(d)))
        except ValueError:
            return None
    return (min(ds), max(ds)) if ds and (max(ds) - min(ds)).days <= 62 else None


def achado_da_viagem(chave: str, nes: dict, docs: list[dict], fonte: str) -> dict | None:
    """Diária cuja primeira NE original do processo saiu depois de a viagem terminar. O título dos documentos traz nome de servidor: fica fora da prova."""
    diarias = [v | {"numero": k} for k, v in nes.items() if v["diaria"] and not v["reforco"]]
    try:
        emissao = min(dt.date.fromisoformat(v["data"]) for v in diarias)
    except ValueError:                                             # nenhuma diária, ou mês que o OCR estragou: sem ordem certa não se acusa
        return None
    ne, tarde = min(diarias, key=lambda v: v["data"]), {}
    for d in docs:
        if d.get("alheio") or not _RE_TIT_VIAGEM.search(d["titulo"] or ""):
            continue
        v = viagem(C.ler(d, 9000))
        if v and v[1].isoformat() < ne["data"] and v[1].year == int(ne["data"][:4]):
            tarde.setdefault(v, d["i"])
    if not tarde:
        return None
    vs = sorted(tarde.items())
    return C.achado(
        chave, "medio", sinal="diaria_empenhada_depois_da_viagem",
        prova=f"doc {ne['doc']} — NE {ne['numero']} de diária emitida em {emissao:%d/%m/%Y}; " + "; ".join(
            f"doc {i}: viagem de {a:%d/%m/%Y} a {b:%d/%m/%Y} ({(emissao - b).days} dias antes)" for (a, b), i in vs[:4])
        + (f"; e mais {len(vs) - 4} viagens" if len(vs) > 4 else ""),
        porque=("A diária só foi empenhada depois de a viagem terminar (Lei 4.320/1964, art. 60). Não é dano por si. Inocentes não excluídas: viagem urgente, com "
                "pedido a posteriori justificado; NE estimativa de diárias em outro processo; retorno antecipado ou adiado que o formulário não registrou."),
        fonte=fonte, n_docs=len(vs), nes=[ne["numero"]])


# ── (e) o empenho que a nota de liquidação cita saiu depois do serviço que ela paga ──
FOLGA_E = 10                                                      # menos que isso é a virada do mês, não despesa atrasada
_RE_TIT_NL = re.compile(r"nota\s+de\s+liquida|\bNL\b", re.I)
_RE_NL = re.compile(r"Emiss[ãa]o (\d{6}) - .{0,200}?(20\d\dNL\d{5}) (\d\d)[/-](\d\d)[/-](\d{4}|\d\d)\b")
_RE_COMPROVANTE = re.compile(r"\b(\d\d)/(20\d\d) (\d\d/\d\d/20\d\d) [\d.]+,\d\d")      # «Competência Data Valor» do quadro de documentos comprobatórios


def liquidacao(texto: str) -> dict | None:
    """{nl, ug, emissao, ne, fim, trecho} da NL de bem ou serviço do exercício; `fim` = fim do período que a observação diz ou, na falta, o da competência
    do documento comprobatório mais recente (a data dele, se for do mesmo mês). Função pura."""
    t = re.sub(r"\s+", " ", texto)
    m, nat, ne = _RE_NL.search(t), re.search(r"Natureza (\d{6})", t), re.search(r"Nota de Empenho (20\d\dNE\d{5})", t)
    if not (m and nat and ne) or not re.match(r"339[01]|4490", nat.group(1)) or nat.group(1)[-2:] in ("14", "15", "47", "91", "92", "93"):
        return None
    obs = _RE_OBS_NL.search(t)
    obs = obs.group(1) if obs else ""
    if re.search(r"Anula[çc]|estorno", t[m.start():nat.start()] + obs, re.I) or _RE_TAC.search(obs) or re.search(r"diferen[çc]a|complementar|reajust|repactua", obs, re.I):
        return None                                                # diferença e reajuste são cobrados depois por natureza
    try:
        emissao = dt.date(_ano(m.group(5)), int(m.group(4)), int(m.group(3)))
        r = None if nat.group(1)[-2:] in ("30", "52") else fim_do_periodo(obs, emissao.year)      # material não tem período: vale a nota
        if not r:
            quadro = re.search(r"Documentos Comprobat[óo]rios(.*?)Total Documentos", t)
            r = max(((min(dt.date(int(a), int(mes), calendar.monthrange(int(a), int(mes))[1]), dt.datetime.strptime(d, "%d/%m/%Y").date()), f"documento de {d}, competência {mes}/{a}")
                     for mes, a, d in _RE_COMPROVANTE.findall(quadro.group(1) if quadro else "")), default=None)
    except ValueError:
        return None
    if not r or r[0].year != emissao.year:
        return None
    return {"nl": m.group(2), "ug": m.group(1), "emissao": emissao, "ne": ne.group(1), "grupo": nat.group(1)[:4], "fim": r[0], "trecho": r[1]}


@lru_cache(maxsize=1)
def empenhos_do_siafe() -> dict[tuple[str, str], dict]:
    """(NE, UG) → {data, tipo, grupo, do_credor}; `do_credor` = datas de todas as NE originais do mesmo credor na unidade e no exercício."""
    con, out, por = C.con_ro(), {}, {}
    try:
        for num, ug, dia, tipo, credor, nat in con.execute("SELECT numero, ug_emitente, data_emissao_iso, tipo_alt, credor, natureza FROM ne_siafe WHERE status = 'Contabilizado' AND data_emissao_iso IS NOT NULL"):
            datas = por.setdefault((ug, credor, dia[:4]), [])
            if not tipo:
                datas.append(dia)
            out[(num, ug)] = {"data": dia, "tipo": tipo or "", "grupo": (nat or "").replace(".", "")[:4], "do_credor": datas}
    finally:
        con.close()
    return out


def empenhos_citados(docs: list[dict]) -> set[tuple[str, str]]:
    """{(NE, data ou "")} de todo empenho citado em qualquer peça do processo."""
    return {(f"{m.group(1)}NE{m.group(2)}", f"20{m.group(5)}-{m.group(4)}-{m.group(3)}" if m.group(3) else "")
            for d in docs for m in re.finditer(r"(20\d\d)\s?NE\s?(\d{5})(?!\d)(?:\s+(\d\d)[/-](\d\d)[/-](?:20)?(\d\d)\b)?", C.ler(d, 60000))}


def pago_no_exercicio_antes(n: dict) -> bool | None:
    """O credor da NL já tinha recebido por OB da unidade, por NL do mesmo exercício, até o fim do serviço (logo, havia empenho). None = NL sem OB: INDISPONÍVEL."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    con = C.con_ro()
    try:
        # ob-qualquer-status: aqui só se descobre quem é o credor da NL
        c = con.execute("SELECT credor FROM ob_orcamentaria_siafe WHERE nl = ? AND ug_emitente = ? AND length(credor) = 14 ORDER BY CAST(valor AS REAL) DESC LIMIT 1", (n["nl"], n["ug"])).fetchone()
        return c and con.execute(f"SELECT 1 FROM ob_orcamentaria_siafe WHERE {_ob_paga(con)} AND credor = ? AND ug_emitente = ? AND nl LIKE ? AND substr(data_emissao, 7, 4) || substr(data_emissao, 4, 2) || substr(data_emissao, 1, 2) <= ? LIMIT 1",
                                 (c[0], n["ug"], n["nl"][:4] + "NL%", f"{n['fim']:%Y%m%d}")).fetchone() is not None
    finally:
        con.close()


def _abertura(n: dict, dia: dt.date, siafe: dict) -> bool:
    """A unidade ainda não empenhava despesa deste grupo quando o serviço acabou; sem ela na base, janeiro e fevereiro empenhados até março."""
    datas = [v["data"] for (_, ug), v in siafe.items() if ug == n["ug"] and not v["tipo"] and v.get("grupo") == n["grupo"] and v["data"][:4] == str(dia.year)]
    return min(datas) > n["fim"].isoformat() if datas else n["fim"].month <= 2 and dia.month <= 3


def achado_da_liquidacao(chave: str, nls: list[dict], nes: dict, siafe: dict, fonte: str, docs: list[dict] = (), pago_antes=pago_no_exercicio_antes) -> dict | None:
    """Um achado por processo com as NL cujo empenho original é de `FOLGA_E` dias ou mais depois do serviço. Empenho sem data, nos autos e na base, não conta."""
    dos_autos, tarde = [v["data"] for v in nes.values()], []       # reforço anterior também prova que havia empenho
    for n in nls:
        s, a = siafe.get((n["ne"], n["ug"])), nes.get(n["ne"])
        if not s and not a or (s["tipo"] if s else a["reforco"]):
            continue
        try:
            dia = dt.date.fromisoformat(s["data"] if s else a["data"])
        except ValueError:                                         # mês que o OCR estragou
            continue
        fim = n["fim"].isoformat()
        if dia.year != n["fim"].year or (dia - n["fim"]).days < FOLGA_E:
            continue
        tarde.append({**n, "dia": dia, "na_base": bool(s), "cobre": any(d <= fim and d[:4] == fim[:4] for d in (*dos_autos, *(s["do_credor"] if s else ()))),
                      "abertura": _abertura(n, dia, siafe)})
    if not tarde:
        return None
    # de número menor e sem data posterior ao serviço; o que está na base fica de fora: lá se sabe o credor
    citados = empenhos_citados(docs)
    for n in tarde:
        n["cobre"] = n["cobre"] or any(k[:4] == n["ne"][:4] and k < n["ne"] and d <= n["fim"].isoformat() and (k, n["ug"]) not in siafe for k, d in citados)
        n["as_cegas"] = False
        if not (n["cobre"] or n["abertura"] or n["na_base"]):
            pago = pago_antes(n)
            n["cobre"], n["as_cegas"] = bool(pago), pago is None
    tarde.sort(key=lambda n: (n["cobre"] or n["abertura"] or n["as_cegas"], n["fim"] - n["dia"]))
    p = tarde[0]
    return C.achado(
        chave, "fraco" if p["cobre"] or p["abertura"] or p["as_cegas"] else "medio", sinal="empenho_depois_do_servico_liquidado",
        prova="; ".join(f"doc {n['doc']} — NL {n['nl']} paga \"{n['trecho'][:90]}\", até {n['fim']:%d/%m/%Y}, com a NE {n['ne']}, emitida em {n['dia']:%d/%m/%Y} "
                        f"({(n['dia'] - n['fim']).days} dias depois)" for n in tarde[:4]) + (f"; e mais {len(tarde) - 4} NL" if len(tarde) > 4 else ""),
        porque=("O serviço já tinha sido prestado, ou a nota fiscal emitida, quando saiu o empenho que o paga (Lei 4.320/1964, art. 60; conta de consumo pede empenho por estimativa, §2º). Não é dano por si. "
                + ("Há outro empenho anterior, do mesmo credor ou citado nos autos, ou pagamento anterior ao mesmo credor no exercício, que pode ter coberto a despesa." if p["cobre"] else
                   "Início do exercício, antes de a unidade empenhar esse tipo de despesa: provável abertura do orçamento, causa geral e não deste processo." if p["abertura"] else
                   "Na base do SIAFE não há outro empenho original do credor nesta unidade, no exercício, até o fim do serviço." if p["na_base"] else
                   "A base do SIAFE não tem este empenho nem OB desta NL: não há como conferir se outro, de outro processo, cobria a despesa." if p["as_cegas"] else
                   "A base do SIAFE não tem este empenho; nenhuma OB do exercício ao mesmo credor, nesta unidade, é anterior ao fim do serviço, o que não exclui empenho de outro processo ainda sem pagamento.")
                + " Inocente não excluída: empenho anterior anulado e refeito, ou em nome de outra unidade."),
        fonte=fonte, n_docs=len(tarde), nes=sorted({n["ne"] for n in tarde}), nls=[n["nl"] for n in tarde])


def achado_da_nota_fiscal(chave: str, p: dict, nes: dict, funil: dict) -> dict | None:
    """NE original do exercício posterior à nota fiscal juntada."""
    if not nes:
        return None
    nfs = nfs_dos_autos(p["docs"])
    if not nfs:
        return None
    funil["com_nf_e_ne_original"] += 1
    r = ne_posterior(nes, nfs, dias_de_anulacao(p["docs"]))
    if not r:
        return None
    funil["ne_original_posterior_a_nf"] += 1
    nf, ne = r["nf"], r["ne"]
    return C.achado(
        chave, "fraco" if r["refeita"] or ne.get("elemento") == "92" else "medio", sinal="ne_posterior_a_nf",
        prova=(f"doc {nf['doc']} ({nf['titulo'][:60]}) — \"{nf['trecho']}\"; doc {ne['doc']} ({ne['titulo'][:60]}) — "
               f"NE {ne['numero']} emitida {ne['data']}"),
        porque=(f"A NE original {ne['numero']} ({ne['data']}) — única(s) original(is) do exercício juntada(s) — é "
                f"posterior à NF de {nf['data']}. Explicação inocente a afastar: NE global/estimativa em outro "
                "processo (o contrato) emitida antes da NF."
                + (" Inocente provável: no mesmo dia foi anulada uma NE anterior, que esta refaz." if r["refeita"] else "")
                + _DO_ELEMENTO.get(ne.get("elemento"), "")),
        fonte=f"NF e NE juntadas ({p['fonte']})", nf_data=nf["data"], ne=ne["numero"], ne_data=ne["data"])


# 02/01/2027, SEAS × União Norte (SEI-070001/000748/2024): a NE não está nos autos, mas o extrato da conta dos empenhos mostra o mês em que ela nasceu
_RE_CONTA_NE = re.compile(r"622920101\b.{0,60}?M[êe]s\s+([A-Za-zçÇ]+)\s.*?\d{14}\.\d{6}\.((20\d\d)NE\d{5})\..*?((?:\d[\d.]*,\d\d\s+){4})")
_RE_PERIODO_MEDIDO = re.compile(r"per[ií]odo\s+(?:de\s+)?\d\d/(\d\d)/(20\d\d)\s*(?:a|à|até)\s*\d\d/\1/\2", re.I)
_RE_MES_MEDIDO = re.compile(rf"no\s+per[ií]odo\s+de\s+({_M})\s+(?:foram|foi)\s+(?:medid|executad|realizad)", re.I)


def empenho_nascido_no_mes(texto: str) -> tuple[str, int, int] | None:
    """(NE, ano, mês) do extrato da conta «Empenhos emitidos» em que o empenho entra com saldo anterior zero. Função pura."""
    m = _RE_CONTA_NE.search(re.sub(r"\s+", " ", texto or ""))
    mes = m and _MES.get(m.group(1).lower().replace("marco", "março"))
    if not mes:
        return None
    anterior, _, credito, _ = (C.num_br(x) or 0.0 for x in m.group(4).split())
    return (m.group(2), int(m.group(3)), mes) if anterior == 0 and credito > 0 else None


def meses_medidos_fora_do_periodo(texto: str) -> tuple[int, int, list[int]] | None:
    """(ano, mês do período da medição, meses anteriores em que o relatório diz ter medido serviço). Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    p = _RE_PERIODO_MEDIDO.search(t)
    antes = sorted({n for m in _RE_MES_MEDIDO.findall(t) if (n := _MES[m.lower().replace("marco", "março")]) < int(p[1])}) if p else []
    return (int(p[2]), int(p[1]), antes) if antes else None


def achado_da_conta(tag: str, fonte: str) -> dict | None:
    """Serviço medido em mês anterior ao do nascimento do empenho, pelo extrato da conta juntado aos autos."""
    if not any("622920101" in f.name or re.search(r"conta_?cont", f.name) for f in _pastas_de(tag)[0].glob("*detalhamento*.txt")):
        return None
    docs = [d for d in C.documentos(tag)[0] if not d.get("alheio")]
    nascidos = [(d, n) for d in docs if re.search(r"detalhamento|622920101", d["titulo"] or "", re.I) and (n := empenho_nascido_no_mes(C.ler(d, 6000)))]
    if not nascidos:
        return None
    for d in docs:
        if re.search(r"\bmed", d["titulo"] or "", re.I) and (r := meses_medidos_fora_do_periodo(C.ler(d, 30000))):
            for c, (ne, ano, mes) in nascidos:
                if ano == r[0] and (antes := [m for m in r[2] if m < mes]):
                    nomes = list(_MES)
                    return C.achado(
                        C.chave_de_tag(tag), "medio", sinal="medido_antes_de_haver_empenho",
                        prova=(f"doc {c['i']} ({c['titulo'][:60]}) — a NE {ne} entra na conta 622920101 em {nomes[mes - 1]} de {ano}, com saldo anterior de R$ 0,00; "
                               f"doc {d['i']} ({d['titulo'][:60]}) — a medição do período de {nomes[r[1] - 1]} mede serviço de {', '.join(nomes[m - 1] for m in antes)}"),
                        porque=("O serviço foi feito em meses em que o empenho ainda não tinha saldo (Lei 4.320/1964, art. 60), e a medição saiu com o período posterior. Não é dano por "
                                "si. Inocentes não excluídas: outra NE do contrato cobria esses meses; a mesma NE já existia e estava com o saldo todo liquidado."),
                        fonte=f"extrato da conta 622920101 e relatório de medição nos autos ({fonte})", nes=[ne])
    return None


def varrer(limite: int | None = None) -> dict:
    idx = C.indice(limite=limite)["processos"]
    funil = {"processos": len(idx), "com_frase_previo_empenho": 0, "confissao": 0, "normativo_descartado": 0,
             "com_nf_e_ne_original": 0, "ne_original_posterior_ao_periodo": 0, "diaria_empenhada_depois_da_viagem": 0, "ne_original_posterior_a_nf": 0,
             "empenho_depois_do_servico_liquidado": 0, "medido_antes_de_haver_empenho": 0, "tese_sem_data": 0}
    cob = {"nota": "(a) varre todo .txt do processo (arquivo + cache); (b) só processos com NF e NE ORIGINAL juntadas"}
    achados, vistos = [], C._ler_json(VISTOS) or {}
    for i, (tag, p) in enumerate(idx.items(), 1):
        prova_a, teses, docs_a, antes = [], [], set(), len(achados)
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
            rotulo = f"doc {d['i']} ({d['titulo'][:60]})" if d else f"arquivo {arq.parent.name}/{arq.name}"
            if not cs:
                if m := _RE_TESE.search(t):
                    teses.append(f"{rotulo} — \"{C.trecho(t, m.start(), m.end(), 160)}\"")
                else:
                    funil["normativo_descartado"] += 1
                continue
            if rotulo in docs_a:
                continue
            docs_a.add(rotulo)
            prova_a.append(f"{rotulo} — \"{cs[0]}\"")
        chave = C.chave_de_tag(tag)
        nes = nes_dos_autos(p["docs"])
        if a := achado_do_periodo(chave, nes, f"NE juntada ({p['fonte']})"):
            funil["ne_original_posterior_ao_periodo"] += 1
            achados.append(a)
        # o índice da família não guarda o formulário de diária: a lista inteira só se abre onde há NE de diária
        elif any(v["diaria"] for v in nes.values()) and (a := achado_da_viagem(chave, nes, C.documentos(tag)[0], f"NE e pedido ou relatório de viagem ({p['fonte']})")):
            funil["diaria_empenhada_depois_da_viagem"] += 1
            achados.append(a)
        if a := achado_da_conta(tag, p["fonte"]):
            funil["medido_antes_de_haver_empenho"] += 1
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
        a = achado_da_nota_fiscal(chave, p, nes, funil)
        if not a and len(achados) == antes:                        # a NL só fala onde nenhum outro sinal deste processo falou
            nls = [{**n, "doc": d["i"]} for d in p["docs"] if not d.get("alheio") and _RE_TIT_NL.search(d["titulo"] or "") and (n := liquidacao(C.ler(d, 12000)))]
            if nls and (a := achado_da_liquidacao(chave, nls, nes, empenhos_do_siafe(), f"NL juntada ({p['fonte']}) × empenhos do SIAFE", p["docs"])):
                funil["empenho_depois_do_servico_liquidado"] += 1
        if a:
            achados.append(a)
        if teses and len(achados) == antes:                        # as datas não disseram nada: fica a pista, fraca
            funil["tese_sem_data"] += 1
            achados.append(C.achado(
                chave, "fraco", prova="; ".join(teses[:4]), sinal="tese_do_pagamento_sem_empenho",
                porque=("O despacho defende pagar ainda que falte o prévio empenho (Lei 4.320/1964, art. 60), sem dizer que faltou. "
                        "As datas lidas não mostram empenho posterior ao serviço. Conferir a NE e o período atestado."),
                fonte=f"autos ({p['fonte']})", n_docs=len(teses)))
    return C.resultado(ID, len(idx), cob, achados, funil)
