# -*- coding: utf-8 -*-
"""Planilha de custos da empresa paga por termo de ajuste de contas (TAC) com parcela que a escala, a folha de pagamento ou o próprio percentual não explicam.

ORIGEM (perícia dos TACs, 01/01/2027): 080002/004146, 011172 e 028638/2026 (gratificação sobre salário de médico, percentual que não dá o valor, insalubridade em posto administrativo). Os autos
deles não estão na VM-1. Procurado o mecanismo no acervo, o maior apareceu na folha de pagamento: SEI-080002/011075/2026, composição 130506392, cobra R$ 578,59 de adicional noturno por posto de
nível superior em plantão de 24 horas; a folha do mesmo mês (130505904) paga no máximo R$ 229,68 a quem tem esse salário e faz de 32 a 48 horas noturnas.

PROVA DE QUE A PLANILHA É DE QUEM RECEBEU: ver `_planilha_custos`. O preço do posto, no centavo, está na medição do mesmo processo, e a folha é do credor da ordem bancária.

SINAL, por posto e por mês, × postos medidos:
  A. noturno_folha: plantão de 24 horas; (noturno + hora reduzida + insalubridade) cobrados − o maior (noturno + repouso + insalubridade) em 3 pagamentos ou mais a empregados com o mesmo salário-base;
  B. noturno_24h: sem folha legível, o que passa do que cabe das 22h às 7h, a 20%, com a hora de 52min30s e o repouso semanal (15,4% do salário);
  C. noturno_de_dia: adicional noturno em posto diarista; D. percentual: «20% sobre salário-base» com 40% na coluna, ou custo indireto e lucro declarados de 1% e lançados por mais que o dobro;
  E. insalubridade_adm: insalubridade em apoio administrativo, recepção, portaria, ascensorista; F. provisao: módulo 3, provisão para rescisão.
  forte = A + C + D de R$ 10.000,00 por mês ou mais; medio = A + C + D + E de R$ 1.000,00 ou mais; fraco = menos, só B, ou só F a partir de R$ 10.000,00 (F não soma no valor).
FORA (por código): folha de empresa não contratada; preço que não está na medição; postos lidos que somam mais de 1,3 × o pago; insalubridade paga acima da cobrada, que compensa o noturno (IDESI,
080002/013072/2024: cobra R$ 260,40 e paga R$ 564,80); dobra de plantão; campo em branco; auxiliar de farmácia.
NÃO SOMA: gratificação de responsável técnico de 15% do salário de médico (R$ 966,31). A orientação de cotação da Fundação Saúde manda usar esse valor (080002/010538/2024, item 5): a falha, se
houver, é de quem a escreveu. A mesma orientação fixa o noturno em 20% e condiciona a insalubridade a laudo técnico.
INOCENTES NÃO EXCLUÍDAS: convenção coletiva com noturno maior que 20%; laudo de insalubridade da unidade; desconto na fatura (080002/016721/2024: 1,85%); rescisão ocorrida no mês.
Norma: CLT art. 73, §§ 1º, 2º e 5º, e arts. 192 e 195; Lei 14.133/2021 art. 149; Lei 4.320/1964 art. 63, §1º, II.
MEDIÇÃO (1º/01/2027, 16.594 pastas da VM-1; o acervo inteiro falta): 591 processos de TAC, 69 com a composição provada, 30 acendem: 2 fortes
(019518/2026, R$ 69.299,07 por mês; 011075/2026, R$ 21.548,20), 2 médios (016721/2024, R$ 67.310,40 de insalubridade; 010937/2026, percentual) e 26 fracos, 15 deles só pela provisão.
Sem a folha de pagamento seriam 4 fortes e 19 médios: a folha mostrou que no IDESI a insalubridade, o repouso e a hora extra pagos compensam o noturno cobrado. 445 TACs com ordem bancária a empresa ficam sem composição provada, e 77 sem ordem bancária a empresa.
NÃO LÊ: composição em que os valores saem longe dos rótulos, folha escaneada, e a parte que falta dos documentos cortados perto de 60 mil caracteres (a quantidade de postos é piso).
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import _planilha_custos as P

ID = "custo_indevido_na_planilha_do_tac"
FORTE, MEDIO, FOLGA = 10_000.0, 1_000.0, 1.3          # postos lidos valendo mais que 1,3 × o pago: a medição não é a desta ordem bancária
# 22h às 7h = 9 horas de relógio = 10,29 horas de 52min30s: 1,29 a mais, e 20% das 10,29 com o repouso semanal (7/6) = 3,69 das 24 horas do plantão
_NOTURNAS = 9 * 60 / 52.5
TETO_24H = (_NOTURNAS * 0.20 * 7 / 6 + _NOTURNAS - 9) / 24
HORAS, MIN_EMPREGADOS = (32, 48), 3          # 5 ou 6 plantões de 24 horas × 8 horas noturnas, com falta de um
_24H = re.compile(r"(?:PL|PLANT[ÃA]O)\.? ?24 ?H?\b(?! ?(?:/|SEMANA))|24 ?H?S? ?X ?(?:72|96|120|144) ?H?\b|\b24 HORAS\b(?! SEMANA)", re.I)
_DIA = re.compile(r"\bDIARISTA\b", re.I)
_NOITE = re.compile(r"NOTURN|\bSN\b", re.I)
_ADMINISTRATIVO = re.compile(r"APOIO ADM|ADMINISTRATIV|RECEPCION|SECRET[ÁA]RI|ASCENSORISTA|PORTEIR|FATURISTA|CONTROLADOR DE ACESSO|ALMOXARIF", re.I)
_TROCADO = re.compile(r"(\d{1,2}(?:[.,]\d+)?) ?% sobre (?:o )?sal[áa]rio[ -]?base (\d{1,2}(?:[.,]\d+)?) ?%" + P._SEP + "(" + P.NUM + ")", re.I)
_INDIRETO_LUCRO = re.compile(r"(Custos Indiretos|Lucro) (\d{1,2}(?:[.,]\d+)?) ?%" + P._SEP + "(" + P.NUM + ")", re.I)
_GRATIFICACAO = r"gratifica[çc][ãa]o rt\)|sal[áa]rio (?:do )?m[ée]dico(?: \(RT\)|\))"
_PAGAMENTO = re.compile(r"folha.{0,20}(?:anal[íi]tic|pagamento|pgto)", re.I)
_ATESTADO = re.compile("atestad", re.I)
_RT = re.compile(r"15(?:[.,]0+)? ?%[^%]{0,25}sal[áa]rio (?:do )?m[ée]dico", re.I)


def _pct(s: str) -> float:
    return float(s.replace(",", "."))


def itens(p: dict, folha: str = "", pagos: dict[float, list[dict]] | None = None) -> list[dict]:
    """[{tipo, valor, conta}] de um posto de `_planilha_custos.postos`; `valor` = excesso por posto e por mês, sem os encargos, o lucro e os tributos que incidem por cima. `folha` = texto plano da
    folha, para achar a escala no quadro geral quando o do posto não a traz; `pagos` = `P.noturno_pago` da folha de pagamento. Função pura."""
    m1, sal, f, out = p["m1"], p["salario"], C.fmt, []
    escala = p["cabeca"][-len(p["nome"]) - 330:] if p["nome"] else p["cabeca"][-330:]
    noturno = P.valor("adicional (?:de )?noturno", m1)
    reduzida = P.valor("hora noturna reduzida", m1)
    insalubre, rt = P.valor("insalubridade", m1), P.valor(_GRATIFICACAO, m1)
    de_dia = _DIA.search(escala) or (p["nome"] and re.search(re.escape(p["nome"]) + r".{0,25}DIARISTA.{0,60}?" + re.escape(f(p["preco"])), folha, re.I))
    if noturno and _24H.search(escala):
        iguais = [round(e["noturno"] + e["insalubre"], 2) for e in (pagos or {}).get(sal, []) if HORAS[0] <= e["horas"] <= HORAS[1]]
        teto, maior = round(TETO_24H * (sal + insalubre), 2), max(iguais, default=0.0)
        cobra = f"R$ {f(noturno + reduzida)} de adicional noturno e hora reduzida em plantão de 24 horas"
        if noturno + reduzida <= teto + 0.01 * sal:
            pass
        elif len(iguais) < MIN_EMPREGADOS:
            out.append({"tipo": "noturno_24h", "valor": round(noturno + reduzida - teto, 2), "conta": f"{cobra}; das 22h às 7h cabem, a 20%, R$ {f(teto)}"})
        elif (sobra := round(noturno + reduzida + insalubre - maior, 2)) > 0.01 * sal:
            out.append({"tipo": "noturno_folha", "valor": sobra, "conta": f"{cobra} e R$ {f(insalubre)} de insalubridade; na folha de pagamento juntada, {len(iguais)} pagamentos a empregados com o mesmo salário-base e de "
                        f"{HORAS[0]} a {HORAS[1]} horas noturnas somam pelas duas parcelas no máximo R$ {f(maior)}"})
    elif noturno and de_dia and not _NOITE.search(re.sub(r"adicional.{0,20}noturn\w*|hora noturn\w*", "", escala, flags=re.I)):
        out.append({"tipo": "noturno_de_dia", "valor": round(noturno + reduzida, 2), "conta": f"R$ {f(noturno + reduzida)} de adicional noturno em posto diarista"})
    if insalubre and _ADMINISTRATIVO.search(p["nome"]) and not re.search("FARM", p["nome"], re.I):
        out.append({"tipo": "insalubridade_adm", "valor": insalubre, "conta": f"R$ {f(insalubre)} de insalubridade em posto administrativo"})
    for m in _TROCADO.finditer(p["corpo"]):
        dito, usado, v = _pct(m[1]), _pct(m[2]), P.num(m[3])
        if usado > dito and abs(v - usado / 100 * sal) < 0.02:
            out.append({"tipo": "percentual", "valor": round(v - dito / 100 * sal, 2), "conta": f"a linha diz {m[1]}% sobre o salário-base e a coluna aplica {m[2]}%: R$ {f(v)}"})
    for m in _INDIRETO_LUCRO.finditer(p["corpo"]):
        v = P.num(m[3])
        maximo = (_pct(m[2]) + (0.5 if not re.search("[.,]", m[2]) else 0.05)) / 100 * p["preco"]      # a base nunca passa do preço cheio
        if maximo * 2 < v < p["preco"] / 3:
            out.append({"tipo": "percentual", "valor": round(v - maximo, 2), "conta": f"{m[1].lower()} declarado de {m[2]}% e lançado por R$ {f(v)}, {f(v / p['preco'] * 100)}% do preço"})
    if rt and _RT.search(folha) and rt > 0.15 * sal * 1.02:
        out.append({"tipo": "rt_medico", "valor": round(rt - 0.15 * sal, 2), "conta": f"gratificação de responsável técnico de R$ {f(rt)}, 15% do salário de médico; sobre o salário do posto, R$ {f(0.15 * sal)}"})
    if 0 < (prov := P.valor(r"m[óo]dulo 3 ?[-–] ?provis[ãa]o para rescis[ãa]o", p["corpo"])) < 0.2 * sal:
        out.append({"tipo": "provisao", "valor": prov, "conta": f"R$ {f(prov)} de provisão para rescisão (módulo 3)"})
    return out


def julgar(folhas: list[tuple[str, str, str]], medicoes: list[tuple[str, str, str]], credores: list[tuple[str, str]], pagamento: list[str] = ()) -> dict | None:
    """{grau, itens, valor_mensal, provisao_mensal} ou None. Documentos = (número, título, texto). Função pura."""
    r = _ler(folhas, medicoes, credores, pagamento)
    return _somar(r) if r else None


def _ler(folhas, medicoes, credores, pagamento=()) -> list[dict] | None:
    """Itens de todos os postos provados; None se nenhum posto é provado como da contratada."""
    medicao: dict[float, tuple[int, str]] = {}
    for doc, titulo, texto in medicoes:
        for u, q in P.medidos(texto).items():
            q = 1 if _ATESTADO.search(titulo) else q          # o atestado prova o preço; a lista dele pode somar notas de outros processos (019027/2024)
            if q > medicao.get(u, (0, ""))[0]:
                medicao[u] = (q, doc)
    provados: dict[float, list[dict]] = {}
    pagos: dict[float, list[dict]] = {}
    for texto in pagamento if medicao else []:
        for sal, l in P.noturno_pago(texto).items():
            pagos.setdefault(sal, []).extend(l)
    for doc, titulo, texto in folhas if medicao else []:
        if P.da_contratada(texto, titulo, credores):
            folha = P.plano(texto)
            for p in P.postos(texto, {u: q for u, (q, _) in medicao.items()}):
                provados.setdefault(p["preco"], [{**i, "posto": p["nome"] or "posto sem nome legível", "preco": p["preco"], "quantidade": p["quantidade"], "doc": doc,
                                                  "medicao": medicao[p["preco"]][1]} for i in itens(p, folha, pagos)])
    return [i for l in provados.values() for i in l] if provados else None


def _somar(achados: list[dict]) -> dict | None:
    def soma(*tipos):
        return round(sum(i["valor"] * i["quantidade"] for i in achados if i["tipo"] in tipos), 2)
    provada, conta, insalubre, prov = soma("noturno_folha", "noturno_de_dia", "percentual"), soma("noturno_24h"), soma("insalubridade_adm"), soma("provisao")
    total = round(provada + conta + insalubre, 2)
    grau = "forte" if provada >= FORTE else "medio" if provada + insalubre >= MEDIO else "fraco" if total or prov >= FORTE else None
    return grau and {"grau": grau, "itens": achados, "valor_mensal": total, "provisao_mensal": prov}


_NOME = {"noturno_folha": "adicional noturno cobrado acima do que a própria empresa paga", "noturno_24h": "adicional noturno acima do que cabe no plantão", "noturno_de_dia": "adicional noturno em posto de dia", "percentual": "percentual declarado diferente do aplicado",
         "insalubridade_adm": "insalubridade em posto administrativo", "provisao": "provisão para rescisão em indenização", "rt_medico": "sem somar, gratificação de responsável técnico pelo salário de médico"}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    if not any(P.TIT_TAC.search(str(d.get("titulo") or "")) for d in sel):
        return [], {}
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [C.processo(pasta.name)]).get(C.processo(pasta.name), [])
    finally:
        con.close()
    credores = sorted({(str(o["credor"]), o["nome_credor"] or "") for o in obs if len(re.sub(r"\D", "", str(o["credor"]))) == 14 and not C._RECOLHE_TRIBUTO.search(o["nome_credor"] or "")})
    if not credores:
        return [], {"tac_sem_ob_a_empresa": 1}
    docs = [(C.numero_doc(d), str(d.get("titulo") or ""), C.ler(pasta, man, d) or "") for d in sel if P.TIT_FOLHA.search(str(d.get("titulo") or "")) or P.TIT_MEDICAO.search(str(d.get("titulo") or ""))]
    pagamento = [C.ler(pasta, man, d) or "" for d in sel if _PAGAMENTO.search(str(d.get("titulo") or ""))]
    medicoes = [x for x in docs if P.TIT_MEDICAO.search(x[1]) and not P.TIT_PESQUISA.search(x[1])]
    lidos = _ler([x for x in docs if P.TIT_FOLHA.search(x[1])], medicoes, credores, pagamento)
    if lidos is None:
        return [], {"tac_sem_composicao_provada": 1}
    r, cob = _somar(lidos), {"processos_com_composicao_provada": 1}
    if sum(p * q for p, q in {(i["preco"], i["quantidade"]) for i in lidos}) > FOLGA * C.pago(obs):
        return [], {**cob, "postos_acima_do_pago": 1}
    if not r:
        return [], cob
    prova = []
    for tipo, nome in _NOME.items():
        do_tipo = [i for i in r["itens"] if i["tipo"] == tipo]
        if do_tipo:
            i = max(do_tipo, key=lambda i: i["valor"] * i["quantidade"])
            total = sum(x["valor"] * x["quantidade"] for x in do_tipo)
            prova.append(f"{nome}: R$ {C.fmt(total)} por mês em {sum(x['quantidade'] for x in do_tipo)} posto(s); o maior, {i['posto']}, {i['doc']}, {i['conta']}; "
                         f"{i['quantidade']} posto(s) a R$ {C.fmt(i['preco'])} na medição, {i['medicao']}")
    return [{"processo": C.processo(pasta.name), "grau": r["grau"], "valor_mensal": r["valor_mensal"], "provisao_mensal": r["provisao_mensal"], "prova": ". ".join(prova),
             "porque": ("a composição que formou o preço medido traz custo que a própria escala, a folha de pagamento, o próprio percentual ou a função do posto não explicam. Valores sem os encargos, o lucro e os tributos "
                        "que incidem por cima. Inocentes não excluídas: convenção coletiva com adicional noturno maior que 20%; laudo de insalubridade da unidade; modelo de planilha imposto pela "
                        "Administração, caso em que a falha é de quem o aprovou (a gratificação de responsável técnico de R$ 966,31 está na orientação de cotação da Fundação Saúde e por isso não soma); erro de "
                        "digitação no percentual; rescisão que de fato ocorreu no mês"),
             "fonte": "planilha de custos e medição nos autos (SEI)"}], cob


_TIT = re.compile("|".join(r.pattern for r in (P.TIT_TAC, P.TIT_FOLHA, P.TIT_MEDICAO, _PAGAMENTO)), re.I)


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_composicao_provada", 0), cob, achados, "data/sei_arquivo × SIAFE")
