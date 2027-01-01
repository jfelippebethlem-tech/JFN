# -*- coding: utf-8 -*-
"""Conta de água cobrada pela média: hidrômetro parado por três meses ou mais, ou leitura feita e deixada de lado.

ORIGEM (perícia, 01/01/2027): Polícia Civil × Águas do Rio, SEI-360017/000178/2026 (131327738): o hidrômetro foi de 273 para 329 (56 m³), tipo «LEITURA NORMAL», e a conta
cobrou 1.264 m³, que é a média. Repete-se em SEI-210001/017173/2025: conta de 03/2026 com 397 m³ lidos e 888 cobrados; e uma penitenciária com o hidrômetro parado em
151418 de janeiro a junho de 2025, cerca de 5.400 m³ e R$ 190 mil por mês.

SINAL, por matrícula, na conta individual da Águas do Rio («0 0 0 1 | 38510 38907 | datas | LEITURA NORMAL | 0 888 888 33»: economias, leituras, tipo, resíduo, cobrado, média, dias):
  A. acima do lido: «LEITURA NORMAL», o aparelho andou, e o cobrado é a média e passa de 1,2 × o lido. Excesso = (cobrado − lido) / cobrado × (água + esgoto);
  B. sem medição: «MEDIA CONSUMO» em três referências seguidas ou mais, com a mesma leitura parada.
  forte = A em duas contas ou mais, somando R$ 10.000,00; medio = A ou B de R$ 10.000,00 ou mais; fraco = menos.
FORA (por código): média acertada depois (a leitura seguinte cobra menos do que o aparelho andou); tarifa mínima de 15 m³ por economia; aparelho trocado ou recém-instalado; 2ª via.
INOCENTES NÃO EXCLUÍDAS: unidade com outro hidrômetro não mostrado; acerto em conta que não está nos autos; acesso ao hidrômetro impedido pelo próprio órgão (a conta avisa de multa a partir
do terceiro mês). B não prova cobrança a maior: prova que se pagou sem medição e ninguém pediu o conserto.
Norma: Lei 4.320/1964 art. 63, §1º, II (a liquidação apura a importância exata a pagar); Lei 14.133/2021 art. 117 (fiscalização anota e manda corrigir a falha).
MEDIÇÃO (1º/01/2027, 16.594 pastas da VM-1; o acervo inteiro falta): 38 processos com conta legível, 4 acendem: 3 fortes (210001/017173/2025, 310003/001849/2023, 030002/001009/2025;
R$ 329.609,37 acima do lido) e 1 médio (210098/000112/2023, hidrômetro parado, R$ 2.317.723,31 pagos sem medição). Seis contas cobram mais que o lido sem ser pela média
(210098/000112/2023, out/2023: 1.991 m³ lidos, 8.567 cobrados, média 10.219) e não acendem: a conta não explica a diferença. 360017/000178/2026 foi lido fora do acervo da VM-1: forte.
NÃO LÊ: fatura agrupada, que não traz a leitura anterior; conta escaneada; Cedae, Iguá e Prolagos.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "agua_cobrada_pela_media"
CORTE, ACIMA, MINIMO_M3, MESES, POR_ECONOMIA = 10_000.0, 1.2, 20, 3, 15
_TIT = re.compile(r"fatura(?!mento)|\bcontas?\b|[aá]gua|demonstrativo|boleto|nota fiscal|anexo", re.I)
_CONTA = re.compile(r"([a-z0-9]{6,14}) \d{4,8} \d\d/\d\d/\d{4} (\d+) (\d+) (\d+) (\d+) (\d{1,7}) (\d{1,7}) \d\d/\d\d/\d{4} \d\d/\d\d/\d{4} \d\d/\d\d/\d{4} "
                    r"(leitura normal|media consumo) (\d+) (\d+) (\d+) (\d{1,3})\b")
_MATRICULA = re.compile(r"(\d{9}-\d) (jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)/(20\d\d)\b")
_PARCELA = re.compile(r"total valor referente (esgoto|agua) ([\d.]+,\d\d)")
_MES = {m: i for i, m in enumerate("jan fev mar abr mai jun jul ago set out nov dez".split())}


def contas(texto: str) -> list[dict]:
    """[{matricula, mes, hidrometro, anterior, atual, media_usada, cobrado, media, minimo, valor}]; `mes` = ano × 12 + mês; `valor` = água + esgoto. Função pura."""
    t = C.norm(texto)
    ms, out = list(_CONTA.finditer(t)), []
    for k, m in enumerate(ms):
        ini = ms[k - 1].end() if k else 0
        mat = list(_MATRICULA.finditer(t, ini, m.start()))
        if not mat:
            continue
        depois = {p[1]: C.num(p[2]) for p in reversed(list(_PARCELA.finditer(t, m.end(), ms[k + 1].start() if k + 1 < len(ms) else len(t))))}
        out.append({"matricula": mat[-1][1], "ref": f"{mat[-1][2]}/{mat[-1][3]}", "mes": int(mat[-1][3]) * 12 + _MES[mat[-1][2]], "hidrometro": m[1], "anterior": int(m[6]),
                    "atual": int(m[7]), "tipo": m[8], "residuo": int(m[9]), "cobrado": int(m[10]), "media": int(m[11]),
                    "minimo": POR_ECONOMIA * sum(int(m[i]) for i in (2, 3, 4, 5)), "valor": round(sum(depois.values()), 2)})
    return out


def juntar(docs: list[tuple[str, str]]) -> list[list[dict]]:
    """Uma série por matrícula e hidrômetro, em ordem de mês; a 2ª via do mesmo mês conta uma vez."""
    series: dict[tuple, dict[int, dict]] = {}
    for doc, texto in docs:
        for c in contas(texto):
            series.setdefault((c["matricula"], c["hidrometro"]), {}).setdefault(c["mes"], {**c, "doc": doc})
    return [[s[m] for m in sorted(s)] for s in series.values()]


def _acertada(depois: dict | None, atual: int) -> bool:
    """A conta seguinte partiu da mesma leitura e cobrou menos do que o aparelho andou: abateu o que a média já tinha cobrado."""
    return bool(depois) and depois["anterior"] == atual < depois["atual"] and depois["cobrado"] - depois["residuo"] < depois["atual"] - depois["anterior"]


def _acima(s: list[dict]) -> list[dict]:
    out = []
    for c, depois in zip(s, [*s[1:], None]):
        lido, cobrado = c["atual"] - c["anterior"] + c["residuo"], c["cobrado"]
        if (c["tipo"] == "leitura normal" and 0 < c["anterior"] < c["atual"] and c["media"] in (cobrado, cobrado - c["residuo"]) and cobrado > max(ACIMA * lido, c["minimo"])
                and cobrado - lido >= MINIMO_M3 and not _acertada(depois, c["atual"])):
            out.append({**c, "lido": lido, "excesso": round(c["valor"] * (cobrado - lido) / cobrado, 2)})
    return out


def _paradas(s: list[dict]) -> list[dict]:
    out, bloco = [], []
    for c in [*s, None]:
        parada = c is not None and c["tipo"] == "media consumo" and 0 < c["anterior"] == c["atual"] and c["cobrado"] > c["minimo"]
        if parada and (not bloco or (c["mes"] == bloco[-1]["mes"] + 1 and c["atual"] == bloco[-1]["atual"])):
            bloco.append(c)
            continue
        if len(bloco) >= MESES and not _acertada(c, bloco[-1]["atual"]):
            out += bloco
        bloco = [c] if parada else []
    return out


def julgar(series: list[list[dict]]) -> dict | None:
    """{grau, acima, paradas, valor_acima_do_lido, valor_sem_medicao} ou None."""
    acima, paradas = [c for s in series for c in _acima(s)], [c for s in series for c in _paradas(s)]
    if not acima and not paradas:
        return None
    a, p = round(sum(c["excesso"] for c in acima), 2), round(sum(c["valor"] for c in paradas), 2)
    return {"grau": "forte" if len(acima) > 1 and a >= CORTE else "medio" if max(a, p) >= CORTE else "fraco", "acima": acima, "paradas": paradas,
            "valor_acima_do_lido": a, "valor_sem_medicao": p}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    series = juntar([(C.numero_doc(d), t) for d in sel if "FATURADO" in (t := C.ler(pasta, man, d) or "")])
    r = julgar(series)
    cob = {"processos_com_conta_lida": int(bool(series))}
    if not r:
        return [], cob
    prova = []
    if r["acima"]:
        c = max(r["acima"], key=lambda c: c["excesso"])
        prova.append(f"{len(r['acima'])} conta(s) com leitura feita e cobrança pela média, R$ {C.fmt(r['valor_acima_do_lido'])} acima do lido; a maior, {c['doc']}, matrícula {c['matricula']}, "
                     f"{c['ref']}: hidrômetro de {c['anterior']} para {c['atual']}, {c['lido']} m³, e {c['cobrado']} m³ cobrados")
    if r["paradas"]:
        c = max(r["paradas"], key=lambda c: c["valor"])
        n = sum(x["matricula"] == c["matricula"] for x in r["paradas"])
        prova.append(f"{len(r['paradas'])} conta(s) pela média com o hidrômetro parado por {MESES} meses seguidos ou mais, R$ {C.fmt(r['valor_sem_medicao'])} de água e esgoto; a maior, {c['doc']}, "
                     f"matrícula {c['matricula']}, leitura {c['atual']} em {n} meses, {c['cobrado']} m³ em {c['ref']}")
    return [{"processo": C.processo(pasta.name), "grau": r["grau"], "valor_acima_do_lido": r["valor_acima_do_lido"], "valor_sem_medicao": r["valor_sem_medicao"],
             "prova": "; ".join(prova),
             "porque": ("a conta atestada não é o consumo que o hidrômetro mostra. Inocentes não excluídas: outro hidrômetro na unidade, acerto em conta fora dos autos, acesso impedido pelo órgão. "
                        "Hidrômetro parado prova pagamento sem medição, não cobrança a maior"),
             "fonte": "conta de água nos autos (SEI)"}], cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, cob.get("processos_com_conta_lida", 0), cob, achados, "data/sei_arquivo × SIAFE")
