# -*- coding: utf-8 -*-
"""Errata muda a licitação e a sessão acontece antes de correr de novo o prazo mínimo legal.

ORIGEM: Instituto Rio Metrópole, três pregões de 2024. SEI-150005/000005/2024 (estimado em R$ 66.734.665,64): errata 71801125, assinada em 08/04 às 21:33, troca planilha e
atestados e avisa que «o prazo estipulado para a realização do certame não sofreu alteração»; a sessão foi em 10/04 (74253921). SEI-150005/000141/2023: errata de 12/04 corta de
3 dias úteis para 1 hora a entrega dos documentos, sessão em 16/04. SEI-150018/000065/2024: errata de 30/04 refaz a qualificação econômica, sessão em 03/05.

SINAL: errata assinada (ou publicada) que muda habilitação, objeto, planilha ou critério do lance, e a sessão veio antes do menor prazo legal contado dela.
Prazo usado: 8 dias úteis, o menor que a lei admite; concorrência da Lei 8.666, 30 dias corridos; tomada de preços, 15. Serviço pela Lei 14.133 pede 10 ou mais: a conta favorece o órgão.
  · forte = a ata prova a sessão e correu até metade do prazo;   · medio = a ata prova, com mais da metade;
  · fraco = só há a data anunciada, ou a errata só troca o modo de dar o lance (valor unitário por valor total).
FORA (por código): errata que só remarca a data; par «onde se lê/leia-se» igual a menos de digitação; erro de digitação declarado pelo órgão, com o valor já certo noutra parte
(SEI-270042/000192/2021, 37724948); sessão no próprio dia da errata, suspensa por ela (SEI-080002/000344/2024, 105599926); certame suspenso ou adiado sem data
(SEI-150001/008423/2025); credenciamento, chamamento e concurso; aviso de outro processo na mesma página do diário (SEI-270013/000669/2020, 14715781).
INOCENTES NÃO EXCLUÍDAS: mudança que, no caso, não afeta a proposta (a lei dispensa o novo prazo, com motivação); versão anterior da errata divulgada antes; remarcação fora dos autos lidos.
Pedir a motivação de não reabrir o prazo e a tela de avisos do SIGA. Indício, não acusação.
Norma: Lei 14.133/2021 art. 55, I a IV e §1º; Lei 8.666/1993 art. 21, §§2º e 4º; Lei 10.520/2002 art. 4º, V.
"""
from __future__ import annotations

import re
from datetime import timedelta
from difflib import SequenceMatcher

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.autorizo_depois_da_ob import uteis

ID = "errata_sem_reabrir_prazo"
MIN_UTEIS, MIN_CONCORRENCIA_8666, MIN_TOMADA_8666 = 8, 30, 15      # o segundo e o terceiro em dias corridos
_TIT = re.compile(r"errata|retifica[çc]|adendo", re.I)
_TIT_FORA = re.compile(r"minuta|homologa|apostil|proposta|contrato|dea\b|dctf|fatura|etp|estudo|recibo|sigfis|e-?mail", re.I)
_TIT_DATA = re.compile(r"edital|aviso|publica|\bata\b|sess[aã]o|errata|retifica|preg[aã]o|concorr|licita|siga|remarca|adia", re.I)
_PUBLICACAO = re.compile(r"publica|doerj|d\.o|di[áa]rio|jornal", re.I)
_CABECA = re.compile(r"(?:errata|retificacao|adendo)[^.]{0,160}?(?:pregao|concorrencia|tomada de preco|\brdc\b|\bedital\b)|(?:pregao|concorrencia)[^.]{0,120}?errata")
_OUTRO_EDITAL = re.compile(r"credenciamento|chamamento|concurso|sorteio|selecao de o")
_DT = r"(\d{1,2})\s*(?:/|\.|-| de | )\s*(\d{1,2}|" + C.MES[1:-1] + r")\s*(?:/|\.|-| de | )\s*(20\d{2}|\d{2})\b"
_ANUNCIO = re.compile(r"(?:data d[ae] (?:abertura|realizacao|sessao|etapa)|nova data|realizacao do pregao|realizacao:|sessao publica|abertura das propostas|abertura da sessao|"
                      r"etapa de lances|remarcad\w|adiad[oa]|data e local|certame fica|realizar no dia|realizar-se em|ocorrera em|\bdata:)[^0-9]{0,60}" + _DT)
