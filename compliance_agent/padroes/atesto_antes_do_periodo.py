# -*- coding: utf-8 -*-
"""Atesto (e pagamento) ANTES do fim do período ou do evento faturado — liquidação de serviço que ainda não ocorreu.

ORIGEM (perícia por agente, 18/11/2026):
  · Buzzline × SETUR, SEI-050001/000054/2026: atestado (doc 182) de 04/11/2026 declara "executados" os serviços da
    NF 77 (doc 179, montagem de stand na FESTURIS, "Período 06 a 11 de novembro de 2026"); OB 2026OB01391/01392 de
    09/11/2026 — pago antes de a feira acabar. Idem SEI-050001/000001/2025 (NF 1378 "PERÍODO: DE 07 A 24 DE JULHO DE
    2025" atestada em 14/07/2025, 2025OB00781 de 17/07/2025).
  · SEEDUC transporte complementar, SEI-030001/041050/2025: "Novembro e Dezembro 2025" atestados em 11/12/2025.
Já existia o FZ1 do 360 (`compliance_agent/sei/fiscalizacao.py`), que só lê o período escrito NO PRÓPRIO atesto.
Este padrão o estende: segue as NFs que o atesto cita pelo id SEI ("NF 77(145642059)") e lê o período na NF, e
cruza com a OB paga do SIAFE.

SINAL, atesto a atesto: data da ÚLTIMA assinatura do atesto < último dia do período (do atesto ou das NFs citadas).
  · forte  = além disso há OB PAGA do processo, DA MESMA competência, emitida entre o atesto e o fim do período, ou o
             atesto é anterior ao INÍCIO do período; exige 4 dias ou mais de folga;
  · medio  = só o atesto é antecipado; fora de dezembro, mês citado só pelo nome (sem nota que o confirme) para aqui;
  · fraco  = folga > 45 dias, ou mês só pelo nome, fora de dezembro e sem OB da competência (erro de digitação provável).
MEDIÇÃO 24/12/2026 (128 atestos lidos no original; a regra foi ajustada nesta amostra): fortes falsos 8 → 1, reais
calados 13 → 0. Vault: refatoracao/atesto-antes-do-periodo-medicao-20261224.md.

PEDIDO DE LIQUIDAÇÃO (31/12/2026, DEGASE): sem peça chamada «atesto», vale o despacho que solicita ou formaliza a liquidação e diz o mês;
«Competência» e «Mês de referência» do cabeçalho dele são os do pagamento e não contam sozinhos.

NATUREZA INOCENTE (01/01/2027): conta de consumo, vale, bolsa, estágio, aluguel e valor fixo voltam como fraco, com o motivo, um por processo
e só onde não há outro achado. Calada, a regra não informava a perícia, que dava grave nos mesmos casos.

EXPLICAÇÕES INOCENTES TRATADAS POR CÓDIGO: concessionária (o "mês" é o ciclo de leitura — 341 FP medidos no FZ1);
atesto cancelado; "período" que é de VIGÊNCIA/garantia/aditivo do contrato (não do serviço); período só com mês
sem ano não é lido. NÃO tratadas (ficam para quem abre): pré-produção/montagem que de fato termina antes do evento
(a NF fatura o evento inteiro, então o atesto continua cobrindo dias futuros); antecipação autorizada no contrato
(Lei 14.133 art. 145 §1º). Indício para requerer documentos, não acusação.

Norma: Lei 4.320/1964 arts. 62 e 63 (liquidação = direito adquirido, com base na prestação efetiva); Lei 14.133/2021
art. 140 e art. 145 (vedação de pagamento antecipado).
"""
from __future__ import annotations

import calendar
import re
from datetime import date

from compliance_agent.padroes import _pagamento_comum as C

ID = "atesto_antes_do_periodo"

TIT_ATESTO = re.compile(
    r"atestad[oa] de realiza|atesto|relat[oó]rio (t[eé]cnico )?(de|da comiss[aã]o de) fiscaliza|"
    r"termo de recebimento|recebimento (provis[oó]rio|definitivo)", re.I)
TIT_NF = re.compile(r"nota[\s_]+fiscal|\bnfs|nfse|danfse|\bNF-?e?\b|fatura", re.I)
# o atesto que cita a nota só pelo número: «nota fiscal nº 90» × «Anexo NFe 90 FAETEC (149249949)» (SEI-260005/008712/2026)
_RE_NUM_NF = re.compile(r"nota fiscal\s*(?:eletr[oô]nica\s*)?(?:n\s*[º°o.]*)?\s*:?\s*(\d{1,9})\b", re.I)

_CONCESSIONARIA = re.compile(
    r"\bCEG\b|naturgy|g[aá]s natural|\blight\b|\benel\b|\bampla\b|cedae|[aá]guas do rio|igu[aá] saneamento|"
    r"rio\+saneamento|energia el[eé]trica|telefonia|embratel|correios|fornecimento de [aá]gua|esgot", re.I)
_A = r"\s*(?:a|à|á|ate|até|e|-|–)\s*"
_PER = r"per[ií]odo\b[^0-9\n]{0,25}?"
_P1 = re.compile(_PER + r"(\d{1,2}/\d{1,2}/\d{4})" + _A + r"(\d{1,2}/\d{1,2}/\d{4})", re.I)
# o ano pode vir nas duas pontas: «entre 03 de março de 2026 a 20 de março de 2026» (SEI-400001/000429/2026)
_P2 = re.compile(_PER + r"(?:de\s+)?(\d{1,2})(?:\s+de\s+" + C.MES + r"(?:\s+de\s+20\d{2})?)?" + _A + r"(\d{1,2})\s+de\s+" + C.MES
                 + r"\s+(?:de\s+)?(\d{4})", re.I)
# Lista de dias antes do intervalo ("PERÍODO: 15, 16, 22, 23 E 28/02 À 09/03 DE 2025") — o início é o 1º dia.
_LISTA = r"((?:\d{1,2}\s*(?:,|e)\s*)*)"
_P3 = re.compile(_PER + _LISTA + r"(\d{1,2})/(\d{1,2})" + _A + r"(\d{1,2})/(\d{1,2})\s*(?:de\s+|/)\s*(\d{4})", re.I)
_P4 = re.compile(_PER + r"(\d{1,2})\s+de\s+" + C.MES + r"\s+(?:de\s+)?(\d{4})", re.I)
_P5 = re.compile(r"(?:servi[cç]os?|fornecimento|presta[cç][aã]o|repasse)[^.]{0,60}?(?:m[eê]s(?:es)?\s+de|"
                 r"referentes?\s+ao\s+m[eê]s\s+de)\s+" + C.MES + r"(?:\s*(?:,|e|a)\s*" + C.MES + r")*"
                 r"\s*(?:de\s*|/\s*)?(\d{4})", re.I)
