# -*- coding: utf-8 -*-
"""Folha do Tribunal de Contas do Estado: servidores, conselheiros e membros do MP de Contas, por mês, com cada verba (desde 01/2018).

A consulta antiga (`www.tcerj.tc.br/portlet-portaltransparencia`) ainda responde, mas PAROU em 12/2023: não usar. A que vale é a que o
portal da transparência do TCE aponta hoje. A página abre uma sessão anônima (`check-config`) antes de consultar; sem ela, a
exportação responde 403. Não traz CPF nem matrícula."""
from __future__ import annotations

import csv
import io
import json

import httpx

from compliance_agent.collectors.folha_mes import coletar_meses
from compliance_agent.collectors.formato import valor_br

_BASE = "https://tcerjtransparencia.admrh.inf.br/rhsysportaltransp/api/"
_FONTE = "tcerj_folha"
_ORGAO = ("TCE-RJ", "Tribunal de Contas do Estado do RJ")
LISTAS = ("relacaoservidores", "relacaomagistradostru")
# começo do rótulo da coluna → rótulo que a régua do teto entende
_GANHOS = {"Remuneração Cargo Efetivo": "Remuneração do cargo efetivo", "Outras Verbas Remuneratórias": "Outras verbas remuneratórias",
           "Função Gratificada": "Função de confiança ou cargo em comissão", "Abono de Permanência": "Abonos e complementos",
           "Indenizações": "Auxílios e indenizações", "Férias": "Férias (1/3)", "13º": "13 salário",
           "Outros Valores Indenizatórios": "Auxílios (outros valores indenizatórios)"}
_DESCONTOS = {"Redutor": "Desconto Excedente", "Imposto de Renda": "Imposto de renda", "Previdência": "Previdência",
              "Pensão Alimentícia": "Pensão alimentícia", "Outros Descontos": "Outros descontos"}


def ler_csv(texto: str, competencia: str) -> list[dict]:
    tab = [x for x in csv.reader(io.StringIO(texto), delimiter=";")]
    ref = next((x[1] for x in tab if len(x) > 1 and x[0].startswith("Referência")), "")
    if ref[3:] != f"{competencia[5:7]}/{competencia[:4]}":
        raise ValueError(f"servidores: pedi {competencia} e veio «{ref}»")
    i = next(k for k, x in enumerate(tab) if x and x[0] == "Nome")
    cab = tab[i]

    def col(comeco: str) -> int | None:
        return next((k for k, c in enumerate(cab) if c.startswith(comeco)), None)
    g, d = ({rot: col(k) for k, rot in m.items()} for m in (_GANHOS, _DESCONTOS))
    liq, func = col("Remuneração após deduções"), col("Cargo em Comissão:")
    cargo = next(k for k in (col("Categoria padrão"), col("Cargo:"), col("Cargo")) if k is not None)
    if liq is None or any(g[r] is None for r in ("Remuneração do cargo efetivo", "Auxílios e indenizações")):
        raise ValueError("servidores: colunas mudaram")

    def v(x: list[str], k: int | None) -> float:
        return (valor_br(x[k]) or 0.0) if k is not None and k < len(x) else 0.0
    out = []
    for x in tab[i + 1:]:
        if len(x) <= liq or not x[0].strip():
            continue
        verbas = {r: v(x, k) for r, k in g.items() if v(x, k)}
        desc = {r: -v(x, k) for r, k in d.items() if v(x, k)}          # a planilha traz desconto com sinal de menos; estorno inverte
        f = x[func].strip() if func is not None and func < len(x) else ""
        out.append({"nome": x[0].strip(), "matricula": "", "cargo": x[cargo].strip() + (f" / {f}" if f and f != "Não se Aplica" else ""),
                    "vinculo": "Servidor", "bruto": round(sum(verbas.values()), 2),
                    # o líquido publicado não conta a coluna 14, que também foi paga
                    "liquido": round((valor_br(x[liq]) or 0.0) + verbas.get("Auxílios (outros valores indenizatórios)", 0.0), 2),
                    "abonos": verbas.get("Abonos e complementos", 0.0), "descontos": round(sum(desc.values()), 2),
                    "verbas": verbas, "verbas_descontos": desc})
    return out


def _rotulo_tru(grupo: str, codigo: str, descricao: str) -> str:
    """Nome da verba da tabela unificada (TRU) como a régua do teto entende; o que não tem par fica com o nome do órgão."""
    d = descricao.casefold()
    if "indeniz" in grupo.casefold():
        return "Auxílios e indenizações"
    if "13º" in d or "natalina" in d:
        return "13 salário"
    if "férias" in d:
        return "Férias (1/3)"
    if "permanência" in d:
        return "Abonos e complementos"
    if any(x in f"{grupo} {descricao}".casefold() for x in ("retroativ", "atrasad", "acumuladamente", "exercícios anteriores")):
        return "Outras vantagens"
    return descricao


