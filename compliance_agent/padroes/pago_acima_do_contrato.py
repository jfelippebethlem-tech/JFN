# -*- coding: utf-8 -*-
"""Pago por OB num ano muito acima de doze mensalidades do contrato que está nos autos, sem termo aditivo que explique.

ORIGEM: SEI-030002/000517/2026 (Degase, Evolutec): Contrato 010/2024 (122683940), R$ 2.664.390,29 em 24 meses; doze meses valem R$ 1.332.195,15 e saíram R$ 2.065.739,39 em 2026.
E SEI-030002/000327/2025 (Degase, Ideal): Contrato 017/2023 (91007666), R$ 323.304,30 em 30 meses; R$ 1.427.460,79 pagos em 2025, onze vezes o ano do contrato.

SEGUNDO SINAL, a conta inteira: o mesmo contrato, lido nos autos de vários processos de pagamento, com as OBs de todos eles somadas acima do valor TOTAL. Caso de origem: Degase × Mendes dos Santos,
Contrato 015/2024 (122692463), R$ 7.897.185,00 em 30 meses: SEI-030002/000309/2025 e 000520/2026 somam R$ 10.436.269,35. Um processo por ano, e nenhum deles mostrava o estouro. Médio só com
zero aditivo no SIAFE, pagamentos dentro do prazo escrito (depois dele houve prorrogação, que traz valor novo) e, na unidade, mais pago à empresa do que a soma de TODOS os contratos dela: em
02/01/2027 o SEI-350005/004845/2025 (PM × Emporium) parecia 3,67 vezes o contrato 010/2025, e a diferença era uma OB do 046/2025 lançada no mesmo processo. A soma é piso: processo fora do acervo, ou sem o contrato legível, não entra.

SINAL: contrato juntado aos autos do pagamento, com o CNPJ do credor, valor total e prazo em meses. Teto do ano = valor ÷ prazo × 12, com o maior valor e o menor prazo escritos.
Acende a partir de 1,30: os 25% que a lei admite acrescer, mais folga de reajuste. Médio: 1,5 ou mais, e o SIAFE registra o mesmo contrato com zero aditivo. Fraco (a conferir): o resto.
Nunca forte: o aditivo pode estar no processo da contratação.

FORA: processo com termo aditivo ou apostila nos autos (o valor atualizado é outro: conta como INDISPONÍVEL); dois contratos do mesmo credor no processo; contrato sem valor ou prazo legível.

POR QUE NÃO O SIGA-RJ: «pago acima do valor do contrato» pelo cadastro foi testado e descartado duas vezes (28/12/2026): o valor do cadastro é errado ou parcial. Aqui o teto sai do texto do
contrato. Serviço depois do fim da vigência também ficou de fora: descartado em 31/12/2026, e a prorrogação costuma estar em outro processo.

MEDIÇÃO (02/01/2027): ver `config/padroes/pago_acima_do_contrato.yaml`.
INOCENTES: aditivo ou reajuste guardado no processo da contratação; valor estimado, com quantidade medida maior por demanda; conta do ano anterior paga no ano.
Norma: Lei 14.133/2021, arts. 125 e 132; Lei 8.666/1993, arts. 60, parágrafo único, e 65, §1º; Lei 4.320/1964, art. 63, §2º, I (a liquidação tem por base o contrato).
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.padroes import dezembro_pago_em_dobro as D
from compliance_agent.padroes._comum import con_ro, credor_publico
from compliance_agent.reporting.intel_base import moeda

ID = "pago_acima_do_contrato"
LIMITE, ALTO = 1.30, 1.50
PISO = 50_000.0                     # pago no ano
RAZAO_ABSURDA = 10.0                # Locasem 909 vezes, Construsan 181: o que se leu foi o preço de um item, não o valor do contrato
POUCAS_OBS = 2                      # compra entregue de uma vez se paga de uma vez: não há mensalidade a comparar
FOLGA_MESES = 2                     # a última parcela se paga depois do fim do prazo
_TIT_NAO = re.compile(r"minuta|extrato|publica|fisca|gest|rescis|saldo|consulta|parecer|despacho|designa|social|funcion[áa]rio|check", re.I)
_ADITIVO = re.compile(r"aditivo|apostila|\d\s*[º°o]\s*TA\b", re.I)
_ADITIVO_DENTRO = re.compile(r"(?:raz[ãa]o|for[çc]a|virtude)\s+d(?:este|o\s+presente)\s+termo\s+aditivo", re.I)      # o arquivo «Contrato» já traz o aditivo juntado
_NUM_TITULO = re.compile(r"\bcontrato\b\D{0,12}(\d{1,4}\s*[/_-]\s*(?:20)?\d{2})\b", re.I)
_TOTAL = re.compile(r"(?:pre[çc]o|valor)\s+(?:total|global)\s*(?:estimado\s*)?(?:d[oe]\s+(?:presente\s+)?contrato\s*)?(?:[ée]\s*)?(?:de\s*)?:?\s*R\$\s*([\d.]{1,15},\d{2})", re.I)
_PRAZO = re.compile(r"(?:prazo\s+de\s+)?vig[êe]ncia[^.;]{0,80}?\b(\d{1,2})\s*\([^)]{3,40}\)\s*meses", re.I)


def ler_contrato(texto: str, raiz: str) -> dict | None:
    """{numero, valor, meses, teto} do contrato com o credor de CNPJ `raiz`; None = é de outra empresa, ou o valor ou o prazo não se leem. Função pura."""
    t = re.sub(r"\s+", " ", texto)
    valores, prazos = [C.num_br(v) for v in _TOTAL.findall(t)], [int(n) for n in _PRAZO.findall(t)]
    if raiz not in re.sub(r"\D", "", t[:8000]) or not valores or not prazos or not min(prazos):
        return None
    num = C.RE_CONTRATO_NO.search(t[:8000])
    valor, meses = max(valores), min(prazos)          # o teto mais alto que o texto admite
    return {"numero": C.norm_contrato(num.group(1)) if num else None, "valor": valor, "meses": meses, "teto": round(valor / meses * 12, 2)}


def julgar(pago: float, teto: float, sem_aditivo_no_siafe: bool) -> tuple[str, float] | None:
    """(grau, pago ÷ teto do ano) ou None. Função pura."""
    r = round(pago / teto, 2) if teto else 0
    if r < LIMITE or pago < PISO:
        return None
    return ("medio" if r >= ALTO and sem_aditivo_no_siafe else "fraco"), r


def parcela_unica(n_obs: int, pago: float, valor: float) -> bool:
    """Uma ou duas ordens que cabem no valor total: compra paga na entrega, sem excesso a acusar. Pura."""
    return n_obs <= POUCAS_OBS and pago <= valor


def julgar_a_soma(pago: float, valor: float, sem_aditivo_no_siafe: bool) -> tuple[str, float] | None:
    """(grau, pago ÷ valor total do contrato) ou None. Função pura."""
    r = round(pago / valor, 2) if valor else 0
    if r <= 1.0 or pago < PISO:
        return None
    return ("medio" if sem_aditivo_no_siafe else "fraco"), r


def _aditivos_no_siafe(con) -> dict[tuple[str, str], int]:
    """{(raiz do CNPJ, contrato): maior número de aditivos registrado}."""
    out: dict = {}
    for nome, num, q in con.execute("SELECT nome_contratado, numero_original, qtd_aditivos FROM contrato_siafe WHERE numero_original LIKE '%/%'"):
        if re.match(r"\d{14}\b", nome or "") and str(q or "").isdigit() and (m := re.search(r"\d{1,4}\s*/\s*\d{2,4}", num)):
            k = (nome[:8], C.norm_contrato(m.group(0)))
            out[k] = max(out.get(k, 0), int(q))
    return out


def _contratos_da_unidade(con) -> dict[tuple[str, str], list[tuple[int, float]]]:
    """{(raiz do CNPJ, UG): [(ano do contrato, valor)]} do cadastro do SIAFE."""
    out: dict = {}
    for nome, ug, num, v in con.execute("SELECT nome_contratado, ug_emitente, numero_original, valor FROM contrato_siafe WHERE numero_original LIKE '%/%' AND natureza='Despesa'"):
        if re.match(r"\d{14}\b", nome or "") and (m := re.search(r"\d{1,4}\s*/\s*(\d{2,4})\b", num)):
            a = int(m.group(1))
            out.setdefault((nome[:8], str(ug)), []).append((a + 2000 if a < 100 else a, float(v or 0)))
    return out


def sobra_depois_dos_outros(anos: dict[int, float], do_contrato: dict[int, float], contratos: list[tuple[int, float]], ano: int) -> float | None:
    """Pago à empresa na unidade menos a soma dos contratos dela desde `ano`; no próprio ano só contam os processos deste contrato (o resto pode ser de contrato antigo). None = sem cadastro. Pura."""
    if not contratos:
        return None
    pago = sum(v for a, v in anos.items() if a > ano) + sum(v for a, v in do_contrato.items() if a <= ano)
    return round(pago - sum(v for a, v in contratos if a >= ano), 2)


def _contrato_dos_autos(chave: str, raiz: str) -> tuple[str, dict | None, dict | None]:
    """('ok' | 'sem_autos' | 'com_aditivo' | 'sem_contrato' | 'mais_de_um_contrato', contrato, documento)."""
    docs = [d for d in C.documentos(C.tag_de(chave))[0] if not d.get("alheio")]
    if not docs:
        return "sem_autos", None, None
    if any(_ADITIVO.search(d.get("titulo") or "") or C.eh_termo_aditivo(d) for d in docs):
        return "com_aditivo", None, None
    lidos = [(c, d) for d in docs if re.search(r"\bcontrato\b|\bctt\b", d.get("titulo") or "", re.I) and not _TIT_NAO.search(d["titulo"]) and d.get("caminho") and (c := ler_contrato(C.ler(d), raiz))]
    if not lidos:
        return "sem_contrato", None, None
    if any(_ADITIVO_DENTRO.search(C.ler(d)) for _, d in lidos):
        return "com_aditivo", None, None
    titulos = {C.norm_contrato(re.sub(r"[_-]", "/", m.group(1))) for d in docs if not _TIT_NAO.search(d.get("titulo") or "") and (m := _NUM_TITULO.search(d.get("titulo") or ""))}
    if len({c["numero"] for c, _ in lidos} | titulos) > 1:
        return "mais_de_um_contrato", None, None
    return ("ok", *max(lidos, key=lambda x: x[0]["teto"]))


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = con_ro()
    try:
        grupos = D._mes_a_mes(con, com_dezembro=False)
        siafe, da_ug = _aditivos_no_siafe(con), _contratos_da_unidade(con)
    finally:
        con.close()
    funil = dict.fromkeys(("ok", "sem_autos", "com_aditivo", "sem_contrato", "mais_de_um_contrato", "valor_mal_lido", "parcela_unica", "acima_do_total"), 0)
    vistos: dict = {}
    somas: dict = {}
    pagos_ug: dict = {}
    for (_, cred, ano), obs in grupos.items():
        for o in obs:
            a = pagos_ug.setdefault((cred[:8], o["ug"]), {})
            a[int(ano)] = a.get(int(ano), 0) + o["valor"]
    achados = []
    for (p, cred, ano), obs in sorted(grupos.items()):
        pago = round(sum(o["valor"] for o in obs), 2)
        if pago < PISO or so is not None and C.tag_de(p) not in so or limite and len(vistos) >= limite:
            continue
        k = (p, cred[:8])
        if k not in vistos:
            vistos[k] = _contrato_dos_autos(*k)
            funil[vistos[k][0]] += 1
        _, c, d = vistos[k]
        adit = siafe.get((cred[:8], c["numero"])) if c else None
        if not c:
            continue
        if c["numero"]:                                          # a mesma numeração se repete entre unidades: a UG entra na chave
            s = somas.setdefault((cred[:8], obs[0]["ug"], c["numero"]), {"c": c, "d": d, "adit": adit, "nome": credor_publico(cred, obs[0]["nome"]), "por": {}, "anos": {}, "datas": []})
            s["por"][p] = round(s["por"].get(p, 0) + pago, 2)
            s["anos"][int(ano)] = s["anos"].get(int(ano), 0) + pago
            s["datas"] += [o["data"] for o in obs]
            if c["valor"] > s["c"]["valor"]:
                s.update(c=c, d=d)
        sobra = sobra_depois_dos_outros(pagos_ug.get((cred[:8], obs[0]["ug"]), {}), {int(ano): pago}, da_ug.get((cred[:8], obs[0]["ug"]), []), int("20" + c["numero"][-2:])) if c["numero"] else None
        if not (j := julgar(pago, c["teto"], adit == 0 and (sobra or 0) > 0)):
            continue
        if pago > RAZAO_ABSURDA * c["valor"]:
            funil["valor_mal_lido"] += 1
            continue
        if parcela_unica(len(obs), pago, c["valor"]):
            funil["parcela_unica"] += 1
            continue
        no_siafe = "o SIAFE registra o contrato sem aditivo" if adit == 0 else f"o SIAFE registra {adit} aditivo(s), cujo valor não está aqui" if adit else "contrato não achado no SIAFE: aditivo INDISPONÍVEL"
        achados.append(C.achado(
            p, j[0],
            prova=(f"doc {d['i']} ({d['titulo'][:70]}): R$ {moeda(c['valor'])} em {c['meses']} meses, ou R$ {moeda(c['teto'])} por ano; pagos R$ {moeda(pago)} em {ano}, {len(obs)} OBs, "
                   f"{str(j[1]).replace('.', ',')} vezes; nenhum termo aditivo nos autos, e {no_siafe}"),
            porque=("o que se pagou no ano passa de doze meses do contrato por mais que os 25% que a lei admite acrescer. A conferir: o termo aditivo ou o reajuste no processo da contratação, e a quantidade "
                    "medida contra a estimada. Inocentes não excluídas: aditivo guardado em outro processo; valor só estimado, por demanda; conta do ano anterior paga no ano"),
            fonte="autos (SEI) × SIAFE (ordens bancárias pagas e contratos)", ano=ano, contrato=c["numero"], valor_do_contrato=c["valor"], prazo_meses=c["meses"], teto_do_ano=c["teto"],
            pago_no_ano=pago, acima_do_teto=round(pago - c["teto"], 2), vezes=j[1], aditivos_no_siafe=adit, credor_do_contrato=credor_publico(cred, obs[0]["nome"])))
    for (raiz, ug, num), s in sorted(somas.items()):
        total, c = round(sum(s["por"].values()), 2), s["c"]
        a, b = min(s["datas"]), max(s["datas"])
        meses = (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7]) + 1
        no_prazo = meses <= c["meses"] + FOLGA_MESES
        sobra = sobra_depois_dos_outros(pagos_ug.get((raiz, ug), {}), s["anos"], da_ug.get((raiz, ug), []), int("20" + num[-2:]))
        if not (j := julgar_a_soma(total, c["valor"], s["adit"] == 0 and no_prazo and (sobra or 0) > 0)):
            continue
        if j[1] > RAZAO_ABSURDA:
            funil["valor_mal_lido"] += 1
            continue
        funil["acima_do_total"] += 1
        maior = max(s["por"], key=s["por"].get)
        no_siafe = "o SIAFE registra o contrato sem aditivo" if s["adit"] == 0 else f"o SIAFE registra {s['adit']} aditivo(s), cujo valor não está aqui" if s["adit"] else "contrato não achado no SIAFE: aditivo INDISPONÍVEL"
        achados.append(C.achado(
            maior, j[0], sinal="acima_do_total",
            prova=(f"Contrato {num}, doc {s['d']['titulo'][:70]}: valor total R$ {moeda(c['valor'])} em {c['meses']} meses; pagos R$ {moeda(total)}, {str(j[1]).replace('.', ',')} vezes, somando "
                   + "; ".join(f"SEI-{p} R$ {moeda(v)}" for p, v in sorted(s["por"].items())) + f"; nenhum termo aditivo nos autos desses processos, e {no_siafe}"
                   + ("" if no_prazo else f"; os pagamentos se estendem por {meses} meses, além do prazo escrito: houve prorrogação, a conferir")
                   + ("" if sobra is None else f"; na unidade, a empresa recebeu R$ {moeda(sobra)} acima da soma de todos os contratos dela no SIAFE" if sobra > 0
                      else "; outro contrato da empresa na mesma unidade pode explicar a diferença")),
            porque=("as ordens bancárias dos processos que citam este contrato já passam do valor total dele. Quantidade acima da contratada pede termo aditivo (Lei 14.133/2021, arts. 125 e 132). A conferir: o aditivo "
                    "ou o reajuste no processo da contratação, e a quantidade medida contra a estimada. Inocentes não excluídas: aditivo guardado em outro processo; valor só estimado, por demanda"),
            fonte="autos (SEI) × SIAFE (ordens bancárias pagas e contratos)", ug=ug, contrato=num, valor_do_contrato=c["valor"], prazo_meses=c["meses"], pago_total=total,
            acima_do_contrato=round(total - c["valor"], 2), vezes=j[1], processos=sorted(s["por"]), aditivos_no_siafe=s["adit"], credor_do_contrato=s["nome"]))
    return C.resultado(ID, len(vistos), {"nota": "contrato fora dos autos do pagamento e processo com aditivo não foram avaliados: INDISPONÍVEL"}, achados, funil)