# «Período Vigente do Contrato: 06/01/2026 à 06/01/2027» é o prazo do contrato (31/12/2026: 52 achados falsos em 51 processos)
_NAO_SERVICO = re.compile(r"vig[eê]ncia|per[ií]odo\s+vigente|garantia|aditivo|prorroga|contratual|validade|inscri[cç]", re.I)
# «Competência Dezembro/2026», «período de JUNHO de 2026», «dezembro antecipado 2026» (24/12/2026: 13 de 55 reais escapavam)
# «Mês de referência – Dezembro/2026» (27/12/2026, FAETEC × IATR, SEI-260005/011675/2026: atestado em 01/12, pago em 15/12)
# «referente ao Mês de Dezembro/2024», «no período de Novembro e Dezembro de 2025» (31/12/2026, UENF × Ferthymar e DEGASE)
_P6 = re.compile(r"(?:compet[eê]ncia|per[ií]odo\s+de|m[eê]s\s+(?:de\s+)?refer[eê]ncia|nota fiscal\b[^.]{0,40}?referente\s+a|"
                 r"referentes?\s+aos?\s+m[eê]s(?:es)?\s+de)\s*[:–-]?\s*(?:" + C.MES + r"\s*(?:,|\be\b)\s*)*" + C.MES
                 + r"\s*(?:antecipad[oa]\s*)?(?:de\s*|/\s*)?(20\d{2})", re.I)
# Intervalo escrito sem a palavra «período»: «fevereiro/2024 (23/01/2024 a 22/02/2024)». Só serve para ENCERRAR o ciclo.
_CICLO = re.compile(r"(\d{1,2}/\d{1,2}/\d{4})" + _A + r"(\d{1,2}/\d{1,2}/\d{4})", re.I)
# «Apresentação do artista X …, nos teatros A - 04/12 e B - 06/12»: o dia do serviço está no atesto e o mês é só o rótulo do formulário
_APRESENTACAO = re.compile(r"apresenta[cç](?:[aã]o|[oõ]es)\s+(?:art[ií]stica\s+)?d[aeo]s?\s[^.;]{0,300}", re.I)
_DIA_MES = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(20\d{2}))?(?![\d/])")
_QUINZENA1 = re.compile(r"(?:1\s*[ªa°º]|primeira)\s*quinzena", re.I)
_QUINZENA2 = re.compile(r"(?:2\s*[ªa°º]|segunda)\s*quinzena", re.I)
_DECLARADA = re.compile(r"antecipad[oa]|antecipa[cç][aã]o|adiantamento|posterior(?:es)?\s+glosa|glosa\s+posterior|"
                        r"v[eê]m sendo (?:executad|prestad)|(?:fechamento|encerramento) do exerc[ií]cio", re.I)
# «Competência: Dezembro/2025» solta é o campo da nota eletrônica (mês da emissão; CENTRAL × RIKI, SEI-100006/001319/2025)
_COMPET_DO_SERVICO = re.compile(r"(?:servi[cç]os?|obriga[cç][oõ]es|loca[cç][aã]o)\b[^.]{0,80}?compet[eê]ncia|valor mensal", re.I)
FOLGA_MIN_FORTE = 4     # 1–3 dias antes do fim do mês (3STRUCTURE, OB de 30/12) é calendário, não prova de antecipação
_RE_EMISSAO = re.compile(r"(?:data\s+(?:e\s+hora\s+)?(?:de\s+|da\s+)?emiss[ãa]o(?:\s+da\s+nfs-e)?)[^0-9]{0,30}"
                         r"(\d{2}/\d{2}/\d{4})", re.I)
# Concessionária pelo NOME do credor (o texto do atesto nem sempre diz "telefonia"): OI, Cooperativa de Eletrificação…
CREDOR_CONCESSIONARIA = re.compile(r"\bOI S\.?A|TELEMAR|\bCLARO\b|TELEF[OÔ]NICA|\bVIVO\b|\bTIM S|EMBRATEL|LIGHT S|"
                                   r"\bENEL\b|AMPLA|\bCEG\b|NATURGY|CEDAE|[ÁA]GUAS D|COOPERATIVA DE ELETR|ENERGISA|"
                                   r"IGU[AÁ]|CORREIOS|EMPRESA BRASILEIRA DE CORREIOS|PROLAGOS|RIO\+ ?SANEAMENTO|"
                                   # autarquia municipal de água (SAAE, SEI-360017/000181/2026): conta de consumo
                                   r"\bSAAE\b|AUT[OÔ]N\w*\.? DE (?:CAPTA[CÇ][AÃ]O DE )?[AÁ]GUA|AUTARQ\S* ?\w*\.? ?DE [AÁ]GUA", re.I)
# Com ou sem parênteses («Documento SEI 89355564.», SEI-260009/000030/2024): só conta o número que é o id de uma nota do processo
_RE_IDSEI = re.compile(r"\b(\d{7,10})\b")
# O pedido de liquidação diz o mês que se paga quando o atesto é só carimbo na nota (31/12/2026, DEGASE: cinco contratos com
# «Novembro e Dezembro de 2025» liquidados de 01 a 16/12 e nenhuma peça chamada «atesto»)
TIT_LIQUIDACAO = re.compile(r"despacho de (?:solicita|formaliza)\S* de liquida|despacho de liquida", re.I)
# «MÊS DE REFERÊNCIA Outubro de 2024» no formulário da Casa Civil e da Segov cobre notas de julho a outubro (SEI-420001/003297/2024)
_DO_PAGAMENTO = re.compile(r"compet|m[eê]s\s+(?:de\s+)?refer", re.I)
_REPASSE = re.compile(r"repasse financeiro|fundo municipal", re.I)      # transferência não tem serviço a medir (SEI-080001/000490/2026)
# Diária de viagem do servidor é paga antes de ele viajar: não é serviço de fornecedor (SEI-270003/005311/2026)
_DIARIA_DE_VIAGEM = re.compile(r"cotas? de di[aá]rias?|di[aá]rias?\b[^.]{0,60}\bviage(?:m|ns)|viagem a servi[cç]o", re.I)
TIT_ALVO = re.compile("|".join((TIT_ATESTO.pattern, TIT_NF.pattern, TIT_LIQUIDACAO.pattern)), re.I)
# Valor fixo do mês, sem prestação a medir dia a dia (medição de 24/12/2026: 10 lidos no original, 10 falsos)
VALOR_FIXO = re.compile(r"bolsist|bolsas?\s+(?:de|dos|d[ao]s)\b|est[aá]gi[aá]ri|integra[cç][aã]o empresa|\bCIEE\b|folha de pagamento|"
                        r"licen[cç]as? de uso|assinatura (?:anual|mensal)|anuidade|v[ií]nculo associativo|"
                        r"seguro (?:auto|de vida|predial)|vagas? (?:mensa(?:l|is)|de garagem)|ap[oó]lice|inscri[cç][aã]o d[eo]\b|aluguel|"
                        r"loca[cç][aã]o (?:de|do) im[oó]ve|condom[ií]nio", re.I)