def ler_tru(texto: str, competencia: str) -> list[dict]:
    """Conselheiros e MP de Contas: um bloco por pessoa (nome, cargo, órgão, vínculo) seguido das verbas com código TRU.

    O «Total Bruto» e o «Total Líquido» do TCE deixam de fora as parcelas indenizatórias e os atrasados (11/2026: total de R$ 41.845,48 com outros
    R$ 67.316,28 fora dele). Aqui o bruto e o líquido são tudo o que a pessoa recebeu; o total publicado serve de conferência."""
    tab = [x for x in csv.reader(io.StringIO(texto), delimiter=";") if any(y.strip() for y in x)]
    ref = next((x[1] for x in tab if len(x) > 1 and x[0].startswith("Referência")), "")
    if ref[3:] != f"{competencia[5:7]}/{competencia[:4]}":
        raise ValueError(f"conselheiros: pedi {competencia} e veio «{ref}»")
    out, r, fora = [], None, {}
    for ant, x in zip(tab, tab[1:]):
        if ant[0] == "Nome":
            r = {"nome": x[0].strip(), "matricula": "", "cargo": x[1].strip(), "vinculo": x[3].strip().capitalize(), "bruto": None,
                 "liquido": 0.0, "abonos": 0.0, "descontos": 0.0, "verbas": {}, "verbas_descontos": {}}
            out.append(r)
        elif r and len(x) >= 4 and x[0] == "TOTAIS":
            v, que = valor_br(x[3].replace("R$", "")) or 0.0, x[1].casefold()
            r["bruto" if "bruto" in que else "liquido" if "líquid" in que else "descontos"] = abs(v)
        elif r and len(x) >= 4 and x[1].startswith("TRU-") and (v := abs(valor_br(x[3].replace("R$", "")) or 0.0)):
            alvo, rot = ("verbas_descontos", "Desconto Excedente" if x[1] == "TRU-9001" else x[2]) if x[0] == "Descontos" \
                else ("verbas", _rotulo_tru(x[0], x[1], x[2]))
            r[alvo][rot] = round(r[alvo].get(rot, 0.0) + v, 2)
            if x[0] not in ("Descontos", "Parcelas remuneratórias"):
                fora[id(r)] = fora.get(id(r), 0.0) + v
    for r in out:
        r["abonos"] = r["verbas"].get("Abonos e complementos", 0.0)
        a_mais = fora.get(id(r), 0.0)
        if r["bruto"] is None or abs(sum(r["verbas"].values()) - a_mais - r["bruto"]) > 0.05:
            raise ValueError(f"conselheiros {competencia}: as verbas não somam o total bruto publicado")
        r["bruto"], r["liquido"] = round(r["bruto"] + a_mais, 2), round(r["liquido"] + a_mais, 2)
    return out


def coletar(max_meses: int = 12, desde: str = "2020-01") -> dict:
    with httpx.Client(verify=False, timeout=120, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True) as cli:
        if cli.get(_BASE + "tracking/check-config").json().get("exigeCaptcha") == "S":
            raise ValueError("o portal do TCE passou a exigir captcha")
        refs, pag = {}, 1
        while True:
            r = cli.get(_BASE + "lov/referencia", params={"page": pag}).json()
            refs |= {f"{x['descricao'][3:]}-{x['descricao'][:2]}": x["codigo"] for x in r["dados"]}
            if not r.get("hasMore"):
                break
            pag += 1

        def baixar(comp: str) -> list[dict]:
            regs = []
            for lista in LISTAS:
                r = cli.get(f"{_BASE}{lista}/csv", params={"referencia": refs[comp], "orgao": "null", "cargo": "null",
                                                           "vinculo": "null", "matricula": "null"})
                r.raise_for_status()
                if '"Nome"' not in (texto := r.content.decode("utf-8-sig")):
                    if lista == "relacaoservidores":
                        return []
                    continue                     # a lista de conselheiros só existe desde 09/2026
                regs += ler_csv(texto, comp) if lista == "relacaoservidores" else ler_tru(texto, comp)
            return regs
        return coletar_meses(_FONTE, _ORGAO, [c for c in refs if c >= desde], baixar, max_meses)


if __name__ == "__main__":
    print(json.dumps(coletar(), ensure_ascii=False, indent=1))