_REMARCA = re.compile(r"nova data|remarcad|adiad")
_SUSPENSO = re.compile(r"suspens|sine die|adiamento|revoga|cancelad|desert|fracass", re.I)
_ATA = re.compile(r"(?:no dia|horas? do dia|\dh do dia)\s+" + _DT + r"[^.]{0,60}?(?:pregoeir|reuniram|foi aberta a sessao|agente de contratacao)")
_QUADRO = re.compile(r"abertura da presente licitacao dar-se-a.{0,900}?(?:portal|impugnacao)[^;]{0,120}|data da sessao publica\s*\d\S*|(?:data da |realizacao do )?pregao \d\d \d\d \d{4}")
_MANTEVE = re.compile(r"prazo[^.]{0,80}certame[^.]{0,40}nao sofreu alteracao")
_FORMAL = re.compile(r"erro (?:meramente |puramente )?(?:formal|de digitacao|material de digitacao)")
_MUDA = (("habilitação", re.compile(r"qualificacao (?:tecnica|economic)|\bda habilitacao\b|consorci|atestad\w+ (?:de|tecnic)|capital social|patrimonio liquido|balanco patrimonial|garantia de proposta|relevancia tecnica")),
         ("objeto ou especificação", re.compile(r"termo de referencia|especificac|potencia|pavimentac|modelo|composicao|\braio (?:maximo|de)|o ?b ?j ?e ?t ?o ?:")),
         ("planilha, quantidade ou valor", re.compile(r"planilha|orcament|quantidade|valor r\$|valor estimado")),
         ("critério do lance", re.compile(r"lance devera ser ofertado|criterio de julgamento|modo de disputa")))
_ASS = re.compile(r"assinado eletronicamente por .{3,160}?,?\s*em\s+(\d{2}/\d{2}/\d{4})")
_LOCAL = re.compile(r"(?:rio de janeiro|segunda|terca|quarta|quinta|sexta)[^0-9]{0,12}\s(\d{1,2}) (?:de )?" + C.MES + r" (?:de )?(20\d{2})")


def _data(g) -> object:
    d, m, a = g[0], g[1], g[2]
    mm = int(m) if m.isdigit() else C.mes_num(m)
    return C.data_ymd(int(a) + (2000 if len(a) == 2 else 0), mm, d) if mm else None


def _mudancas(corpo: str) -> list[str]:
    """O que a errata troca, fora a data da sessão. Par «onde se lê/leia-se» igual a menos de digitação não conta."""
    corpo = re.split(r"documento assinado", corpo)[0]
    corpo = re.split(r"da seguinte forma\s*:", corpo)[-1]
    pares = re.findall(r"onde (?:se )?le(?:ia)?(?:-se)?\s*:?(.*?)leia-se\s*:?(.*?)(?=onde (?:se )?le|$)", corpo)
    for a, b in pares:
        x, y = (re.sub(r"\W+", " ", _QUADRO.sub(" ", s)).strip() for s in (a, b))
        y = re.split(r"(?:as |os )?demais (?:itens|disposicoes|termos|clausulas)", y)[0].strip()
        if x == y or (re.findall(r"\d+", x) == re.findall(r"\d+", y[:len(x) + 40]) and SequenceMatcher(None, x, y[:len(x) + 40], autojunk=False).ratio() > 0.985):
            corpo = corpo.replace(a, " ").replace(b, " ")
    corpo = _QUADRO.sub(" ", corpo)
    return [nome for nome, rx in _MUDA if rx.search(corpo)]


def _trecho_do_processo(t: str, proc: str) -> str:
    """Só os avisos do próprio processo numa página de diário (o vizinho anuncia outro certame)."""
    return " ".join(t[max(0, m.start() - 1500):m.end() + 300] for m in re.finditer(re.escape(proc.lower().replace("sei-", "")), t))


def ler_errata(texto: str, proc: str = "", publicacao: bool = False) -> dict | None:
    """{em, muda, texto} da errata de edital de licitação; None se só troca data, se é erro formal declarado ou se é de outro processo."""
    inteiro = C.norm(texto)
    t = _trecho_do_processo(inteiro, proc) if publicacao else inteiro
    m = _CABECA.search(t)
    if not m or _OUTRO_EDITAL.search(t[:m.end() + 260]):
        return None
    corpo = t[m.start():]
    muda = _mudancas(corpo)
    if not muda or _FORMAL.search(corpo):
        return None
    ass = [d for x in _ASS.findall(t) if (d := C.data_br(x)) and possivel(d)]
    ds = ass or [d for g in _LOCAL.findall(inteiro) if (d := C.data_ymd(g[2], C.mes_num(g[1]), g[0]))]
    return {"em": min(ds), "muda": muda, "t": t, "assinada": bool(ass), "manteve": bool(_MANTEVE.search(corpo))} if ds else None