# Nota de mercadoria: o que se atesta é a entrega, e ela acontece num dia; o mês escrito no atesto não é período de serviço
# (24/12/2026, conferido no original: Teltronic, SEI-420001/004411/2024, compra de 282 rádios já inventariados)
_NOTA_MERCADORIA = re.compile(r"\bDANFE\b|natureza da opera[cç][aã]o[^.]{0,60}?(?:venda|revenda|remessa)|"
                              r"(?:re)?venda (?:de|d[ao]) (?:mercadoria|produ[cç][aã]o)", re.I)


def periodos(texto: str) -> list[tuple[date | None, date, str]]:
    """[(início, fim, trecho)] dos períodos de SERVIÇO escritos no texto (vigência/garantia ficam fora)."""
    t = re.sub(r"\s+", " ", texto or "")
    out = []

    def ok(m) -> bool:
        return not _NAO_SERVICO.search(t[max(0, m.start() - 70):m.start() + 28])   # "Período contratual: …"

    for m in _P1.finditer(t):
        a, b = C.data_br(m[1]), C.data_br(m[2])
        if b and ok(m):
            out.append((a, b, m[0]))
    for m in _P2.finditer(t):
        mf, ano = C.mes_num(m[4]), int(m[5])
        mi = C.mes_num(m[2]) if m[2] else mf
        b, a = C.data_ymd(ano, mf, m[3]), C.data_ymd(ano if (mi or 0) <= (mf or 0) else ano - 1, mi, m[1])
        if b and ok(m):
            out.append((a, b, m[0]))
    for m in _P3.finditer(t):
        ano = int(m[6])
        b = C.data_ymd(ano, m[5], m[4])
        dia_ini = re.match(r"\d{1,2}", m[1])[0] if m[1] else m[2]
        a = C.data_ymd(ano if int(m[3]) <= int(m[5]) else ano - 1, m[3], dia_ini)
        if b and ok(m):
            out.append((a, b, m[0]))
    for m in _P4.finditer(t):
        b = C.data_ymd(m[3], C.mes_num(m[2]), m[1])
        if b and ok(m) and not any(x[2].startswith(m[0][:20]) for x in out):
            out.append((b, b, m[0]))
    for m in _P5.finditer(t):
        meses = [C.mes_num(x) for x in re.findall(C.MES, m[0], re.I)]
        ano, mf = int(m.groups()[-1]), max(x for x in meses if x)
        if 2000 < ano < 2100:
            b = date(ano, mf, calendar.monthrange(ano, mf)[1])
            out.append((date(ano, min(x for x in meses if x), 1), b, m[0]))
            if _QUINZENA1.search(t[m.start():m.end() + 40]) and not _QUINZENA2.search(t[m.start():m.end() + 40]):
                out[-1] = (out[-1][0], date(ano, mf, 15), m[0])
    # Só na falta de outro período: ao lado dele, «competência janeiro/2027» é o mês do pagamento, não o do serviço
    for m in (_P6.finditer(t) if not out else ()):
        ano, mf = int(m[3]), C.mes_num(m[2])
        q1 = _QUINZENA1.search(t[m.start():m.end() + 40]) and not _QUINZENA2.search(t[m.start():m.end() + 40])
        b = date(ano, mf, 15 if q1 else calendar.monthrange(ano, mf)[1])
        perto = t[max(0, m.start() - 25):m.start()]     # «execução contratual, …, referente ao período de dezembro» é serviço
        if not _NAO_SERVICO.search(perto) and not any((x[1].year, x[1].month) == (ano, mf) for x in out):
            mi = min((x for x in map(C.mes_num, re.findall(C.MES, m[0], re.I)) if x <= mf), default=mf)
            out.append((date(ano, mi, 1), b, m[0]))
    return [p for p in out if 2000 < p[1].year < 2100]


# «serviços dos meses de novembro e dezembro, notas fiscais, nº 570», «mês de Dezembro/26»: sem o ano de quatro dígitos nada era lido.
# 30/12/2026, CEASA × Akron (SEI-020004/000083/2026, atesto de 03/12, OB de 11/12). Num nó: 624 atestos assim, 87 antes do fim do mês.
_MES_SEM_ANO = re.compile(r"(?:servi[cç]os?|presta[cç][aã]o)[^.]{0,60}?m[eê]s(?:es)?\s+de\s+(?:" + C.MES + r"\s*(?:,|\be\b)\s*)*"
                          + C.MES + r"(?!\s*(?:de\s*|/\s*|a\s+|antecipad[oa]\W*)*(?:20\d{2}|" + C.MES + r"))(?:\s*/\s*(\d{2})\b(?!/))?", re.I)

_PARCIAL = re.compile(r"\s*parcial\s*\(\s*\d{1,2}(?:/\d{1,2})?\s+a\s+(\d{1,2})/(\d{1,2})", re.I)


def mes_sem_ano(texto: str, assinado: date) -> list[tuple[date, date, str]]:
    """O mês escrito sem ano, no ano mais perto da assinatura. A mais de 31 dias dela é mês digitado errado: não se lê."""
    t = re.sub(r"\s+", " ", texto or "")
    m = _MES_SEM_ANO.search(t)
    if not m or _NAO_SERVICO.search(t[max(0, m.start() - 70):m.start() + 28]):
        return []
    mf = [C.mes_num(x) for x in re.findall(C.MES, m[0], re.I)][-1]
    anos = [2000 + int(m.groups()[-1])] if m.groups()[-1] else [assinado.year - 1, assinado.year, assinado.year + 1]
    fim = min((date(a, mf, calendar.monthrange(a, mf)[1]) for a in anos), key=lambda d: abs((d - assinado).days))
    if (p := _PARCIAL.match(t, m.end())) and int(p[2]) == mf and (d := C.data_ymd(fim.year, mf, p[1])):
        fim = d                                                        # «dezembro parcial (01 a 15/12/2024)»: acaba no dia 15
    return [(fim.replace(day=1), fim, m[0])] if abs((fim - assinado).days) <= 31 else []


