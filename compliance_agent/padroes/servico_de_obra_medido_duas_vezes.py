# -*- coding: utf-8 -*-
"""Serviço de obra medido duas vezes no mesmo boletim: uma à parte e outra dentro da composição (EMOP) de outro item também medido.

ORIGEM (perícia, conferido em 1º/01/2027, FAETEC): SEI-260005/005464/2026, doc 134403445: 3.415,31 m² de preparo da parede (17.018.0060-A: selador e duas
demãos de massa), R$ 118.203,75, e os mesmos 3.415,31 m² de pintura (17.018.0115-A), cuja descrição já traz «UMA DEMAO DE SELADOR ACRILICO, DUAS DEMAOS DE
MASSA ACRILICA». SEI-260005/001122/2026, doc 125057074: 13,00 m³ de entulho em três caçambas «INCLUSIVE CARREGAMENTO, TRANSPORTE E DESCARREGAMENTO» e os
mesmos 13,00 m³ pagos em t x km. SEI-260005/005537/2026, doc 134400910: andaime de 67,50 m² (dez peças), transporte medido como 67,50 x 30 km x 10.

SINAL, sempre com os dois itens medidos (quantidade x preço = total) no mesmo documento:
  preparo  forte = quantidades iguais e a pintura traz tantas demãos de massa quanto o preparo; medio = iguais, e a pintura repete só parte (o selador e menos
           massa); medio também = quantidades diferentes, mas as mesmas paredes nas duas memórias, em metade ou mais da menor.
  entulho  forte = o mesmo volume nas duas memórias e caçambas que o comportam; medio = só as caçambas comportam todo o volume levado de caminhão.
  andaime  forte = área x km x nº de peças, quando a área já é a soma das peças; medio = outro multiplicador acima de dois.
  Soma do processo abaixo de R$ 1.000,00 = fraco. O valor é o do item repetido (no andaime, o que passa de ida e volta).
FORA (por código): pintura «SOBRE SUPERFICIE JA PREPARADA … EXCLUSIVE ESTE PREPARO» (17.018.0031) e pintura sem massa; item com quantidade zero no mês;
caminhão com volume maior que o das caçambas (parte foi de um jeito, parte de outro); andaime vezes dois (ida e volta); planilha com colunas de contrato, mês e
acumulado (o leitor só aceita preço, quantidade e total).
MEDIÇÃO (1º/01/2027, acervo inteiro: 43.734 pastas, 4.512 boletins): 22 processos fortes, 12 médios e 1 fraco, da FAETEC e da EMOP; repetido por inteiro,
R$ 421.829,35. Lidos no original: 011066/2025 (1.733,44 m²) e 001660/2025 (255,00 m²) trazem as mesmas medidas linha a linha nas duas memórias; em
SEI-330003/002361/2025 a memória da pintura diz «REFERENCIA AREA 17.018.0060-A 111,44», isto é, copia a área do preparo.
INOCENTES NÃO EXCLUÍDAS: o preparo é de outra parede com a mesma área; o caminhão levou outro material (terra, fresado) de volume igual; o andaime fez várias
viagens; estorno em medição seguinte. Conferir a memória dos dois itens e o diário de obra.
IRMÃS: `memoria_de_calculo_nao_fecha`, `marcacao_de_quadra_pela_area_cheia`. Norma: Lei 4.320/1964 art. 63; Lei 14.133/2021 arts. 117 e 140; catálogo EMOP.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "servico_de_obra_medido_duas_vezes"
MINIMO = 1000.0
_TIT = re.compile(r"med(?![ai]c)|medi[cç]|boletim|planilha|anexo", re.I)
_TIT_FORA = re.compile(r"proposta|cota[cç]|or[cç]a|contrato|edital|termo de refer|parecer|despacho|cronograma|licita", re.I)
_V = r"(?:\d{1,3}(?:\.\d{3})+,\d{2,4}|\d+,\d{2,4})"
_COD = r"\d{2}\.\d{3}\.\d{4}"
_ITEM = re.compile(rf"(?<![\d.])({_COD})-?[\da-z]? ((?:(?!{_COD}-).){{10,700}}?) (m2 ?x ?km|t ?x ?km|m2|un) (?:r\$ )?({_V})(?: r\$)?(?: \d+(?:,\d+)?%)? ({_V}) ({_V})(?: r\$)?"
                   r"(?= (?:\d\d?(?:\.\d\d?\d?)+|total|sub|\d{5,6})\b)")
_JA_PREPARADA = re.compile(r"ja preparada|exclusive este preparo")
_MASSAS = (("duas demaos de massa", 2.0), ("demao de meia massa", 0.5), ("uma demao de massa", 1.0))
_CACAMBA, _ANDAIME, _ALUGUEL = "04.014.0095", "04.020.0122", "05.006.0001"
_M3_CACAMBA = 5.0


def _massa(desc: str) -> float:
    return next((n for s, n in _MASSAS if s in desc), 0.0)


def itens(t: str) -> list[dict]:
    """Linhas «código descrição un preço quantidade total» com a conta fechando. `t` já normalizado (C.norm)."""
    out = []
    for m in _ITEM.finditer(t):
        p, q, tot = C.num(m[4]), C.num(m[5]), C.num(m[6])
        if tot > 0 and abs(p * q - tot) <= max(1.0, 0.01 * tot):
            out.append({"cod": m[1], "desc": m[2], "un": m[3].replace(" ", ""), "preco": p, "qtd": q, "total": tot, "fim": m.end()})
    return out


def _memoria(t: str, cod: str, un: str) -> str:
    """O trecho da memória de cálculo do item: «código un quantidade …» até o próximo código."""
    m = re.search(rf"(?<![\d.]){re.escape(cod)}-?[\da-z]? {un} {_V}(.*?)(?= {_COD}-|$)", t)
    return m[1][:6000] if m else ""


def _medidas(mem: str, un: str) -> collections.Counter:
    return collections.Counter(C.num(v) for v in re.findall(rf"({_V}) {un}(?![\w²³])", mem))


def _preparo(t: str, its: list[dict]) -> list[dict]:
    out = []
    pinturas = [i for i in its if re.match(r"(?:re)?pintura", i["desc"]) and "selador" in i["desc"] and _massa(i["desc"]) and not _JA_PREPARADA.search(i["desc"])]
    for a in (i for i in its if i["desc"].startswith("preparo de superf") and _massa(i["desc"])):
        b = next((b for b in pinturas if abs(a["qtd"] - b["qtd"]) < 0.02), None)
        comum = a["qtd"]
        if b:
            pinturas.remove(b)
            grau = "forte" if _massa(b["desc"]) >= _massa(a["desc"]) else "medio"
        else:
            ma = _medidas(_memoria(t, a["cod"], "m2"), "m²")
            ma.pop(a["qtd"], None)
            for b in pinturas:
                mb = _medidas(_memoria(t, b["cod"], "m2"), "m²")
                mb.pop(b["qtd"], None)
                comum = round(sum(v * n for v, n in (ma & mb).items()), 2)
                if comum >= 0.5 * min(a["qtd"], b["qtd"]) and comum <= 1.01 * min(a["qtd"], b["qtd"]):
                    break
            else:
                continue
            grau = "medio"
        out.append({"tipo": "preparo", "grau": grau, "comum": comum, "valor": round(comum * a["preco"], 2) if comum != a["qtd"] else a["total"],
                    "texto": f"preparo da superfície ({a['cod']}) {C.fmt(a['qtd'])} m², R$ {C.fmt(a['total'])}, e pintura que já o inclui ({b['cod']}) {C.fmt(b['qtd'])} m²"
                             + ("" if comum == a["qtd"] else f"; {C.fmt(comum)} m² das mesmas paredes nas duas memórias")})
    return out


def _entulho(t: str, its: list[dict]) -> list[dict]:
    cs = [i for i in its if i["cod"] == _CACAMBA]
    ts = [i for i in its if i["un"] == "txkm" and "andaime" not in i["desc"]]
    if len(cs) != 1 or len(ts) != 1:
        return []
    (a,), (b,) = cs, ts
    vols = _medidas(_memoria(t, b["cod"], "t ?x ?km"), "m³")
    vol = round(sum(v * n for v, n in vols.items()), 2)
    if not vol or vol > a["qtd"] * _M3_CACAMBA * 1.001:
        return []
    igual = bool(vols.keys() & _medidas(_memoria(t, _CACAMBA, "un"), "m³").keys())
    return [{"tipo": "entulho", "grau": "forte" if igual else "medio", "comum": vol, "valor": b["total"],
             "texto": f"{C.fmt(a['qtd'])} caçamba(s) de 5 m³ com transporte incluído, R$ {C.fmt(a['total'])}, e {C.fmt(vol)} m³ de novo em t x km ({b['cod']}), R$ {C.fmt(b['total'])}"}]


def _andaime(t: str, its: list[dict]) -> list[dict]:
    out = []
    for i in (i for i in its if i["cod"] == _ANDAIME):
        for m in re.finditer(rf"{_ANDAIME}-?[\da-z]? m2 ?x ?km ({_V}) [a-z() ]{{0,60}}({_V}) m² ({_V}) km ({_V}) und(?! {_V} m² {_V} km)", t):
            q, area, km, n = (C.num(x) for x in m.groups())
            antes = t[max(0, m.start() - 700):m.start()]
            alug = antes[antes.rfind(_ALUGUEL):] if _ALUGUEL in antes else ""
            pecas = [[C.num(x) for x in p] for p in re.findall(rf"({_V}) und ({_V}) m ({_V}) m", alug)]
            total = sum(a * b * c for a, b, c in pecas)
            if abs(q - i["qtd"]) > 0.02 or abs(area * km * n - q) > 0.01 * q or n <= 2 or not total or area * n <= 2.02 * total:
                continue
            forte = abs(area - total) < 0.02 * total and abs(n - sum(p[0] for p in pecas)) < 0.01
            out.append({"tipo": "andaime", "grau": "forte" if forte else "medio", "comum": round(total, 2), "valor": round((q - 2 * total * km) * i["preco"], 2),
                        "texto": f"andaime de {C.fmt(total)} m² transportado como {C.fmt(area)} m² x {C.fmt(km)} km x {C.fmt(n)}"
                                 + (" (o número de peças, que já está na área)" if forte else "")})
            break
    return out


def avaliar(texto: str) -> list[dict]:
    """[{tipo, grau, comum, valor, texto}] de um boletim de medição. Função pura."""
    t = re.sub(r" -(?= r\$)", " 0,00", C.norm(re.sub(r"[―─]+", " ", (texto or "").replace("²", "\u0001").replace("³", "\u0002")))).replace("\u0001", "²").replace("\u0002", "³")
    its = itens(t)
    return _preparo(t, its) + _entulho(t, its) + _andaime(t, its)


def juntar(processo: str, achados: list[dict]) -> dict | None:
    """Um achado por processo; o mesmo boletim juntado de novo conta uma vez."""
    unicos = list({(a["tipo"], a["comum"], a["valor"]): a for a in reversed(achados)}.values())
    if not unicos:
        return None
    unicos.sort(key=lambda a: (a["grau"] != "forte", -a["valor"]))
    fortes, soma = sum(a["valor"] for a in unicos if a["grau"] == "forte"), sum(a["valor"] for a in unicos)
    return {
        "processo": processo, "grau": "forte" if fortes >= MINIMO else "medio" if soma >= MINIMO else "fraco", "valor_repetido": round(soma, 2),
        "valor_forte": round(fortes, 2), "itens": len(unicos), "docs": list(dict.fromkeys(a["doc"] for a in unicos))[:20],
        "prova": f"{len(unicos)} item(ns) também dentro de outro item medido; repetido por inteiro, R$ {C.fmt(fortes)}; em parte ou a conferir, até R$ {C.fmt(soma - fortes)}: " + " | ".join(f"{a['doc']}: {a['texto']}" for a in unicos[:4]),
        "porque": ("a descrição da composição paga já inclui o serviço medido à parte. Inocentes não excluídas: preparo de outra parede com a mesma área; caminhão com outro "
                   "material do mesmo volume; várias viagens do andaime; estorno em medição seguinte. Conferir as duas memórias de cálculo e o diário de obra"),
        "fonte": "boletim e memória de cálculo da medição nos autos (data/sei_arquivo)"}


def _do_processo(pasta, man, sel):
    cob, ach = collections.Counter(), []
    for d in sel:
        if _TIT_FORA.search(str(d.get("titulo") or "")):
            continue
        texto = C.ler(pasta, man, d) or ""
        if _CACAMBA not in texto and _ANDAIME not in texto and "PREPARO DE SUPERF" not in texto.upper():
            continue
        cob["boletins_lidos"] += 1
        ach += [{**a, "doc": C.numero_doc(d)} for a in avaliar(texto)]
    r = juntar(C.processo(pasta.name), ach)
    return ([r] if r else []), cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    achados, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
