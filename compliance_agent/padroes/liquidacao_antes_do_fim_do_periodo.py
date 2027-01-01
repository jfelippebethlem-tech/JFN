# -*- coding: utf-8 -*-
"""Nota de liquidação emitida antes de acabar o período que ela mesma declara, e paga antes disso.

ORIGEM (31/12/2026): a perícia achava caso a caso (SEI-260006/058112/2026: vigilância de dezembro, R$ 1.603.084,67, liquidada em 09/12/2026). Os
padrões que já existiam partem do ATESTO (`atesto_antes_do_periodo`); aqui a prova é a observação da própria NL, e vale também onde o atesto não foi
capturado ou não diz o mês. Medida antes de escrever, em 46.956 NL dos autos: 309 processos com pagamento antes do fim do
período (R$ 105.994.424,35 nessas notas; 142 fortes); 143 deles sem sinal do padrão do atesto.

SINAIS
  · `pago_antes_do_fim` (forte a partir de R$ 50 mil, senão medio): há OB paga desta NL (mesma UG) emitida antes do último dia do período; diz quantos dias faltavam.
    Conferido na 1ª varredura (31/12/2026: 334 achados, 138 fortes) contra o mês do atesto dos mesmos autos, a força cai onde há explicação à vista:
    dezembro, um grau a menos (250 dos 329: o Estado liquida antes por causa do fechamento do exercício; continua irregular, mas não distingue o caso);
    fraco quando o atesto só fala de outro mês (30 casos: mês digitado errado) ou quando faltam mais de 45 dias para o fim; fraco quando os autos são de
    repactuação ou reajuste e nenhum atesto confirma o mês (SEI-080002/009267/2026: «MES 04/2026» é o mês da nota fiscal, o valor é de 03/2025 a 03/2026).
    Forte exige DUAS fontes: a nota de liquidação e o atesto do mesmo mês.
  · `liquidado_antes_do_fim` (medio): só a liquidação é antecipada (nenhuma OB anterior ao fim na base).

FORA, por código: folga menor que 4 dias; compra de bem; anulação. NATUREZA INOCENTE, que volta como fraco com o motivo (01/01/2027; antes calava e a
perícia dava grave sem saber por quê), só onde não há nota de serviço antecipada: conta de consumo, vale, cartão-refeição, benefício, bolsa, aluguel, seguro, licença e assinatura (o «mês» é de
cobrança, não de serviço prestado); guia de tributo e INSS; parcela de termo de colaboração, de fomento ou de contrato de gestão e repasse
descentralizado (SIDES), que se adiantam.
EXPLICAÇÕES INOCENTES que ficam para quem abre: medição parcial até a data da nota; mês digitado errado na NL; pagamento antecipado previsto no edital
(Lei 14.133/2021, art. 145, §1º). Norma: Lei 4.320/1964, arts. 62 e 63, §2º, III.
"""
from __future__ import annotations

import collections
import datetime as dt
import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes.despesa_sem_previo_empenho import _ano, fim_do_periodo

ID = "liquidacao_antes_do_fim_do_periodo"
FOLGA = 4
FORTE = 50_000.0
_TIT = re.compile(r"nota\s+de\s+liquida|\bNL\b", re.I)
_NL = re.compile(r"Emiss[ãa]o (\d{6}) - .{0,200}?(20\d\dNL\d{5}) (\d{2})[/-](\d{2})[/-](\d{4}|\d{2})\b")
_NATUREZAS = {"339034", "339035", "339037", "339039", "339040", "449039", "449051"}
_FORA = re.compile(
    r"energia|el[eé]tric|\bLIGHT\b|\bENEL\b|\bAMPLA\b|[aá]gua|esgoto|saneam|CEDAE|PROLAGOS|telef|telecom|\bCLARO\b|\bTIM\b|\bOI\b|\bVIVO\b|correios|\bg[aá]s\b|NATURGY|"
    r"vale[- ]?(?:transporte|refei|aliment)|TRANSP\.?\s?PASS|RIOPAR|PLUXEE|TRIVALE|GREEN CARD|LE CARD|VEROCHEQUE|refei[cç][oõ]es com|administradora de cart|TICKET|\bALELO\b|benef[ií]cio|est[aá]gi|\bbolsas?\b|aux[ií]lio|assist[eê]ncia m[eé]dica|"
    r"UNIMED|\bAMIL\b|alugue|loca[cç][aã]o d[eo] im[oó]vel|\bIPTU\b|garagem|condom[ií]n|seguro|assinatura|anuidade|licen[cç]a|\bSaaS\b|di[aá]rias?\b|PRODERJ|imprensa oficial|combust|jeton|"
    r"gratifica|\bDARF\b|MINIST[EÉ]RIO DA FAZENDA|INSTITUTO NACIONAL D[EO] (?:ASSIS|SEGUR)|parcelamento|termo de (?:colabora|fomento)|contrato de gest[aã]o|plano de sa[uú]de|\bparcela\b|descentraliz|\bSIDES\b", re.I)