def so_o_mes(trecho: str) -> bool:
    """O período saiu só do NOME do mês («serviços do mês de julho/2026»), sem dia de início e fim."""
    return not re.search(r"\d{1,2}\s*(?:/|de\s|a\s|à\s|at)", re.sub(r"20\d{2}", "", trecho), re.I)


def _apresentacao_ja_feita(texto: str, assinado: date) -> bool:
    """O atesto diz o dia de cada apresentação e todos já tinham passado (Giro Cultural, SEI-180002/003728/2026: dia 01/12, atesto em 03/12)."""
    t = re.sub(r"\s+", " ", texto or "")
    dias = [d for m in _APRESENTACAO.finditer(t) for x in _DIA_MES.finditer(m[0]) if (d := C.data_ymd(x[3] or assinado.year, x[2], x[1]))]
    return bool(dias) and max(dias) <= assinado


def _ciclo_fechado(texto: str, assinado: date, fim: date) -> bool:
    """O texto traz o intervalo exato do ciclo e ele já tinha acabado no dia do atesto."""
    t = re.sub(r"\s+", " ", texto or "")
    fins = [b for m in _CICLO.finditer(t) if (a := C.data_br(m[1])) and (b := C.data_br(m[2]))
            and 0 <= (b - a).days <= 62 and abs((b - fim).days) <= 45
            and not _NAO_SERVICO.search(t[max(0, m.start() - 70):m.start()])]
    return bool(fins) and max(fins) <= assinado


# Cartão de benefício (vale-refeição/alimentação): o crédito do mês é carregado no INÍCIO do mês — "serviços do mês
# de maio" pagos em 12/05 é o modelo do produto, não antecipação (VR, Green Card, Trivale: 1ª varredura, 19/11/2026).
# «refeições» sozinha saiu em 31/12/2026: calava todo contrato de comida pronta (Nova Rodovia, SEI-030002/000633/2025)
VALE_BENEFICIO = re.compile(r"vale[- ]?(refei|alimenta)|benef[ií]cios e servi|cart[aã]o[- ](alimenta|"
                            r"refei)|institui[cç][aã]o de pagamento|aux[ií]lio[- ](alimenta|refei)|green card|\bVR\b|"
                            r"trivale|ticket|sodexo|pluxee|alelo", re.I)


# Regra calada não informa a perícia, que dava grave nos mesmos casos (01/01/2027): a natureza inocente volta como fraco, com o motivo
CONSUMO = "conta de consumo: o mês é o da fatura da concessionária, não o de um serviço a medir até o último dia"
VALE = "vale ou cartão de benefício: o crédito do mês é carregado no início do mês"
_CALADOS = ((_CONCESSIONARIA, 4000, CONSUMO), (VALE_BENEFICIO, 6000, VALE),
            (VALOR_FIXO, 6000, "obrigação de valor fixo no mês (bolsa, estágio, aluguel, seguro, licença): não há medição dia a dia"))


def motivo_inocente(texto_atesto: str, liquidacao: bool = False) -> str | None:
    """Por que, neste documento, o mês ainda em curso não indica serviço por prestar."""
    for rx, teto, motivo in _CALADOS:
        if rx.search(texto_atesto[:teto]):
            return motivo
    if liquidacao and _REPASSE.search(texto_atesto[:6000]):
        return "repasse financeiro entre entes: a transferência não tem serviço a medir"
    if liquidacao and _DIARIA_DE_VIAGEM.search(texto_atesto[:6000]):
        return "diária de viagem do servidor: paga-se antes de ele viajar"
    return None


def avaliar_atesto(texto_atesto: str, nfs: dict[str, str], pelo_numero: dict[str, str] | None = None,
                   liquidacao: bool = False, calado: bool = False) -> dict | None:
    """Um atesto + {id SEI: texto} das NFs que ele cita → pior antecipação, ou None. `pelo_numero` = notas citadas só pelo
    número: servem para INOCENTAR (mercadoria, período fechado), nunca para acusar. O número se repete entre meses e a
    «COMPETENCIA: MARCO/2026» do modelo da NFS-e é o mês da nota, não o período do serviço (medido 27/12/2026: ~50 avisos
    novos no acervo, ~30 de agência de publicidade)."""
    inocente = motivo_inocente(texto_atesto, liquidacao)
    if bool(inocente) != calado:                                       # `calado` pede só os de natureza inocente, com o motivo
        return None
    assinado = C.data_do_atesto(texto_atesto)
    if not assinado:
        return None
    cands = [(p, "o próprio pedido de liquidação" if liquidacao else "o próprio atesto") for p in periodos(texto_atesto) or mes_sem_ano(texto_atesto, assinado)]
    if liquidacao and any(re.match("per", p[2], re.I) for p, _ in cands):     # a do cabeçalho é a do pagamento
        cands = [(p, o) for p, o in cands if not _DO_PAGAMENTO.match(p[2])]
    if liquidacao:                                                     # sozinha, só vale se junta o mês em curso a outro
        cands = [(p, o) for p, o in cands if not _DO_PAGAMENTO.match(p[2]) or (p[0].month, p[0].year) != (p[1].month, p[1].year)]
    das_nfs, fechado, mercadoria = [], False, False
    for idsei, t in nfs.items():
        mercadoria = mercadoria or bool(t and _NOTA_MERCADORIA.search(t[:6000]))
        if t and not _CONCESSIONARIA.search(t[:4000]):
            das_nfs += [(p, f"NF ({idsei})") for p in periodos(t)]
            fechado = fechado or any(_ciclo_fechado(t, assinado, p[1]) for p, _ in cands)
    for t in (pelo_numero or {}).values():
        mercadoria = mercadoria or bool(t and _NOTA_MERCADORIA.search(t[:6000]))
        ps = periodos(t) if t and not _CONCESSIONARIA.search(t[:4000]) else []
        fechado = fechado or bool(ps) and all(p[1] <= assinado for p in ps)
    fechado = fechado or _apresentacao_ja_feita(texto_atesto, assinado)
    # A nota diz o período de verdade: se todas já tinham fechado, o mês do atesto é o do pagamento ou foi digitado errado
    if das_nfs and all(p[1] <= assinado for p, _ in das_nfs):
        fechado = True
    if mercadoria and not das_nfs:
        fechado = True
    cands = [(p, o) for p, o in cands if not (so_o_mes(p[2]) and (fechado or _ciclo_fechado(texto_atesto, assinado, p[1])))]
    cands += [(p, o) for p, o in das_nfs if (p[1] - assinado).days <= 366 and not VALOR_FIXO.search(p[2])]     # «15/10/2028» na nota de 2025 é erro de leitura
    # NF emitida DEPOIS da data do atesto que a atesta: a data do atesto está errada (JRF × CEASA, SEI-020004/000013/2025
    # doc 30: período de fevereiro "assinado" em 10/02, NFS-e de 10/03) — vira fraco, não antecipação
    emissoes = [d for tx in [texto_atesto, *nfs.values()] for d in (C.data_br(x) for x in _RE_EMISSAO.findall(tx or ""))
                if d]
    nf_posterior = any(d > assinado for d in emissoes)
    pior = None
    for (ini, fim, tr), onde in cands:
        folga = (fim - assinado).days
        if folga > 0 and (pior is None or folga > pior["folga"]):
            pior = {"assinado": assinado, "inicio": ini, "fim": fim, "folga": folga, "trecho": tr, "onde": onde,
                    "antes_do_inicio": bool(ini and ini > assinado), "nf_posterior_ao_atesto": nf_posterior,
                    "so_o_mes": so_o_mes(tr), "nota_confirma": any(p[1] > assinado for p, _ in das_nfs),
                    "competencia_solta": bool(re.match(r"compet", tr, re.I)) and ini.month == fim.month and not _COMPET_DO_SERVICO.search(texto_atesto),
                    "declarada": bool(_DECLARADA.search(texto_atesto[:6000]))}
    return {**pior, "inocente": inocente} if pior and inocente else pior


