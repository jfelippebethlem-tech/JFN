# -*- coding: utf-8 -*-
"""Multa e juros por recolher tributo com atraso (INSS ou ISS retido, IR), pagos com dinheiro público.

ORIGEM (leitura de 27/12/2026, vault casos/fsaude-inss-recolhido-com-atraso-multa-2026.md): a Fundação Saúde retém o INSS das
empresas, recolhe meses depois e paga o encargo. SEI-080002/024121/2026: R$ 3.426.790,38. São 14 processos desde 2024, com
R$ 10.624.735,30.

SINAL: nota de liquidação do SIAFE com o subitem «97 - MULTAS, JUROS E DEMAIS ENCARGOS» e credor que é o fisco ou o banco que recebe a
guia. O valor é o do subitem, sem o principal. A OB não serve para medir: traz o valor cheio da guia. Sem a nota de liquidação nos
autos, vale a programação de desembolso que a cita. Cada nota de liquidação conta uma vez.
  · forte = R$ 100.000,00 ou mais no processo, fora de parcelamento ou decisão judicial;
  · medio = de R$ 1.000,00 até isso, ou encargo ligado a parcelamento ou decisão judicial;
  · fraco = abaixo de R$ 1.000,00.
Fica fora: liquidação por estimativa ou de valor redondo (UERJ, SEI-260007/004859/2026: reserva de R$ 100.000,00, não é encargo
ocorrido; ali vale cada programação de desembolso) e subitem 97 pago a fornecedor (juros de fatura são outro assunto). A mesma nota
anexada a vários processos conta uma vez, no primeiro.

INOCENTES NÃO EXCLUÍDAS: nota entregue tarde pela empresa, que então deve o encargo; glosa em discussão; falta de limite financeiro.
Norma: Lei 8.212/1991 art. 31 (recolher até o dia 20 do mês seguinte ao da nota); Lei 9.430/1996 art. 61; Lei 14.133/2021 art. 121.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from compliance_agent.padroes import _pagamento_comum as C

ID = "multa_de_tributo_recolhido_tarde"
TEXTO = C.RAIZ / "data" / "sei_texto"
GREP = "97 - MULTAS"      # o grep lê linha a linha: «MULTAS,» e «JUROS» costumam vir em linhas diferentes
FORTE, MEDIO = 100_000.0, 1_000.0
RESERVA = 10_000.0        # nota de valor redondo é reserva do ano (UERJ/HUPE: 2025NL00198, R$ 150.000,00, em vários processos)

_SUBITEM = re.compile(r"97 - MULTAS, ?JUROS E DEMAIS ENCARGOS")
_VALOR = re.compile(r"(?<![\d.,])" + C.MOEDA + r"(?!\d)")
_NL, _PD = re.compile(r"\b20\d\dNL\d{5}\b"), re.compile(r"\b20\d\dPD\d{5}\b")
_UG = re.compile(r"\b(\d{6}) - ")
_CREDOR = re.compile(r"Credor (\d{11,14}) - (.{3,60}?) (?:Valor|Natureza|Domic|Classif)")
_FISCO = re.compile(r"fazenda|receita federal|prefeitura|munic[íi]pi|seguridade|seguro social|\binss\b|\bbanco\b|\bbco\b", re.I)
_ESTIMATIVA = re.compile(r"por estimativa", re.I)
_PARCELA = re.compile(r"parcelament|agravo|liminar|decis[ãa]o judicial", re.I)


def encargo(texto: str) -> dict | None:
    """O encargo de uma nota de liquidação (ou da programação de desembolso que a cita). Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    cabeca = t[:420]
    tipo = "NL" if "Nota de Liquida" in cabeca else "PD" if "Programação de Desembolso" in cabeca else ""
    nl, pd = _NL.search(t), _PD.search(t)
    credor = _CREDOR.search(t)
    if not tipo or not nl or (tipo == "PD" and not pd) or not credor or not _FISCO.search(credor[2]):
        return None
    valores = [v for m in _SUBITEM.finditer(t) if (v := _VALOR.search(t, m.end(), m.end() + 260))]
    if not valores:
        return None
    ug, total = _UG.search(cabeca), round(sum(C.num(v[0]) for v in valores), 2)
    return {"tipo": tipo, "nl": nl[0], "doc_siafe": nl[0] if tipo == "NL" else pd[0], "ug": ug[1] if ug else "",
            "credor": credor[2], "valor": total,
            "estimativa": bool(_ESTIMATIVA.search(t)) or (tipo == "NL" and total % RESERVA == 0), "parcelamento": bool(_PARCELA.search(t)),
            "trecho": C.trecho(t, valores[0].start() - 60, valores[0].end(), 0)}


def somar(encargos: list[dict]) -> list[dict]:
    """Um item por nota de liquidação: a própria nota ou, sem ela, a soma das programações distintas que a citam."""
    por_nl: dict[tuple, dict[str, dict]] = defaultdict(dict)
    for e in encargos:
        if not e["estimativa"]:
            por_nl[(e["ug"], e["nl"])].setdefault(e["doc_siafe"], e)
    out = []
    for (_, nl), docs in sorted(por_nl.items()):
        itens = [docs[nl]] if nl in docs else list(docs.values())
        out.append({**itens[0], "valor": round(sum(i["valor"] for i in itens), 2)})
    return out


def grau(itens: list[dict]) -> str:
    fora_de_parcelamento = sum(i["valor"] for i in itens if not i["parcelamento"])
    total = sum(i["valor"] for i in itens)
    return "forte" if fora_de_parcelamento >= FORTE else "medio" if total >= MEDIO else "fraco"


