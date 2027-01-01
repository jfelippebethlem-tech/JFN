# -*- coding: utf-8 -*-
"""Conta de luz, água, telefone ou condomínio que cobra multa e juros porque o próprio órgão pagou a anterior com atraso.

ORIGEM (31/12/2026): a perícia por IA apontou juros ou multa em 110 processos que nenhuma regra acendia; boa parte é linha de
fatura, conta que o código faz. Ex.: SEI-080004/002028/2026 (Enel, doc 141077682): multa R$ 5.326,64, correção R$ 9.386,34 e juros R$ 16.645,98, atestados com o consumo.

SINAL: a linha de encargo IMPRESSA na fatura, com valor, em formato conhecido:
  · Light ....... «Multa 2% + trib conta de 08/2026 : R$ 4.862,94 106,99» (o 1º valor é a conta atrasada, o 2º é a multa)
                 «Multa 2% conta de 02/2026 sobre R$ 1.100,53 22,01» (idem; 1º/01/2027, faltava e perdia a SEEDUC)
                 «Juros mora 1%am: 18 dia(s) sobre R$330,88 1,99»
  · Enel ........ «Multa 5.326,64 Correção Monetária 9.386,34 Juros Moratórios 16.645,98», ou só parte deles («Multa 6.005,25 0,00 0,00 0,00% 0,00»,
                 SEI-080004/002026/2026: 2% da conta anterior). O resumo e a tabela dos itens trazem o mesmo encargo: vale a maior conta, nunca a soma
  · Oi, TIM ..... «MULTA POR ATRASO DE PAGAMENTO CONTA 07/2026 43,86»
  · água ........ «COBRANÇA DE JUROS DE FATURA (11/2025) 0,16»; «MULTA ATRASO 04/2026 63,58 R$», «JUROS-ATRASO 04/2026 11,66 R$» (Águas do Rio)
  · dados ....... «ENCARGOS FINANCEIROS-CONTAS EM ATRASO … Valor (R$) 49,63»
  · condomínio .. «CORRECAO MONET/MULT/JRS 57,70»
  · planilha .... coluna «Juros e Multa - MAR» com a linha «Subtotais: 2.271.182 34.918,54 R$ 25.850,19 R$ …» (SEEDUC,
                 SEI-030001/004950/2026), ou o total logo depois do cabeçalho (SEI-030001/005329/2026). Soma as mesmas faturas: vale a MAIOR das duas contas, nunca a soma.
  forte = R$ 10.000,00 ou mais no processo; medio = de R$ 500,00 até isso; fraco = menos. Linha idêntica conta uma vez (2ª via, boleto em duas
  vias): o total é piso.
FORA: aviso de que HAVERÁ multa («após o vencimento, multa de 2%»), que não é cobrança; coluna de multa sem valor ligado a ela (só contada).
INOCENTES NÃO EXCLUÍDAS: fatura entregue tarde pela concessionária; encargo contestado ou descontado antes de pagar; falta de repasse financeiro.
Achado é o encargo COBRADO e juntado; pagamento só com a OB (`valor_pago_ob`, do processo inteiro).
IRMÃ: `multa_de_tributo_recolhido_tarde` (fisco). Norma: Lei 4.320/1964 art. 63; Lei 14.133/2021 art. 141 (ordem e prazo de pagamento); LRF art. 1º, §1º.
FATURA AGRUPADA: a capa traz o total e cada unidade a sua parte (270042/001055/2022: 656,81 = 207,09 + 268,05 + 181,67); conta-se só a capa.
MEDIÇÃO (1º/01/2027, 16.598 pastas da VM-1): de 61 para 100 processos (forte 20 para 26, médio 27 para 55, fraco 14 para 19), nenhum perdido; encargo lido de
R$ 1.718.619,04 para R$ 2.603.792,48. Acervo inteiro por medir.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "juros_de_conta_paga_em_atraso"
FORTE, MEDIO = 10_000.0, 500.0
_TIT = re.compile(r"fatura|planilha|\bconta\b|boleto|nota fiscal|\bnf|danf|anexo", re.I)
_TIT_FORA = re.compile(r"extrato|conta corrente|presta[cç][aã]o de contas|contrato|edital|parecer|despacho|proposta|ajuste de contas", re.I)
_V = r"(\d{1,3}(?:\.\d{3})*,\s?\d{2})(?![\d%])"
_LINHAS = (
    re.compile(r"(?P<t>Multa 2%|Juros mora 1%\s?am) \+ trib(?: conta de (?P<ref>\d{2}/\d{4}))?[^R]{0,25}R\$ ?(?P<base>[\d.]+,\d{2}) " + _V, re.I),
    re.compile(r"(?P<t>Multa 2%|Juros mora 1%\s?am) conta de (?P<ref>\d{2}/\d{4}) sobre R\$ ?(?P<base>[\d.]+,\d{2}) " + _V, re.I),
    re.compile(r"(?P<t>Juros mora 1%\s?am): \d+ dia\(s\) sobre R\$ ?(?P<base>[\d.]+,\d{2}) " + _V, re.I),
    re.compile(r"(?P<t>multa atraso|juros-atraso) (?P<ref>\d{2}/\d{4}) " + _V + r" R\$", re.I),
    re.compile(r"(?P<t>juros de mora|multa por atraso de pagamento) conta (?P<ref>\d{2}/\d{4}) " + _V, re.I),
    re.compile(r"(?P<t>cobran[cç]a de juros de fatura|multa atraso pagamento fatura) \((?P<ref>\d{2}/\d{4})\) " + _V, re.I),
    re.compile(r"servi[cç]o\(s\): \w+ - (?P<t>encargos financeiros)-contas em atraso .{0,120}?valor \(R\$\) " + _V, re.I),
    re.compile(r"(?P<t>correcao monet/mult/jrs) " + _V, re.I))
_ENEL = re.compile(r"\bMulta " + _V + r" (?:Corre[cç][aã]o Monet[aá]ria " + _V + r" )?Juros Morat[oó]rios " + _V, re.I)
_ENEL_CONTA = re.compile(r"ampla energia|enel ?distribui", re.I)
_ENEL_ITEM = re.compile(r"\b(Multa|Corre[cç][aã]o Monet[aá]ria|Juros Morat[oó]rios) " + _V + r"( 0,00\b)?")
_PLANILHA_TOPO = re.compile(r"(?P<t>Juros e Multa) - (?P<ref>[A-Z]{3}) Total Conta sem IR - [A-Z]{3} Total Conta com IR - [A-Z]{3} (?P<base>[\d.]+) [\d.]+,\d{2} R\$ "
                            + _V + r" R\$")
_PLANILHA = re.compile(r"(?P<t>Juros e Multa) - (?P<ref>[A-Z]{3})\b.{0,120}?Subtotais: (?P<base>[\d.]+) [\d.]+,\d{2} R\$ " + _V + r" R\$")
_SO_COLUNA = re.compile(r"juros[- ]atraso|multa atraso|mora atraso de pagamento|juros e multa", re.I)


def encargos(texto: str) -> list[dict]:
    """[{tipo, ref, base, valor, trecho}] das linhas de encargo por atraso impressas na conta. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    out = []
    for rx in (*_LINHAS, _PLANILHA, _PLANILHA_TOPO):
        for m in rx.finditer(t):
            g = m.groupdict()
            out.append({"tipo": g["t"].lower(), "ref": g.get("ref") or "", "base": g.get("base") or "", "valor": C.num(m.groups()[-1].replace(" ", "")),
                        "trecho": C.trecho(t, m.start(), m.end(), 0)})
    return [e for e in out + _enel(t) if e["valor"] > 0]