# ───────────────────────────── EVENTO (26/12/2026) ─────────────────────────────
# ORIGEM: Seas × Volume. SEI-070001/002062/2025 (6ª Conferência das Cidades, 11 a 13/08/2025; atesto de 08/08, NL de 11/08,
# 2025OB00555 de 13/08) e SEI-070001/002676/2024 (G20 Social, 14 a 16/11/2024; recebimento definitivo e atesto de 06/11,
# 2024OB00649 de 12/11). `periodos` calava nos dois: exige a palavra «período», e a data do segundo só está na planilha.
TIT_ORDEM = re.compile(r"solicita[cç][aã]o de servi|ordem de servi|formul[aá]rio de solicita|planilha|or[cç]amento", re.I)
TIT_NL = re.compile(r"nota de liquida[cç]", re.I)
_DL = r"\d{1,2}(?:\s*(?:,|e|a|à|até|-|–|\s)\s*\d{1,2}(?!\d))*"
_AN = r"(?:\s*de\s*|\s*/\s*|\s+)(20\d{2})"
_DATAS = (
    re.compile(r"(\d{1,2})/(\d{1,2})/(20\d{2})" + _A + r"(\d{1,2})/(\d{1,2})/(20\d{2})", re.I),                 # dd/mm/aaaa a dd/mm/aaaa
    re.compile(r"(\d{1,2})/(\d{1,2})" + _A + r"(\d{1,2})/(\d{1,2})/(20\d{2})", re.I),                           # dd/mm a dd/mm/aaaa
    re.compile(r"(\d{1,2})\s+de\s+" + C.MES + _A + r"(\d{1,2})\s+de\s+" + C.MES + _AN, re.I),                  # dd de mês a dd de mês
    re.compile(r"(" + _DL + r")\s*/\s*(\d{1,2})\s*/\s*(20\d{2})", re.I),                                       # 14,15 e 16/11/2024
    re.compile(r"(" + _DL + r")\s+de\s+" + C.MES + _AN, re.I))                                                 # 11 a 13 de agosto de 2025
_ROTULO_EVENTO = re.compile(r"data\s+(?:de\s+realiza[cç][aã]o\s+)?do\s+evento\s*:?\s*(?:de\s+|dias?\s+)?", re.I)
_CABECALHO_EVENTO = re.compile(r"(?:nome do )?evento\s*:[^:]{3,160}?\bdatas?\s*(?:/\s*hor[aá]rio\s*)?(?:de in[ií]cio\s*)?:\s*(?:de\s+|dias?\s+)?", re.I)
_NOME_EVENTO = (r"(?:evento|congresso|semin[aá]rio|confer[eê]ncia|f[oó]rum|festival|(?<!-)(?<!gunda )(?<!er[cç]a )(?<!arta )(?<!inta )(?<!exta )feira|simp[oó]sio|festividade|"
                r"cerim[oô]nia|exposi[cç][aã]o|expo|week|summit|\d[ªaº°]?\s*edi[cç][aã]o|campeonato|torneio|carnaval|r[eé]veillon)")
_REALIZADO = re.compile(_NOME_EVENTO + r"\b[^;]{0,220}?(?:realizad[oa]s?|a realizar-se|a ser realizad[oa]|ocorrid[oa]|aconteceu|"
                        r"acontecer[aá]|,(?=\s*(?:entre|nos?|em|dos?|de|dias?)\b))\s*(?:na modalidade \w+\s+)?(?:entre\s+|no per[ií]odo\s+|n?os?\s+|em\s+|de\s+|do\s+|d?os\s+)*(?:dias?\s*)?(?=\d)", re.I)
_ADIADO = re.compile(r"\badiad[oa]|adiamento|remarcad[oa]|reagendad[oa]|nova data (?:do|para o) evento", re.I)
# Pagar antes é natural; declarar «executado» antes do evento, não: só cala se o ato não fizer essa declaração
_COTA_OU_AREA = re.compile(r"patroc[ií]ni|cota de participa|loca[cç][aã]o de [aá]rea|aquisi[cç][aã]o de [aá]rea|espa[cç]o (?:na|em) feira", re.I)
_DECLARA_EXECUTADO = re.compile(r"(?:foram|foi|fora)\s+(?:devidamente\s+|integralmente\s+)?(?:executad|prestad|realizad|entregue)[oa]?s?\b|\batest\w+\s+a\s+execu[cç][aã]o\s+integral", re.I)
_INSCRICAO = re.compile(r"inscri[cç][aã]o|inscri[cç][oõ]es", re.I)
_PAGO_ANTES_POR_NATUREZA = re.compile(r"passage(?:m|ns)|ingressos?\b|"
                                      r"anuidade|termo de (?:fomento|colabora[cç][aã]o)|339014|concess[aã]o de di[aá]ria|di[aá]rias? (?:-\s*)?(?:civil|d[oa]s? servidor|e passage|e transla|, transla)|di[aá]rias, transla", re.I)
_SO_PREPARO = re.compile(r"pr[eé][- ]?produ[cç][aã]o|montagem|projeto (?:executivo|arquitet[oô]nico|cenogr[aá]fico)|cria[cç][aã]o de identidade", re.I)
# Item que só existe com o evento acontecendo: desfaz a hipótese de que o pago foi só o preparo
_DIA_DO_EVENTO = re.compile(r"acompanhamento na execu|unidade/di[aá]ria|di[aá]ria\s*8\s*h|recep[cç]ionist|buffet|coffee|coquetel|"
                            r"seguran[cç]a (?:desarmad|do evento)|desmontagem|evento foi (?:entregue|realizado)", re.I)
