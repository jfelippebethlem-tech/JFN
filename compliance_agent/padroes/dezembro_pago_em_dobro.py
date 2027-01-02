# -*- coding: utf-8 -*-
"""Contrato mensal que recebe, antes do fim de dezembro, cerca de duas mensalidades: novembro e o próprio dezembro, ainda por prestar.

ORIGEM: SEI-030002/000310/2025 (Degase, K8): 2025OB03417, de 02/12/2025, R$ 841.073,40, o dobro exato da mensalidade de R$ 420.536,70; o despacho de liquidação 119880884 diz
«no período de Novembro e Dezembro de 2025». Também Nova Rodovia (SEI-030002/000633/2025, 2025OB03738, 18/12) e CS Brasil (SEI-030002/000289/2025, 2025OB03758, 22/12).

SINAL: seis meses ou mais pagos de janeiro a novembro, com OB em novembro, e OBs de dezembro (até o dia 24) que somam de 1,8 a 2,2 mensalidades.
Médio: o despacho de liquidação, a nota ou o atesto dizem dezembro; ou a nota de liquidação mostra outubro liquidado em novembro, e não sobra conta atrasada; ou o dobro é exato, sai até o dia 20 e não falta mês antes. Fraco: o resto. Nunca forte: na base não se vê o mês da nota.

FORA: contrato sem OB em novembro (dezembro quita outubro); quem recebe dois meses depois; janeiro seguinte com uma mensalidade (dezembro foi pago lá); autos que dizem
«outubro e novembro»; concessionária, estatal, ente público; pedido de reserva orçamentária, que fala do mês a empenhar e não do mês pago.

MEDIÇÃO (02/01/2027): ver `config/padroes/dezembro_pago_em_dobro.yaml`.

LIMITES: a competência da OB no SIAFE é a do pagamento, não a do serviço. Mais de um contrato no mesmo processo soma junto.
INOCENTES: nota atrasada; repactuação ou retroativo; parcela de encerramento; dezembro faturado por estimativa com acerto em janeiro.
Norma: Lei 4.320/1964, arts. 62 e 63 (paga-se depois de liquidar, e liquida-se o serviço prestado); Lei 14.133/2021, art. 145 (vedado o pagamento antecipado, salvo previsão no edital).
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict

from compliance_agent.credor_institucional import institucional
from compliance_agent.padroes import _pagamento_comum as C

ID = "dezembro_pago_em_dobro"
CORTE, DIA_TARDIO = 24, 20          # a OB sai até o dia 24; depois do dia 20 perde um grau
MESES_MIN = 6                       # meses com pagamento, de janeiro a novembro
FAIXA = (1.80, 2.20)                # «cerca de duas mensalidades»
EXATO = 0.01                        # o dobro ao centavo, com 1% de folga para retenção
PISO = 10_000.0                     # mensalidade mínima
_TIT_NAO = re.compile(r"reserva|empenho", re.I)
_TIT = re.compile(r"liquida|nota[\s_]+fiscal|\bnfs?-?e?\b|danfse|fatura|atest|recebimento|despacho|solicita", re.I)
_DEZ = re.compile(r"novembro\s*(?:/\s*20\d\d\s*)?e\s+(?:de\s+)?dezembro|"
                  r"(?:compet[êe]ncia|refer[êe]n(?:te|cia)|per[íi]odo|m[êe]s(?:\s+de)?|presta[çc][ãa]o)\b[^.;\n]{0,60}?(?<!\d de )(?<!\d )(?<!janeiro a )(?<!janeiro at[ée] )\bdezembro\b(?:\s*(?:de|/|-)\s*(?P<a>20\d\d))?|"
                  r"\b0?1[/.]12[/.](?P<b>20\d\d)\s*(?:a|à|at[ée]|-|–)\s*3[01][/.]12[/.]20\d\d", re.I)
_OUT_NOV = re.compile(r"outubro\s*(?:/\s*20\d\d\s*)?e\s+(?:de\s+)?novembro", re.I)
_FORA_DO_MES = re.compile(r"d[ée]cimo\s+terceiro|\b13\s*[º°o]?\s*sal[áa]rio|repactua|retroativ|reajuste", re.I)


def julgar(obs: list[dict], janeiro: float = 0.0) -> dict | None:
    """As OBs pagas de um credor, num processo e num ano → {grau, razao, mensalidade, pago, excedente, obs, dia, buracos, exato} ou None. Função pura.
    `obs`: {numero_ob, data 'AAAA-MM-DD', valor, competencia}; `janeiro`: pago no mesmo processo em janeiro seguinte."""
    mes = defaultdict(float)
    for o in obs:
        mes[int(o["data"][5:7])] += o["valor"]
    antes = [m for m in range(1, 12) if mes.get(m, 0) > 0]
    dez = sorted((o for o in obs if o["data"][5:7] == "12" and int(o["data"][8:10]) <= CORTE), key=lambda o: (o["data"], o["numero_ob"]))
    if len(antes) < MESES_MIN or antes[-1] != 11 or not dez:      # sem OB em novembro, a de dezembro pode ser a de outubro atrasada
        return None
    nov = [o for o in obs if o["data"][5:7] == "11"]
    if all((m := re.match(r"(\d\d)/", o.get("competencia") or "")) and int(m[1]) <= 9 for o in nov):      # paga-se dois meses depois: dezembro quita outubro e novembro
        return None
    mediana = statistics.median(mes[m] for m in antes)
    ultima = max(o["valor"] for o in nov)
    base = min((mediana, ultima, mes[11]), key=lambda b: abs(sum(o["valor"] for o in dez) / b - 2))
    total = sum(o["valor"] for o in dez)
    r = total / base
    if not FAIXA[0] <= r <= FAIXA[1] or total / mediana < 1.6 or base < PISO or janeiro >= 0.7 * base:      # janeiro pagou uma mensalidade: dezembro não tinha sido pago
        return None
    buracos = [m for m in range(antes[0], 11) if not mes.get(m) and not any(mes.get(n, 0) >= 1.7 * mediana for n in range(m + 1, 12))]
    exato = abs(r - 2) <= 2 * EXATO
    dia = int(dez[-1]["data"][8:10])
    return {"grau": "medio" if exato and not buracos and dia <= DIA_TARDIO else "fraco", "razao": round(r, 2), "mensalidade": round(base, 2), "pago": round(total, 2),
            "excedente": round(total - base, 2), "obs": [o["numero_ob"] for o in dez], "dia": dia, "buracos": buracos, "exato": exato}


def nos_autos(textos: list[tuple[str, str]], ano: str) -> tuple[str | None, str | None]:
    """('dezembro' | 'outubro já liquidado' | 'atrasado' | 'outra parcela' | None, doc e trecho): o que os papéis do processo dizem do pagamento. `textos` = [(doc, texto)]. Função pura."""
    atraso = outra = outubro = None
    for doc, t in textos:
        t = re.sub(r"[ \t]+", " ", t)
        for m in _DEZ.finditer(t):
            if (m["a"] or m["b"] or ano) == ano:
                return "dezembro", f"{doc}: «{C.trecho(t, m.start(), m.end(), 30)}»"
        if m := re.search(rf"\b10/{ano}\s+\d\d/11/{ano}\b", t):       # linha da nota de liquidação: competência e data da nota
            outubro = outubro or f"{doc}: «{C.trecho(t, m.start(), m.end(), 30)}»"
        atraso = atraso or (doc if _OUT_NOV.search(t) else None)
        outra = outra or (doc if _FORA_DO_MES.search(t) else None)
    if outubro:
        return "outubro já liquidado", outubro
    return ("atrasado", atraso) if atraso else ("outra parcela", outra) if outra else (None, None)


def _mes_a_mes(con, com_dezembro: bool = True) -> dict[tuple, list[dict]]:
    """{(processo, credor, ano): OBs pagas} dos credores privados que não são concessionária nem ente público; `com_dezembro` = só o par que recebeu em dezembro."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.dominio.processo_id import analisar
    from compliance_agent.fracionamento_siafe import credor_nao_licitavel
    from compliance_agent.padroes.liquidacao_antes_do_fim_do_periodo import motivo_inocente
    cols = "processo, credor, nome_credor, numero_ob, ug_emitente, data_emissao, valor, competencia"
    alvo = {(r[0], r[1]) for r in con.execute(f"SELECT DISTINCT processo, credor FROM ob_orcamentaria_siafe WHERE data_emissao LIKE '__/12/%' AND length(credor)=14 "
                                              f"AND processo LIKE '%/%/%' AND {_ob_paga(con)}")}
    fora: dict[str, bool] = {}
    out = defaultdict(list)
    for p, cred, nome, ob, ug, data, valor, comp in con.execute(f"SELECT {cols} FROM ob_orcamentaria_siafe WHERE length(credor)=14 AND processo LIKE '%/%/%' AND {_ob_paga(con)}"):
        if com_dezembro and (p, cred) not in alvo or not (d := C.data_br(data)):
            continue
        if cred not in fora:
            fora[cred] = credor_nao_licitavel(nome) or bool(motivo_inocente(nome or ""))
        if not fora[cred] and (pid := analisar(p)):
            out[(pid.canonica, cred, str(d.year))].append({"numero_ob": ob, "ug": ug, "data": d.isoformat(), "valor": float(valor or 0), "competencia": comp, "nome": nome})
    return out