def _sem_capa(g: dict, folga: float) -> list[dict]:
    """Na fatura agrupada a capa traz o total e cada unidade traz a sua parte. Encargo que sozinho vale a soma dos outros do mesmo tipo é a capa: fica só ele (piso)."""
    out = []
    for tipo in dict.fromkeys(e["tipo"] for e in g.values()):
        es = sorted((e for e in g.values() if e["tipo"] == tipo), key=lambda e: -e["valor"])
        outros = sum(e["valor"] for e in es[1:])
        out += es[:1] if 0 < outros <= es[0]["valor"] + 0.05 <= outros + folga * es[0]["valor"] + 0.1 else es
    return out


def _enel(t: str) -> list[dict]:
    """A conta da Enel imprime o encargo no resumo e de novo na tabela dos itens: as três leituras são da mesma conta, vale a maior."""
    juntos, resumo, tabela = {}, {}, {}
    for m in _ENEL.finditer(t):
        v = [x for x in m.groups() if x]
        juntos["|".join(v)] = {"tipo": "multa, correção e juros", "ref": "", "base": "|".join(v), "valor": round(sum(C.num(x.replace(" ", "")) for x in v), 2),
                               "trecho": C.trecho(t, m.start(), m.end(), 0)}
    for m in _ENEL_ITEM.finditer(t) if _ENEL_CONTA.search(t) else ():
        (tabela if m[3] else resumo)[m[1], m[2]] = {"tipo": m[1].lower(), "ref": "", "base": "", "valor": C.num(m[2].replace(" ", "")),
                                                    "trecho": C.trecho(t, m.start(), m.end(), 0)}
    return max((_sem_capa(juntos, 1), _sem_capa(tabela, 0), _sem_capa(resumo, 1)), key=lambda g: round(sum(e["valor"] for e in g), 2))


def _do_processo(pasta, man, sel):
    cob, por = collections.Counter(), {}
    for d in sel:
        titulo = str(d.get("titulo") or "")
        if _TIT_FORA.search(titulo):
            continue
        t = C.ler(pasta, man, d) or ""
        cob["contas_lidas"] += 1
        es = encargos(t)
        if not es:
            cob["conta_fala_em_atraso_sem_valor_legivel"] += bool(_SO_COLUNA.search(t))
        for e in es:                                 # boleto traz a linha em duas vias e a conta volta em 2ª via: linha igual conta uma vez (piso)
            por.setdefault((e["tipo"], e["ref"], e["base"], e["valor"]), {**e, "doc": C.numero_doc(d)})
    if not por:
        return [], cob
    grupos = [[e for e in por.values() if (e["tipo"] == "juros e multa") is g] for g in (True, False)]
    itens = sorted(max(grupos, key=lambda g: sum(e["valor"] for e in g)), key=lambda e: -e["valor"])      # planilha soma as faturas
    total = round(sum(e["valor"] for e in itens), 2)
    return [{
        "processo": C.processo(pasta.name), "grau": "forte" if total >= FORTE else "medio" if total >= MEDIO else "fraco", "valor_encargo": total,
        "linhas": len(itens), "docs": sorted({e["doc"] for e in itens})[:20],
        "prova": f"R$ {C.fmt(total)} de multa, juros e correção por atraso em {len({e['doc'] for e in itens})} conta(s): "
                 + " | ".join(f"{e['doc']}: \"{e['trecho'][:140]}\"" for e in itens[:3]),
        "porque": ("encargo por pagar a conta depois do vencimento é gasto sem contrapartida; pede apurar quem deu causa e o ressarcimento. Inocentes não "
                   "excluídas: fatura entregue tarde pela concessionária, encargo contestado ou descontado antes de pagar, falta de repasse financeiro"),
        "fonte": "fatura nos autos (data/sei_arquivo)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