_ANTECIPACAO_PREVISTA = re.compile(r"(?<!veda)(?<!vedado o )(?:pagamento|parcela)[^.]{0,60}?(?:antecipad[oa]|antes d[oa] (?:evento|realiza))|"
                                   r"art(?:igo|\.)?\s*145\s*,?\s*§\s*1", re.I)
_NL_FEITA = re.compile(r"contabilizado por .{3,80}? em (\d{2})/(\d{2})/(\d{2,4})", re.I)


def _data_do_evento(t: str, pos: int) -> tuple[date, date, int] | None:
    """(início, fim, posição final) da data escrita a partir de `pos`."""
    for k, rx in enumerate(_DATAS):
        m = rx.match(t, pos)
        if not m:
            continue
        g = m.groups()
        if k == 0:
            a, b = C.data_ymd(g[2], g[1], g[0]), C.data_ymd(g[5], g[4], g[3])
        elif k == 1:
            a, b = C.data_ymd(int(g[4]) - (int(g[1]) > int(g[3])), g[1], g[0]), C.data_ymd(g[4], g[3], g[2])
        elif k == 2:
            mi, mf = C.mes_num(g[1]), C.mes_num(g[3])
            a, b = C.data_ymd(int(g[4]) - (mi > mf), mi, g[0]), C.data_ymd(g[4], mf, g[2])
        else:
            dias = [int(x) for x in re.findall(r"\d{1,2}", g[0])]
            mes = g[1] if k == 3 else C.mes_num(g[1])
            a, b = C.data_ymd(g[2], mes, dias[0]), C.data_ymd(g[2], mes, dias[-1])
        if a and b and a <= b and (b - a).days <= 45:
            return a, b, m.end()
    return None


def eventos(texto: str) -> list[tuple[date, date, str]]:
    """[(início, fim, trecho)] das datas de EVENTO escritas no texto: rótulo, cabeçalho de planilha ou «evento X, realizado…»."""
    t = re.sub(r"\s+", " ", texto or "")
    t = re.sub(r"Documento assinado eletronicamente.*?Bras[ií]lia|Documento assinado eletronicamente.*$|" + C._RE_DATA_LOCAL.pattern, " ; ", t, flags=re.I)
    out: list[tuple[date, date, str]] = []
    for rx in (_ROTULO_EVENTO, _CABECALHO_EVENTO, _REALIZADO):
        for m in rx.finditer(t):
            r = _data_do_evento(t, m.end())
            if r and not any(x[:2] == r[:2] for x in out):
                out.append((r[0], r[1], t[max(m.start(), m.end() - 90):r[2]]))
    return out


def _data_nl(texto: str) -> date | None:
    m = _NL_FEITA.search(re.sub(r"\s+", " ", texto or ""))
    return C.data_ymd(int(m[3]) + (2000 if len(m[3]) == 2 else 0), m[2], m[1]) if m else None


def avaliar_evento(texto: str, ordens: dict[str, str], nl: bool = False, unico: tuple | None = None) -> dict | None:
    """Atesto, recebimento ou NL assinado antes do fim do EVENTO. A data vem do próprio texto, da ordem ou planilha que ele cita
    pelo id SEI, ou de `unico` (o processo inteiro só fala de um evento). Inocentes viram None."""
    t = re.sub(r"\s+", " ", texto or "")
    assinado = _data_nl(t) if nl else C.data_do_atesto(t)
    if not assinado:
        return None
    citadas = [ordens[i] for i in dict.fromkeys(re.findall(r"\b(\d{7,10})\b", t)) if i in ordens]
    cands = [(e, "o próprio documento") for e in eventos(t)]
    if not cands:
        cands = [(e, "ordem ou planilha citada") for o in citadas for e in eventos(o)]
    if not cands and unico:
        cands = [(unico, "única data de evento do processo")]
    if not cands or any(e[1] <= assinado for e, _ in cands):       # várias datas e uma já passou: pode ser dela que se fala
        return None
    (ini, fim, tr), onde = max(cands, key=lambda c: c[0][1])
    base = " ".join([t, *citadas])
    if _ADIADO.search(base) or _PAGO_ANTES_POR_NATUREZA.search(t[:6000]) or _ANTECIPACAO_PREVISTA.search(base) \
            or _NOTA_MERCADORIA.search(t[:6000]):
        return None
    cota = bool(_COTA_OU_AREA.search(t[:6000]) or _INSCRICAO.search(t[:6000]))
    if cota and (nl or ini <= assinado or not _DECLARA_EXECUTADO.search(t[:6000])):
        return None
    if _SO_PREPARO.search(t[:6000]) and not _DIA_DO_EVENTO.search(base):
        return None
    return {"assinado": assinado, "inicio": ini, "fim": fim, "folga": (fim - assinado).days, "trecho": tr, "onde": onde,
            "antes_do_inicio": ini > assinado, "ato": "NL" if nl else "atesto", "cota": cota}


def classificar_evento(r: dict, obs: list[dict]) -> tuple[str, list[dict]]:
    """forte = assinado antes de o evento COMEÇAR e OB paga até o último dia; medio = só um dos dois; fraco = folga > 45 dias."""
    pagas = [o for o in obs if (d := C.data_br(o.get("data_emissao"))) and r["assinado"] <= d <= r["fim"]]
    if r["folga"] > 45:
        return "fraco", pagas
    return ("forte" if r["antes_do_inicio"] and pagas and not r.get("cota") else "medio" if r["antes_do_inicio"] or pagas else "fraco"), pagas


_FICHA = re.compile(r"avalia[cç][aã]o (?:d[ae] )?(?:e )?execu[cç][aã]o", re.I)
_PROC_FICHA = re.compile(r"processo\s+do\s+(?:evento\s+)?(?:SEI[- ]?)?(\d{6}/\d{6}/\d{4})|processo\s+do\s+evento.{0,60}?(\d{6}/\d{6}/\d{4})", re.I)


def ficha_de_outro_processo(titulo: str, texto: str, proc: str) -> str | None:
    """Nº do processo no campo «processo do evento» da ficha de avaliação, quando não é o do próprio processo."""
    if not _FICHA.search(titulo or ""):
        return None
    m = _PROC_FICHA.search(re.sub(r"\s+", " ", texto or ""))
    n = m and (m[1] or m[2])
    return n if n and n != proc.replace("SEI-", "") else None