# Regra calada não informa a perícia, que dava grave nos mesmos casos (01/01/2027): a natureza inocente volta como fraco, com o motivo
_NATUREZA_CALADA = re.compile(r"33(?:50|90)(?:18|36|39|40|41|43|46|48|49|85)|44(?:50|90)(?:41|42|51)")
_MOTIVOS = (
    (re.compile(r"vale|cart|TRANSP|RIOPAR|PLUXEE|TRIVALE|CARD|VEROCHEQUE|refei|TICKET|ALELO|benef|aux", re.I),
     "vale ou cartão de benefício: o crédito do mês é carregado no início do mês"),
    (re.compile(r"est[aá]gi|bolsa|alugue|im[oó]vel|IPTU|garagem|condom|seguro|assinatura|anuidade|licen|SaaS|sa[uú]de|m[eé]dica|UNIMED|AMIL|jeton|gratifica", re.I),
     "obrigação de valor fixo no mês (bolsa, estágio, aluguel, seguro, licença): não há medição dia a dia"),
    (re.compile(r"DARF|MINIST|INSTITUTO|parcelamento", re.I), "guia de tributo ou contribuição: o mês é o do fato gerador, não o de um serviço"),
    (re.compile(r"termo de|gest|parcela|descentraliz|SIDES", re.I), "parcela de contrato de gestão, parceria ou repasse: adianta-se, e a prova fica na prestação de contas"),
    (re.compile(r"di[aá]ria", re.I), "diária de viagem do servidor: paga-se antes de ele viajar"),
    (re.compile("", re.I), "conta de consumo, se o credor for a concessionária (a nota fala em água, energia, gás, telefonia ou correios): o mês é o da fatura, não o de um serviço a medir"))


_SEM_COMBUSTIVEL = re.compile(r"\bsem\b[^.;]{0,60}?combust[ií]ve(?:l|is)", re.I)      # frota locada «sem motorista e sem combustível» é serviço, não consumo

_ADIANTAMENTO = re.compile(r"\badiantamento\b|suprimento de fundos", re.I)      # só troca o motivo de nota já calada; sozinha não inocenta


def motivo_inocente(texto: str) -> str | None:
    """Por que o mês ainda em curso não indica serviço por prestar, na observação ou no nome do credor."""
    m = _FORA.search(_SEM_COMBUSTIVEL.sub(" ", texto))
    if m and _ADIANTAMENTO.search(texto):
        return "adiantamento a servidor: o dinheiro é entregue antes do gasto, e a prova fica na prestação de contas"
    return next(motivo for rx, motivo in _MOTIVOS if rx.search(m.group(0))) if m else None