def datas(texto: str, proc: str, publicacao: bool) -> tuple[set, set, set]:
    """(datas anunciadas, as anunciadas como remarcação, datas em que a ata diz que a sessão abriu). Em página de diário só vale o trecho do próprio processo."""
    t = C.norm(texto)
    if publicacao:
        t = _trecho_do_processo(t, proc)
    anuncios = [(d, m[0]) for m in _ANUNCIO.finditer(t) if (d := _data(m.groups()))]
    return {d for d, _ in anuncios}, {d for d, x in anuncios if _REMARCA.search(x)}, {d for g in _ATA.findall(t) if (d := _data(g))}


def minimo(t: str) -> tuple[int, str]:
    """Menor prazo legal possível para o certame da errata: na dúvida, 8 dias úteis."""
    if re.search(r"8\.?666", t) and not re.search(r"pregao|14\.?133|\brdc\b", t):
        if re.search(r"concorrencia", t):
            return MIN_CONCORRENCIA_8666, "dias corridos"
        if re.search(r"tomada de preco", t):
            return MIN_TOMADA_8666, "dias corridos"
    return MIN_UTEIS, "dias úteis"


def julgar(errata: dict, anunciadas: set, remarcadas: set, atas: set) -> dict | None:
    """{sessao, dias, minimo, unidade, pela_ata} quando a sessão veio antes do prazo mínimo contado da errata."""
    limite = errata["em"] + timedelta(days=120)
    ata = min((d for d in atas if errata["em"] < d <= limite), default=None)      # sessão no próprio dia da errata: foi suspensa por ela (SEI-080002/000344/2024)
    if ata and any(ata < d <= ata + timedelta(days=60) for d in remarcadas):
        return None
    sessao = ata or max((d for d in anunciadas if errata["em"] <= d <= limite), default=None)
    if not sessao:
        return None
    n, unidade = minimo(errata["t"])
    dias = uteis(errata["em"], sessao) if unidade == "dias úteis" else (sessao - errata["em"]).days
    return {"sessao": sessao, "dias": dias, "minimo": n, "unidade": unidade, "pela_ata": bool(ata)} if dias < n else None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    proc = C.processo(pasta.name)
    es = []
    for d in sel:
        tit = str(d.get("titulo") or "")
        if not _TIT_FORA.search(tit) and (e := ler_errata(C.ler(pasta, man, d, teto=60000), proc, bool(_PUBLICACAO.search(tit)))):
            es.append({**e, "doc": C.numero_doc(d)})
    if not es:
        return [], {}
    anunciadas, remarcadas, atas, suspenso = set(), set(), set(), False
    for d in C.docs(man):
        tit = str(d.get("titulo") or "")
        if _TIT_DATA.search(tit):
            a, r, s = datas(C.ler(pasta, man, d, teto=60000), proc, bool(_PUBLICACAO.search(tit)))
            anunciadas, remarcadas, atas = anunciadas | a, remarcadas | r, atas | s
            suspenso = suspenso or bool(_SUSPENSO.search(tit))
    achados = [{"processo": proc, **r, "em": e["em"], "muda": e["muda"], "doc": e["doc"], "assinada": e["assinada"], "manteve": e["manteve"]}
               for e in es if (r := julgar(e, anunciadas, remarcadas, atas)) and (r["pela_ata"] or not suspenso)]
    sem = sum(1 for e in es if not any(d >= e["em"] for d in anunciadas | atas))
    # a mesma errata volta na página do diário: fica a assinada, com a data dela
    achados.sort(key=lambda x: (not x["assinada"], x["muda"] == ["critério do lance"], x["dias"]))
    return achados[:1], {"processos_com_errata_de_edital": 1, "erratas_sem_data_de_sessao": sem}


def grau(a: dict) -> str:
    if not a["pela_ata"] or a["muda"] == ["critério do lance"]:
        return "fraco"
    return "forte" if a["dias"] <= a["minimo"] / 2 else "medio"


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    achados = [{
        "processo": a["processo"], "grau": grau(a), "dias": a["dias"], "minimo": a["minimo"],
        "prova": (f"{a['doc']}: errata {'assinada' if a['assinada'] else 'publicada'} em {a['em']:%d/%m/%Y} muda {', '.join(a['muda'])}; sessão em {a['sessao']:%d/%m/%Y} "
                  f"({'pela ata' if a['pela_ata'] else 'data anunciada'}): {a['dias']} {a['unidade']}, e o menor prazo legal é de {a['minimo']}"
                  + ("; a própria errata diz que o prazo do certame não mudou" if a["manteve"] else "")),
        "porque": ("mudança no edital reabre o prazo inteiro, salvo se não afetar a proposta. Inocentes não excluídas: mudança sem efeito na proposta, com motivação; versão da errata divulgada antes; "
                   "remarcação fora dos autos lidos. Pedir a motivação e a tela de avisos do SIGA"),
        "fonte": "errata, avisos e ata da sessão nos autos (SEI)"} for a in brutos]
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_errata_de_edital", 0), cob, achados, "data/sei_arquivo")