def _pasta(pasta, man, sel):
    nfs, atestos, pedidos = {}, [], []
    for d in sel:
        tit = str(d.get("titulo") or "")
        if TIT_LIQUIDACAO.search(tit) and not re.search(r"cancelad", tit, re.I):
            pedidos.append(d)
        elif TIT_ATESTO.search(tit) and not re.search(r"cancelad", tit, re.I):
            atestos.append(d)
        elif TIT_NF.search(tit):
            m = re.search(r"\(?(\d{7,10})\)?\s*$", tit)
            if m:
                nfs[m[1]] = d
    if not atestos and not pedidos:
        return [], {}
    cache: dict[str, str] = {}

    def txt(d):
        k = str(d.get("i"))
        if k not in cache:
            cache[k] = C.ler(pasta, man, d, teto=60000)
        return cache[k]

    out, calados = [], []
    for d in atestos + pedidos:
        ta = txt(d)
        citadas = {i: txt(nfs[i]) for i in dict.fromkeys(_RE_IDSEI.findall(ta)) if i in nfs}
        nums = {n.lstrip("0") for n in _RE_NUM_NF.findall(ta)} - {""}
        pelo_numero = {i: txt(n) for i, n in nfs.items() if i not in citadas
                       and nums & {x.lstrip("0") for x in re.findall(r"\d+", _RE_IDSEI.sub("", str(n.get("titulo") or "")))}}
        pedido = d in pedidos
        r = avaliar_atesto(ta, citadas, pelo_numero, liquidacao=pedido)
        if not r and not out and (c := avaliar_atesto(ta, citadas, pelo_numero, liquidacao=pedido, calado=True)):
            calados.append({**c, "doc": C.numero_doc(d), "titulo": str(d.get("titulo") or "")[:120]})
        if r and not (pedido and any(x["fim"] == r["fim"] for x in out)):      # o mesmo mês já saiu pelo atesto ou por outro pedido
            out.append({**r, "doc": C.numero_doc(d), "titulo": str(d.get("titulo") or "")[:120]})
    return ([{"tag": pasta.name, "atestos": out, "calados": [] if out else calados}] if out or calados else []), {"atestos_lidos": len(atestos), "pedidos_de_liquidacao_lidos": len(pedidos)}


_TIT_TUDO = re.compile("|".join((TIT_ALVO.pattern, TIT_ORDEM.pattern, TIT_NL.pattern, r"avalia[cç][aã]o")), re.I)


def _pasta_evento(pasta, man, sel) -> tuple[list[dict], dict]:
    """Atestos e NLs anteriores ao fim do evento, e fichas de avaliação que são de outro processo."""
    proc, cache = C.processo(pasta.name), {}

    def txt(d):
        k = str(d.get("i"))
        if k not in cache:
            cache[k] = C.ler(pasta, man, d, teto=60000)
        return cache[k]

    tit = lambda d: str(d.get("titulo") or "")  # noqa: E731
    atos = [d for d in sel if (TIT_ATESTO.search(tit(d)) or TIT_NL.search(tit(d))) and not re.search(r"cancelad", tit(d), re.I)]
    fichas = [{"doc": C.numero_doc(d), "outro": n} for d in sel
              if _FICHA.search(tit(d)) and (n := ficha_de_outro_processo(tit(d), txt(d), proc))]
    ordens, datas = {}, {}
    if atos:
        for d in sel:
            if TIT_ORDEM.search(tit(d)) and (m := re.search(r"(\d{7,10})\)?\s*$", tit(d))):
                ordens[m[1]] = txt(d)
                datas.update({e[:2]: e for e in eventos(ordens[m[1]])})
    unico = next(iter(datas.values())) if len(datas) == 1 else None
    out, legivel = [], bool(datas)
    for d in atos:
        t = txt(d)
        legivel = legivel or bool(eventos(t))
        fala = re.search(_NOME_EVENTO, t[:6000], re.I)
        r = avaliar_evento(t, ordens, nl=not TIT_ATESTO.search(tit(d)), unico=unico if fala else None)
        if r:
            out.append({**r, "doc": C.numero_doc(d), "titulo": tit(d)[:120]})
    cob = {"processos_com_data_de_evento": int(legivel), "fichas_de_avaliacao": sum(bool(_FICHA.search(tit(d))) for d in sel)}
    return ([{"tag": pasta.name, "eventos": out, "fichas": fichas}] if out or fichas else []), cob


def _pasta_tudo(pasta, man, sel):
    a, ca = _pasta(pasta, man, [d for d in sel if TIT_ALVO.search(str(d.get("titulo") or ""))])
    b, cb = _pasta_evento(pasta, man, sel)
    junto = {"tag": pasta.name, "atestos": [], "calados": [], "eventos": [], "fichas": []}
    for x in (*a, *b):
        junto.update(x)
    return ([junto] if a or b else []), {**ca, **cb}


def achado_evento(proc: str, evs: list[dict], fichas: list[dict], ob_p: list[dict]) -> dict:
    """Um achado por processo: o ato mais antecipado, com os demais citados."""
    ordem = {"forte": 0, "medio": 1, "fraco": 2}
    g, pagas, r = min(((*classificar_evento(e, ob_p), e) for e in evs), key=lambda x: (ordem[x[0]], -x[2]["folga"]))
    outros = [e["doc"] for e in evs if e is not r]
    return {"processo": proc, "grau": g, "tipo": "evento",
            "prova": (f"{r['doc']} ({r['ato']}) de {r['assinado']:%d/%m/%Y} — evento lido em {r['onde']}: "
                      f"\"{C.mascarar_cpf(r['trecho'])}\" ({r['inicio']:%d/%m/%Y} a {r['fim']:%d/%m/%Y})"
                      + ("; OB paga até o último dia: " + ", ".join(
                          f"{o['numero_ob']} de {o['data_emissao']} R$ {C.fmt(float(o['valor'] or 0))}" for o in pagas[:6]) if pagas else "")
                      + (f"; no mesmo sentido: {', '.join(outros[:6])}" if outros else "")
                      + "".join(f"; ficha de avaliação {f['doc']} é do processo {f['outro']}" for f in fichas[:3])),
            "dias_antes_do_fim": r["folga"], "antes_do_inicio": r["antes_do_inicio"],
            "obs_pagas_antes_do_fim": [o["numero_ob"] for o in pagas],
            "valor_obs_antes_do_fim": round(sum(float(o["valor"] or 0) for o in pagas), 2) if pagas else None,
            "valor_pago_ob": C.pago(ob_p), "credor": C.credor_nome(ob_p),
            "porque": ("serviço de evento atestado ou liquidado antes de o evento acabar" + (" (antes até de começar)" if r["antes_do_inicio"] else "")
                       + "; já excluídos: adiamento, patrocínio, inscrição, passagem, só montagem ou pré-produção, antecipação prevista"),
            "fonte": "data/sei_arquivo (atesto ou NL × ordem, planilha) × ob_orcamentaria_siafe/_ob_paga (piso)"}