def notas_com_ob(con, notas: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """(ug, nota) que chegou a ordem bancária. Aqui o «Pagamento Complementar» vale: a guia principal o quita junto. O filtro comum o
    tira para não somar duas OB; nesta conta o valor vem da nota, uma vez só."""
    from compliance_agent.cruzamentos_intel import _OB_PAGA, ENVIO_NAO_SAIU
    nls, out = sorted({n for _, n in notas}), set()
    for i in range(0, len(nls), 500):
        lote = nls[i:i + 500]
        out |= {(str(u), n) for u, n in con.execute(
            f"SELECT DISTINCT ug_emitente, nl FROM ob_orcamentaria_siafe WHERE nl IN ({','.join('?' * len(lote))}) AND {_OB_PAGA} "
            "AND COALESCE(status_envio,'') NOT IN ('Erro no Pagamento', ?)", [*lote, ENVIO_NAO_SAIU])}
    return out & notas


def com_ob(achados: list[dict], pagas: set[tuple[str, str]]) -> None:
    """`encargo_com_ob`: só as notas que chegaram a ordem bancária (nota refeita ou estornada fica fora); sem OB → None."""
    for a in achados:
        pagos = [i["valor"] for i in a["liquidacoes"] if (a["ug"], i["nl"]) in pagas]
        a["encargo_com_ob"] = round(sum(pagos), 2) if pagos else None


def _da_esteira(limite: int | None):
    """(tag, 'doc N', texto) em data/sei_texto."""
    if not TEXTO.is_dir():
        return
    r = subprocess.run(["nice", "-n", "19", "ionice", "-c2", "-n7", "grep", "-rlE", "--include=*.e4.json", GREP, str(TEXTO)],
                       capture_output=True, text=True, check=False)
    arqs = sorted(Path(x) for x in r.stdout.splitlines())
    tags = set(sorted({p.parent.name for p in arqs})[:limite or None])
    for p in (p for p in arqs if p.parent.name in tags):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            yield p.parent.name, p.name, None
            continue
        yield (p.parent.name, str(d.get("doc_id") or p.name), "\n".join(str(g.get("texto") or "") for g in d.get("paginas") or []))


def _do_arquivo(limite: int | None):
    """(tag, 'doc N', texto) em data/sei_arquivo (só documento do manifesto)."""
    for tag, arqs in C.grep_candidatos(GREP, None, limite).items():
        pasta = C.ACERVO / tag
        man = C.manifesto(pasta)
        idx = C.docs_por_arquivo(man) if man else {}
        for a in arqs:
            if a in idx:
                yield tag, C.numero_doc(idx[a]), C.ler(pasta, man, idx[a])


def varrer(limite: int | None = None) -> dict:
    cob = {"docs_com_o_subitem": 0, "docs_ilegiveis": 0, "liquidacao_por_estimativa": 0, "outro_documento_ou_credor": 0,
           "nao_coberto": "encargo pago sem a nota de liquidação nem a programação nos autos; digitalização ilegível"}
    por_processo: dict[str, list[dict]] = defaultdict(list)
    for fonte in (_da_esteira, _do_arquivo):
        for tag, doc, texto in fonte(limite):
            if texto is None:
                cob["docs_ilegiveis"] += 1
                continue
            cob["docs_com_o_subitem"] += 1
            e = encargo(texto)
            if not e:
                cob["outro_documento_ou_credor"] += 1
                continue
            cob["liquidacao_por_estimativa"] += e["estimativa"]
            por_processo[tag].append({**e, "doc": doc})
    achados, contados = [], set()
    for tag, es in sorted(por_processo.items()):
        itens = [i for i in somar(es) if (i["ug"], i["doc_siafe"]) not in contados]
        contados |= {(i["ug"], i["doc_siafe"]) for i in itens}
        if not itens:
            continue
        itens.sort(key=lambda i: -i["valor"])
        total = round(sum(i["valor"] for i in itens), 2)
        achados.append({
            "processo": C.processo(tag), "grau": grau(itens), "ug": itens[0]["ug"], "valor_encargo": total, "n_liquidacoes": len(itens),
            "liquidacoes": [{"nl": i["nl"], "valor": i["valor"], "doc": i["doc"]} for i in itens],
            "parcelamento_ou_decisao": any(i["parcelamento"] for i in itens),
            "prova": f"R$ {C.fmt(total)} de multa e juros: " + " | ".join(
                f"{i['doc']} — {i['nl']}, R$ {C.fmt(i['valor'])}: \"{i['trecho']}\"" for i in itens[:3]),
            "porque": ("encargo por recolher tributo fora do prazo é gasto sem contrapartida; pede apuração de quem deu causa e "
                       "ressarcimento. Inocentes não excluídas: nota entregue tarde pela empresa (que então deve o encargo), glosa em "
                       "discussão, falta de limite financeiro. Pago é `encargo_com_ob`; `valor_pago_ob` inclui o principal"),
            "fonte": "nota de liquidação ou programação de desembolso do SIAFE nos autos (data/sei_texto, data/sei_arquivo)"})
    C.completar_com_ob(achados)
    con = C.con_ro()
    try:
        com_ob(achados, notas_com_ob(con, {(a["ug"], i["nl"]) for a in achados for i in a["liquidacoes"]}))
    finally:
        con.close()
    return C.resultado(ID, len(por_processo), cob, achados, "data/sei_texto + data/sei_arquivo × SIAFE")