def antecipada(texto: str, calado: bool = False) -> dict | None:
    """A NL original de serviço cujo período declarado termina ao menos `FOLGA` dias depois da emissão. Função pura.
    `calado` pede só as de natureza inocente, com o motivo."""
    t = re.sub(r"\s+", " ", texto)
    m, nat, obs = _NL.search(t), re.search(r"Natureza (\d{6})", t), re.search(r"Observa[çc][ãa]o (.*?)(?: Emitido/contab| E m i t i d o|$)", t)
    if not (m and nat and obs) or not (_NATUREZA_CALADA.match(nat.group(1)) if calado else nat.group(1) in _NATUREZAS):
        return None
    credor = re.search(r"Credor (.{0,90}?) Natureza", t)
    inocente = motivo_inocente(f"{obs.group(1)} {credor.group(1) if credor else ''}")
    if re.search(r"Anula[çc]|estorno", t[m.start():nat.start()] + obs.group(1), re.I) or bool(inocente) != calado:
        return None
    try:
        em = dt.date(_ano(m.group(5)), int(m.group(4)), int(m.group(3)))
    except ValueError:
        return None
    r = fim_do_periodo(obs.group(1), em.year)
    if not r or not FOLGA <= (r[0] - em).days <= 180:              # mais que isso é mês ou ano digitado errado
        return None
    return {"nl": m.group(2), "ug": m.group(1), "emissao": em, "fim": r[0], "trecho": r[1], **({"inocente": inocente} if inocente else {})}


_ATESTO = re.compile(r"atesta|atesto|medi[çc][ãa]o|fiscaliza[çc][ãa]o", re.I)
_DIFERENCA = re.compile(r"apostilament|repactua|reajust|reequil", re.I)
_MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
_FRASE = re.compile(r"(?:compet[êe]ncia|m[êe]s de|per[íi]odo|servi[çc]os? d[oe]|refer[êe]n)[^.]{0,60}", re.I)
_MES = re.compile(rf"\b({'|'.join(_MESES)}|marco)\s*(?:/|de|-|\s)\s*(20\d\d)|(?<![\d/])(0[1-9]|1[0-2])/(20\d\d)\b", re.I)


def meses_do_atesto(texto: str) -> set[tuple[int, int]]:
    """(ano, mês) que o atesto ou a medição diz ter conferido. Função pura."""
    fora = set()
    for f in _FRASE.finditer(re.sub(r"\s+", " ", texto)):
        for m in _MES.finditer(f.group(0)):
            fora.add((int(m[2]), _MESES.index(m[1].lower().replace("marco", "março")) + 1) if m[1] else (int(m[4]), int(m[3])))
    return fora


def _do_processo(pasta, man, sel):
    cob, por, calados = collections.Counter(), {}, {}
    for d in sel:
        cob["nl_lidas"] += 1
        t = C.ler(pasta, man, d) or ""
        if a := antecipada(t) or antecipada(t, calado=True):
            (calados if a.get("inocente") else por).setdefault((a["ug"], a["nl"]), {**a, "doc": C.numero_doc(d)})
    if por:
        meses, diferenca = set(), False
        for d in C.docs(man):
            diferenca = diferenca or bool(_DIFERENCA.search(str(d.get("titulo") or "")))
            if _ATESTO.search(str(d.get("titulo") or "")):
                meses |= meses_do_atesto(C.ler(pasta, man, d, 60_000) or "")
        for i in por.values():
            i["atestado"] = (i["fim"].year, i["fim"].month) in meses
            i["outro_mes"] = sorted(meses)[-1] if meses and not i["atestado"] else None
            i["diferenca"] = diferenca
    por = por or calados                                           # a calada só aparece onde não há nota de serviço antecipada
    return ([{"processo": C.processo(pasta.name), "itens": sorted(por.values(), key=lambda x: x["nl"])}] if por else []), cob


