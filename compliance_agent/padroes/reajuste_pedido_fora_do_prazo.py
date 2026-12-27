# -*- coding: utf-8 -*-
"""Reajuste concedido por apostila embora o pedido tenha chegado depois do prazo de decadência do próprio contrato.

ORIGEM (leitura direta, 27/12/2026):
  · Contrato 030/2023 (SEIOP × Statled, SEI-330018/001148/2022): índice de novembro/2024, pedido de 29/10/2025
    (118061397), apostila de R$ 548.184,47 (121518827); a cláusula 5ª, § 3º, dá 60 dias.
  · Contrato 040/2022 (SEHIS × R2X, SEI-170026/002565/2021): índice de outubro/2025, pedido de outubro/2026.

SINAL: o contrato traz «o prazo decadencial para o contratado solicitar o pagamento do reajuste (…) é de N dias, contados
da publicação do índice»; a apostila de reajuste diz o período do índice e os documentos do pedido; e o primeiro pedido
entrou mais de N dias depois da publicação (dada como feita no mês seguinte ao fim do período). A data do pedido é o
dia 1º do mês em que o SEI chegou àquele número (config/sei_numeracao_mensal.json) — piso: o pedido não é mais velho.
`medio`: ninguém nos autos trata do prazo; `fraco`: parecer, despacho ou nota técnica posterior fala em decadência ou
preclusão do reajuste (edital, contrato e aditivo só repetem a regra).

EXPLICAÇÕES INOCENTES AVALIADAS
  · pedido anterior refeito (Hydra, 330018/001076/2021: pedido de maio/2023, reapresentado em novembro) → vale o
    primeiro documento de reajuste depois do fim do período, em qualquer apostila do mesmo contrato e período, também
    nos outros processos do acervo (330001/000884/2024 é o pagamento da mesma obra);
  · repactuação por convenção coletiva segue outra regra → fora;
  · pedido em processo que não está no acervo não aparece aqui → por isso nunca passa de medio;
  · índice publicado com atraso → o prazo só começa no último dia do mês seguinte ao período, e só conta atraso de mais
    de 30 dias (a numeração do SEI dá o mês, não o dia);
  · contrato de ano posterior ao do índice (Verona, 4/2024, índice até 09/2023) → não havia como pedir antes: fora.
LIMITE: apostila que não escreve o período do índice (a da Vila Nova fala em «anualidade») não é alcançada.

NORMA: cláusula de reajuste do contrato; Código Civil, art. 211 (decadência convencional); Lei 8.666/1993, art. 40, XI,
e art. 65, § 8º. Indício, não acusação.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from functools import lru_cache

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes._comum import RAIZ
from compliance_agent.padroes._mrosc_comum import plano

ID = "reajuste_pedido_fora_do_prazo"

_PRAZO = re.compile(r"prazo decadencial[^.]{0,120}reajuste[^.]{0,160}?(\d{1,3}) \([a-z ]+\) dias")
_MESES = ("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
          "novembro", "dezembro")
_MES = r"(\d{2}|" + "|".join(_MESES) + r")(?: ?/ ?| de )(20\d{2})(?: \([^)]{0,40}\))?"
_PERIODO = re.compile(_MES + r" (?:a|ate) " + _MES)
_PEDIDO = re.compile(r"(?:solicitacao|solicitado|requisitado|requerimento|pedido)[^;]{0,160}")
_VALOR = re.compile(r"(?:valor deste te\w+(?: de)? apostilamento e de|equivalente a) r\$ ?([\d.]+,\d{2})")
_NUM = re.compile(r"\((\d{8,9})\)\s*$|\b(\d{8,9})\s*$")
_CONTRATO = re.compile(r"contrato", re.I)
_APOSTILA = re.compile(r"apostil", re.I)
_NAO_ATO = re.compile(r"minuta|publica|extrato", re.I)
_REAJUSTE = re.compile(r"reajust", re.I)
# Papel que PAGA o reajuste anterior não é pedido do novo (Lytorânea, 330001/000973/2024: 40 anexos desses).
_PAGAMENTO = re.compile(r"medi[cç]|\bmed\b|nota fiscal|\bnf\b|\biss\b|cronograma|\bcrono\b|publica|empenho|atesto", re.I)
_ANALISE = re.compile(r"parecer|despacho|nota t[eé]cnica|manifesta|promo[cç][aã]o|of[ií]cio", re.I)
_REPETE_CLAUSULA = re.compile(r"prazo decadencial.{0,700}?codigo civil")
_TRATA = re.compile(r"(decad[ei]|decai|preclus)[^;]{0,200}reajust|reajust[^;]{0,200}(decad[ei]|decai|preclus)")
_FOLGA_DIAS = 30
_N_CONTRATO = re.compile(r"contrato[^\d]{0,40}(\d{1,4})/(20\d{2})")


def prazo(texto: str) -> int | None:
    m = _PRAZO.search(C.norm(plano(texto)))
    return int(m[1]) if m else None


def _mes(s: str) -> int:
    return int(s) if s.isdigit() else _MESES.index(s) + 1


def apostila(texto: str) -> dict | None:
    """{fim: (ano, mês) do 1º período do índice, pedidos: [nº SEI], valor} — None se não for reajuste por índice."""
    t = C.norm(plano(texto))
    if "reajust" not in t or "repactua" in t:
        return None
    fins = [(int(m[4]), _mes(m[3])) for m in _PERIODO.finditer(t) if 1 <= _mes(m[3]) <= 12]
    ids = [int(n) for m in _PEDIDO.finditer(t) for n in re.findall(r"\b\d{8,9}\b", m[0])]
    if not fins or not ids:
        return None
    v, n = _VALOR.search(t), _N_CONTRATO.search(t)
    return {"fim": min(fins), "contrato": f"{int(n[1])}/{n[2]}" if n else None, "pedidos": ids, "valor": C.num(v[1]) if v else None}


def ultimo_dia(fim: tuple[int, int], dias: int) -> date:
    """Último dia do pedido: N dias depois do fim do mês seguinte ao período."""
    meses = fim[0] * 12 + fim[1] + 1          # mês posterior ao da publicação
    return date(meses // 12, meses % 12 + 1, 1) - timedelta(days=1) + timedelta(days=dias)


def _numero(d: dict) -> int | None:
    m = _NUM.search(str(d.get("titulo") or ""))
    return int(m[1] or m[2]) if m else None


@lru_cache(maxsize=1)
def _numeracao() -> list[tuple[int, date]]:
    t = json.loads((RAIZ / "config" / "sei_numeracao_mensal.json").read_text(encoding="utf-8"))["primeiro_numero"]
    return sorted((n, date(int(m[:4]), int(m[5:]), 1)) for m, n in t.items())


def nao_antes_de(numero: int) -> date | None:
    """1º dia do mês em que a numeração do SEI (única no Estado) chegou a `numero`; antes da tabela → None."""
    return max((dia for n, dia in _numeracao() if n <= numero), default=None)


def _trata_do_prazo(texto: str) -> bool:
    return bool(_TRATA.search(_REPETE_CLAUSULA.sub(" ; ", C.norm(plano(texto)))))


def _processo(pasta, man, sel):
    titulos = [(str(d.get("titulo") or ""), d) for d in sel]
    aps = [(t, d) for t, d in titulos if _APOSTILA.search(t) and not _NAO_ATO.search(t)]
    cob = {"processos_com_apostila": 1 if aps else 0}
    lidas = [(d, a) for _, d in aps if (a := apostila(C.ler(pasta, man, d)))]
    if not lidas:
        return [], cob
    dias = next((p for t, d in titulos if _CONTRATO.search(t) and not _APOSTILA.search(t)
                 if (p := prazo(C.ler(pasta, man, d)))), None)
    if not dias:
        return [], {**cob, "sem_a_clausula": 1}
    textos = {n: (t, d) for t, d in titulos if (n := _numero(d))}
    achados = []
    for fim in sorted({a["fim"] for _, a in lidas}):
        grupo = [(d, a) for d, a in lidas if a["fim"] == fim]
        fecho = date(fim[0] + fim[1] // 12, fim[1] % 12 + 1, 1)
        pedidos = {n for _, a in grupo for n in a["pedidos"]}
        pedidos |= {n for n, (t, _) in textos.items()
                    if _REAJUSTE.search(t) and not _APOSTILA.search(t) and not _PAGAMENTO.search(t) and (q := nao_antes_de(n)) and q >= fecho}
        primeiro = min(pedidos)
        d, a = max(grupo, key=lambda g: g[1]["valor"] or 0)
        tratam = [d for n, (t, d) in textos.items() if n > primeiro and _ANALISE.search(t) and not _CONTRATO.search(t)
                  and _trata_do_prazo(C.ler(pasta, man, d))]
        achados.append({
            "processo": C.processo(pasta.name), "grau": "fraco" if tratam else "medio", "contrato": a["contrato"],
            "valor_reajuste": a["valor"], "_pedido": primeiro, "_fim": fim, "_dias": dias, "_doc": C.numero_doc(d),
            "_tratam": C.numero_doc(tratam[0]) if tratam else None,
            "porque": ("Inocente avaliada: pode haver pedido anterior fora do acervo, ou reconhecimento do direito pela "
                       "Administração. Pedir o protocolo do primeiro pedido e o ato que afastou a decadência."),
            "fonte": "SEI (manifesto + texto)"})
    return achados, {**cob, "com_a_clausula": 1}


# O contrato de obra muda de prefixo no SEI quando a secretaria muda (Hydra: 330018 na obra, 330001 no pagamento).
_OBRAS = {"170026", "330001", "330018", "490001"}


def _orgao(processo: str) -> str:
    """Número de contrato só identifica dentro do órgão: há um 002/2023 na SEGOV e outro na secretaria 510001."""
    p = processo.removeprefix("SEI-")[:6]
    return "obras" if p in _OBRAS else p


def fora_do_prazo(candidatos: list[dict]) -> list[dict]:
    """Só quem pediu depois do prazo, contado o primeiro pedido do mesmo contrato e período em TODOS os processos."""
    primeiro: dict[tuple, int] = {}
    for a in candidatos:
        if a["contrato"]:
            k = (_orgao(a["processo"]), a["contrato"], a["_fim"])
            primeiro[k] = min(a["_pedido"], primeiro.get(k, a["_pedido"]))
    out = []
    for a in candidatos:
        fim, dias, doc, tratam = a.pop("_fim"), a.pop("_dias"), a.pop("_doc"), a.pop("_tratam")
        pedido = min(a.pop("_pedido"), primeiro.get((_orgao(a["processo"]), a["contrato"], fim), 10 ** 10))
        dt, fim_prazo = nao_antes_de(pedido), ultimo_dia(fim, dias)
        if not dt or (dt - fim_prazo).days <= _FOLGA_DIAS or (a["contrato"] and int(a["contrato"][-4:]) > fim[0]):
            continue
        a["atraso_dias"] = (dt - fim_prazo).days
        a["prova"] = (f"{doc}: contrato {a['contrato'] or 'sem número lido'}, índice até {fim[1]:02d}/{fim[0]}, pedido no "
                      f"SEI {pedido} (não antes de {dt:%d/%m/%Y}); o contrato dá {dias} dias, vencidos até "
                      f"{fim_prazo:%d/%m/%Y}"
                      + (f" · reajuste de R$ {C.fmt(a['valor_reajuste'])}" if a["valor_reajuste"] else "")
                      + (f" · o prazo é tratado em {tratam}" if tratam else ""))
        a["_periodo"] = fim
        out.append(a)
    return _um_por_reajuste(out)


def _um_por_reajuste(achados: list[dict]) -> list[dict]:
    """O mesmo reajuste volta em cada processo que paga o contrato (62/2021: nove vezes). Fica um achado por órgão, contrato e
    período, com os outros processos listados; se um deles trata do prazo, vale para todos."""
    grupos: dict[tuple, list[dict]] = {}
    for a in achados:
        chave = (_orgao(a["processo"]), a["contrato"], a.pop("_periodo")) if a["contrato"] else (a["processo"], a.pop("_periodo"))
        grupos.setdefault(chave, []).append(a)
    out = []
    for g in grupos.values():
        a = min(g, key=lambda x: (x["grau"] != "fraco", -(x["valor_reajuste"] or 0), x["processo"]))
        a["outros_processos"] = sorted({x["processo"] for x in g} - {a["processo"]})
        out.append(a)
    return out


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    achados, cob, _ = C.varrer_acervo(None, _processo, so=so, limite=limite)
    achados = fora_do_prazo(achados)
    C.completar_com_ob(achados)
    cob["numeracao_do_sei_ate"] = f"{_numeracao()[-1][1]:%m/%Y}"    # pedido mais novo conta como deste mês: refazer a tabela
    cob["universo_definicao"] = "processos com apostila de reajuste por índice"
    return C.resultado(ID, cob.get("processos_com_apostila", 0), cob, achados, "data/sei_arquivo/*/manifest.json + texto")