def _textos(proc: str, ano: str) -> list[tuple[str, str]] | None:
    """[(doc, texto)] dos papéis de pagamento do processo no acervo local; None se ele não está aqui."""
    ps = C.pastas([proc])
    man = C.manifesto(ps[0]) if ps else None
    sel = [d for d in C.docs(man) if _TIT.search(tit := str(d.get("titulo") or "")) and not _TIT_NAO.search(tit)] if man else []
    out = [(C.numero_doc(d), t) for d in sel if (t := C.ler(ps[0], man, d, teto=12000)) and ano in t]
    return out or None


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = C.con_ro()
    try:
        grupos = _mes_a_mes(con)
    finally:
        con.close()
    pedidos = {C.tag_de(s) for s in so} if so is not None else None
    cob = {"credores_com_ob_em_dezembro": len(grupos), "contratos_mensais": 0, "sem_texto_no_acervo": 0, "confirmados_nos_autos": 0, "outubro_liquidado_em_novembro": 0, "atrasado_segundo_os_autos": 0}
    achados = []
    for (p, cred, ano), obs in sorted(grupos.items()):
        proc = f"SEI-{p}"
        if pedidos is not None and C.tag_de(proc) not in pedidos:
            continue
        cob["contratos_mensais"] += len({o["data"][5:7] for o in obs if o["data"][5:7] != "12"}) >= MESES_MIN
        seguinte = grupos.get((p, cred, str(int(ano) + 1)), [])
        j = julgar(obs, sum(o["valor"] for o in seguinte if o["data"][5:7] == "01"))
        if not j or (limite and len(achados) >= limite) or institucional(cred)["institucional"]:      # concessionária, estatal e ente público pela Receita
            continue
        textos = _textos(proc, ano)
        cob["sem_texto_no_acervo"] += textos is None
        diz, doc = nos_autos(textos or [], ano)
        if diz == "atrasado":
            cob["atrasado_segundo_os_autos"] += 1
            continue
        cob["confirmados_nos_autos"] += diz == "dezembro"
        cob["outubro_liquidado_em_novembro"] += diz == "outubro já liquidado"
        grau = "medio" if diz in ("dezembro", "outubro já liquidado") else "fraco" if diz and not j["exato"] else j["grau"]      # repactuação não dá o dobro ao centavo
        ob = ", ".join(j["obs"][:4])
        autos = {"dezembro": f"; os autos dizem que o pagamento inclui dezembro ({doc})", "outubro já liquidado": f"; a conta de outubro foi liquidada em novembro ({doc})",
                 "outra parcela": f"; os autos falam de repactuação, reajuste ou 13º ({doc})"}.get(
            diz, "; os autos lidos não dizem o mês" if textos else "; autos sem texto neste acervo")
        achados.append({
            "processo": proc, "grau": grau, "credor": C.credor_publico(cred, obs[0]["nome"]), "ug": obs[0]["ug"], "ano": ano, "valor_pago_ob": j["pago"], "mensalidade": j["mensalidade"],
            "valor_de_dezembro": j["excedente"], "dia_da_ob": j["dia"], "confirmado_nos_autos": diz == "dezembro",
            "prova": f"{ob}, até {j['dia']:02d}/12/{ano}: R$ {C.fmt(j['pago'])}, {str(j['razao']).replace('.', ',')} vezes a mensalidade de R$ {C.fmt(j['mensalidade'])}" + autos
                     + (f"; sem OB em {', '.join(f'{m:02d}/{ano}' for m in j['buracos'])}: pode ser nota atrasada" if j["buracos"] else ""),
            "porque": ("contrato pago todo mês que recebe cerca de duas mensalidades antes de dezembro acabar: a segunda só pode ser a de dezembro, ainda por prestar, ou uma conta atrasada. "
                       "Conferir o mês na nota e no atesto. Inocentes não excluídas: nota atrasada, repactuação, parcela de encerramento. O fim do exercício explica a pressa, não a liquidação sem serviço"),
            "fonte": "SIAFE (ordens bancárias pagas)" + (" e autos (SEI)" if textos else "")})
    return C.resultado(ID, cob["contratos_mensais"], cob, achados, "SIAFE ob_orcamentaria_siafe × data/sei_arquivo")