def forca(itens: list[dict], valor: float) -> tuple[str, str]:
    """Grau do processo = o da nota mais forte, já descontada a explicação que os autos mostram."""
    def nota(i):
        if i.get("outro_mes"):
            return 0, f". Os atestos destes autos falam de outro mês ({i['outro_mes'][1]:02d}/{i['outro_mes'][0]}), não do declarado na nota: provável erro de digitação"
        if (i["fim"] - i["emissao"]).days > 45:
            return 0, ". Faltavam mais de 45 dias para o fim: provável erro de digitação do período"
        if i.get("diferenca") and not i.get("atestado"):
            return 0, ". Há repactuação ou reajuste nestes autos e nenhum atesto do mês declarado: o valor pode ser diferença de período já prestado"
        if not i.get("atestado"):
            return int(i["fim"].month != 12), ". Nenhum atesto lido nestes autos confirma o mês: a nota pode trazer o mês da fatura, não o do serviço"
        cheio = 2 if i["pago"] and valor >= FORTE else 1
        if i["fim"].month == 12:
            return cheio - 1, ". Nota de dezembro: o Estado costuma liquidar antes por causa do fechamento do exercício; conferir se o serviço foi prestado até o dia 31"
        return cheio, ""
    n, r = max((nota(i) for i in itens), key=lambda x: x[0])
    return ("fraco", "medio", "forte")[n], r


def achado(processo: str, itens: list[dict], obs: list[dict]) -> dict:
    """Um achado por processo; `obs` são as OB pagas das NL (mesma UG)."""
    partes, valor = [], 0.0
    for i in itens:
        pagas = [(e, o) for o in obs if o["nl"] == i["nl"] and o["ug_emitente"] == i["ug"] and (e := C.data_br(o["data_emissao"])) and e < i["fim"]]
        i["pago"] = round(sum(float(o["valor"] or 0) for _, o in pagas), 2)
        valor += i["pago"]
        i["frase"] = (f"{i['doc']}: NL {i['nl']}, de {i['emissao']:%d/%m/%Y}, declara \"{i['trecho'][:80]}\", que acaba em {i['fim']:%d/%m/%Y}"
                      + (f"; paga em {min(e for e, _ in pagas):%d/%m/%Y} ({'; '.join(o['numero_ob'] for _, o in pagas[:3])}, R$ {C.fmt(i['pago'])}), "
                         f"{(i['fim'] - min(e for e, _ in pagas)).days} dias antes" if pagas else ""))
    itens.sort(key=lambda i: -i["pago"])
    inocente = next((i["inocente"] for i in itens if i.get("inocente")), None)
    grau, ressalva = ("fraco", "") if inocente else forca(itens, valor)
    partes = [i["frase"] for i in itens[:4]]
    return {"processo": processo, "fonte": "NL nos autos (data/sei_arquivo) e OB do SIAFE", "sinal": "pago_antes_do_fim" if valor else "liquidado_antes_do_fim",
            "grau": grau, "valor_pago_antes": round(valor, 2), "nls": [i["nl"] for i in itens], "docs": [i["doc"] for i in itens][:20],
            "prova": "; ".join(partes) + (f"; e mais {len(itens) - 4} NL" if len(itens) > 4 else ""),
            "porque": f"nota de liquidação anterior ao fim do período que ela declara. Inocente provável: {inocente}" if inocente else ("liquidação exige serviço já prestado (Lei 4.320/1964, art. 63, §2º, III). Inocentes não excluídas: medição parcial até a data da nota; mês "
                       "digitado errado; antecipação prevista no edital (Lei 14.133/2021, art. 145, §1º). O valor é o pago nessas notas, não o dano" + ressalva)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    itens = [i for b in brutos for i in b["itens"]]
    con = C.con_ro()
    try:
        obs = []
        for k in range(0, len(itens), 400):
            lote = itens[k:k + 400]
            obs += C.obs_por_nl(con, {i["nl"] for i in lote}, {i["ug"] for i in lote})
    finally:
        con.close()
    por = collections.defaultdict(dict)
    for o in obs:
        por[o["nl"]][(o["numero_ob"], o["ug_emitente"])] = o
    achados = [achado(b["processo"], b["itens"], [o for i in b["itens"] for o in por[i["nl"]].values()]) for b in brutos]
    C.completar_com_ob(achados)
    for a in achados:                                              # a natureza que só o nome do credor da OB revela
        if "Inocente provável" not in a["porque"] and (motivo := motivo_inocente(a.get("credor") or "")):
            a.update(grau="fraco", porque=f"nota de liquidação anterior ao fim do período que ela declara. Inocente provável: {motivo}")
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