def _competencia_ok(ob: dict, r: dict) -> bool | None:
    """A OB é do mês atestado? None = competência não informada na OB."""
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{4})\s*", str(ob.get("competencia") or ""))
    if not m:
        return None
    ini, k = r["inicio"] or r["fim"], (int(m[2]), int(m[1]))
    return (ini.year, ini.month) <= k <= (r["fim"].year, r["fim"].month)


def classificar(r: dict, obs: list[dict]) -> tuple[str, list[dict]]:
    """(grau, OBs pagas entre o atesto e o fim, DA MESMA competência). 24/12/2026: em dezembro o Estado paga novembro e
    dezembro quase juntos; ligar só pela data dava «forte» pela OB do mês anterior (SEI-260005/000458/2026)."""
    no_prazo = [o for o in obs if (d := C.data_br(o.get("data_emissao"))) and r["assinado"] <= d < r["fim"]]
    pagas_antes = [o for o in no_prazo if _competencia_ok(o, r) is not False]
    r["obs_outra_competencia"] = [o["numero_ob"] for o in no_prazo if _competencia_ok(o, r) is False]
    if r["folga"] > 45 or r.get("nf_posterior_ao_atesto"):
        return "fraco", pagas_antes
    mes_sem_prova = r.get("so_o_mes") and not r.get("nota_confirma") and not any(_competencia_ok(o, r) for o in pagas_antes)
    if mes_sem_prova:                       # só o nome do mês, sem nota nem OB que o confirme: pode ser erro de digitação
        return ("medio" if r["fim"].month == 12 else "fraco"), pagas_antes
    if r.get("so_o_mes") and not r.get("nota_confirma") and r["fim"].month != 12:
        return "medio", pagas_antes         # fora de dezembro a OB do mês não prova serviço em aberto (22 de 30 falsos)
    if (pagas_antes or r["antes_do_inicio"]) and r["folga"] >= FOLGA_MIN_FORTE and not r.get("competencia_solta"):
        return "forte", pagas_antes
    return "medio", pagas_antes


def achado_calado(proc: str, calados: list[dict], ob_p: list[dict]) -> dict:
    """O caso de natureza inocente: um por processo, sempre fraco, com o motivo onde `sinais_regras` o lê."""
    r = max(calados, key=lambda x: x["folga"])
    return {"processo": proc, "grau": "fraco", "tipo": "natureza_inocente",
            "prova": (f"{r['doc']} assinado em {r['assinado']:%d/%m/%Y} — período lido em {r['onde']}: \"{C.mascarar_cpf(r['trecho'])}\" "
                      f"(fim {r['fim']:%d/%m/%Y}, {r['folga']} dia(s) depois)"), "dias_antes_do_fim": r["folga"],
            "valor_pago_ob": C.pago(ob_p), "credor": C.credor_nome(ob_p), "porque": f"atesto anterior ao fim do período escrito. Inocente provável: {r['inocente']}",
            "fonte": "data/sei_arquivo (atesto + NFs citadas pelo id SEI) × ob_orcamentaria_siafe/_ob_paga (piso)"}


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(_TIT_TUDO, _pasta_tudo, so=so, limite=limite)
    con = C.con_ro()
    obs = C.obs_pagas(con, [C.processo(b["tag"]) for b in brutos])
    con.close()
    achados = []
    for b in brutos:
        proc = C.processo(b["tag"])
        ob_p, calados = obs.get(proc, []), b.get("calados") or []
        if any(CREDOR_CONCESSIONARIA.search(o.get("nome_credor") or "") for o in ob_p):
            cob["fora_concessionaria_pelo_credor"] = cob.get("fora_concessionaria_pelo_credor", 0) + len(b["atestos"])
            if calados := calados + [{**r, "inocente": CONSUMO} for r in b["atestos"]]:
                achados.append(achado_calado(proc, calados, ob_p))
            continue
        if any(VALE_BENEFICIO.search(o.get("nome_credor") or "") for o in ob_p):
            cob["fora_cartao_beneficio"] = cob.get("fora_cartao_beneficio", 0) + len(b["atestos"])
            if calados := calados + [{**r, "inocente": VALE} for r in b["atestos"]]:
                achados.append(achado_calado(proc, calados, ob_p))
            continue
        ja = {r["doc"] for r in b["atestos"]}
        if evs := [e for e in b["eventos"] if e["doc"] not in ja]:
            achados.append(achado_evento(proc, evs, b["fichas"], ob_p))
        elif calados and not b["atestos"]:
            achados.append(achado_calado(proc, calados, ob_p))
        for r in b["atestos"]:
            g, pagas = classificar(r, ob_p)
            obs_txt = ", ".join(f"{o['numero_ob']} de {o['data_emissao']} R$ {C.fmt(float(o['valor'] or 0))}"
                                for o in pagas[:6])
            achados.append({
                "processo": proc, "grau": g,
                "prova": (f"{r['doc']} assinado em {r['assinado']:%d/%m/%Y} — período lido em {r['onde']}: "
                          f"\"{C.mascarar_cpf(r['trecho'])}\" (fim {r['fim']:%d/%m/%Y}, {r['folga']} dia(s) depois)"
                          + (f"; OB paga antes do fim: {obs_txt}" if pagas else "")),
                "dias_antes_do_fim": r["folga"], "antes_do_inicio": r["antes_do_inicio"],
                "obs_pagas_antes_do_fim": [o["numero_ob"] for o in pagas],
                "obs_de_outra_competencia_conferir": r["obs_outra_competencia"],
                "antecipacao_declarada": r["declarada"],
                "valor_obs_antes_do_fim": round(sum(float(o["valor"] or 0) for o in pagas), 2) if pagas else None,
                "valor_pago_ob": C.pago(ob_p),
                "credor": C.credor_nome(ob_p),
                "porque": ("atesto anterior ao fim do período de serviço" + (" e anterior ao início" if
                           r["antes_do_inicio"] else "") + ("; o próprio documento declara a antecipação" if r["declarada"] else "")
                           + "; inocentes não excluídas: montagem/pré-produção que "
                           "termina antes do evento, data digitada errada, antecipação contratual (art. 145 §1º)"),
                "fonte": "data/sei_arquivo (atesto + NFs citadas pelo id SEI) × ob_orcamentaria_siafe/_ob_paga (piso)"})
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × SIAFE")
