# -*- coding: utf-8 -*-
"""Nota de liquidação emitida antes de acabar o período que ela mesma declara, e paga antes disso.

ORIGEM (31/12/2026): a perícia achava caso a caso (SEI-260006/058112/2026: vigilância de dezembro, R$ 1.603.084,67, liquidada em 09/12/2026). Os
padrões que já existiam partem do ATESTO (`atesto_antes_do_periodo`); aqui a prova é a observação da própria NL, e vale também onde o atesto não foi
capturado ou não diz o mês. Medida antes de escrever, em 46.956 NL dos autos: 309 processos com pagamento antes do fim do
período (R$ 105.994.424,35 nessas notas; 142 fortes); 143 deles sem sinal do padrão do atesto.

SINAIS
  · `pago_antes_do_fim` (forte a partir de R$ 50 mil, senão medio): há OB paga desta NL (mesma UG) emitida antes do último dia do período; diz quantos dias faltavam.
  · `liquidado_antes_do_fim` (medio): só a liquidação é antecipada (nenhuma OB anterior ao fim na base).

FORA, por código: folga menor que 4 dias; compra de bem; conta de consumo, vale, benefício, bolsa, aluguel, seguro, licença e assinatura (o «mês» é de
cobrança, não de serviço prestado); guia de tributo e INSS; parcela de termo de colaboração, de fomento ou de contrato de gestão, que se adianta; anulação.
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
    r"vale[- ]?(?:transporte|refei|aliment)|TRANSP\.?\s?PASS|PLUXEE|TRIVALE|TICKET|\bALELO\b|benef[ií]cio|est[aá]gi|\bbolsas?\b|aux[ií]lio|assist[eê]ncia m[eé]dica|"
    r"UNIMED|\bAMIL\b|alugue|loca[cç][aã]o de im[oó]vel|garagem|condom[ií]n|seguro|assinatura|anuidade|licen[cç]a|\bSaaS\b|di[aá]rias?\b|PRODERJ|imprensa oficial|combust|jeton|"
    r"gratifica|\bDARF\b|MINIST[EÉ]RIO DA FAZENDA|INSTITUTO NACIONAL D[EO] (?:ASSIS|SEGUR)|parcelamento|termo de (?:colabora|fomento)|contrato de gest[aã]o|plano de sa[uú]de|\bparcela\b", re.I)


def antecipada(texto: str) -> dict | None:
    """A NL original de serviço cujo período declarado termina ao menos `FOLGA` dias depois da emissão. Função pura."""
    t = re.sub(r"\s+", " ", texto)
    m, nat, obs = _NL.search(t), re.search(r"Natureza (\d{6})", t), re.search(r"Observa[çc][ãa]o (.*?)(?: Emitido/contab| E m i t i d o|$)", t)
    if not (m and nat and obs) or nat.group(1) not in _NATUREZAS:
        return None
    credor = re.search(r"Credor (.{0,90}?) Natureza", t)
    if re.search(r"Anula[çc]|estorno", t[m.start():nat.start()] + obs.group(1), re.I) or _FORA.search(f"{obs.group(1)} {credor.group(1) if credor else ''}"):
        return None
    try:
        em = dt.date(_ano(m.group(5)), int(m.group(4)), int(m.group(3)))
    except ValueError:
        return None
    r = fim_do_periodo(obs.group(1), em.year)
    if not r or not FOLGA <= (r[0] - em).days <= 180:              # mais que isso é mês ou ano digitado errado
        return None
    return {"nl": m.group(2), "ug": m.group(1), "emissao": em, "fim": r[0], "trecho": r[1]}


def _do_processo(pasta, man, sel):
    cob, por = collections.Counter(), {}
    for d in sel:
        cob["nl_lidas"] += 1
        if a := antecipada(C.ler(pasta, man, d) or ""):
            por.setdefault((a["ug"], a["nl"]), {**a, "doc": C.numero_doc(d)})
    return ([{"processo": C.processo(pasta.name), "itens": sorted(por.values(), key=lambda x: x["nl"])}] if por else []), cob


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
    partes = [i["frase"] for i in itens[:4]]
    return {"processo": processo, "fonte": "NL nos autos (data/sei_arquivo) e OB do SIAFE", "sinal": "pago_antes_do_fim" if valor else "liquidado_antes_do_fim",
            "grau": "forte" if valor >= FORTE else "medio", "valor_pago_antes": round(valor, 2), "nls": [i["nl"] for i in itens], "docs": [i["doc"] for i in itens][:20],
            "prova": "; ".join(partes) + (f"; e mais {len(itens) - 4} NL" if len(itens) > 4 else ""),
            "porque": ("liquidação exige serviço já prestado (Lei 4.320/1964, art. 63, §2º, III). Inocentes não excluídas: medição parcial até a data da nota; mês "
                       "digitado errado; antecipação prevista no edital (Lei 14.133/2021, art. 145, §1º). O valor é o pago nessas notas, não o dano")}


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
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
