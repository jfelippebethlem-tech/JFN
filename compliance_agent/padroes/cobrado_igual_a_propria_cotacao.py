# -*- coding: utf-8 -*-
"""A empresa paga é referência do próprio preço — e o cobrado é a própria cotação dela.

ORIGEM (leitura de 26/12/2026, vault casos/tac-fserj-propria-empresa-baliza-o-preco.md): termos de ajuste de contas da
Fundação Saúde. Em 128 de 398 planilhas comparativas a empresa indenizada está entre as três referências. Em 17 delas o
unitário cobrado é igual, no centavo, a uma das cotações (Mais Clean, SEI-080002/021371/2026, planilha 140826708), e o
setor de preços respondeu ao jurídico que eram «valores distintos» (141552265).

SINAL, processo a processo, na planilha com «PESQUISA DE PREÇOS … CNPJ» por coluna e o CNPJ do credor da OB entre elas:
  · forte = 3 ou mais postos, todos com o cobrado igual a uma cotação, e peça que afirma «valores distintos»;
  · medio = 3 ou mais postos e ao menos metade igual;
  · fraco = a empresa está entre as referências, com valor diferente (ou poucas linhas para comparar).
A planilha não liga o nome à coluna: a igualdade é com UMA das cotações, e a prova diz isso.

INOCENTES NÃO EXCLUÍDAS: preço de contrato anterior usado como referência legítima; frase padrão copiada sem má-fé;
cobrado abaixo das demais cotações. Não prova sobrepreço: prova que a comparação não mede nada.
Norma: Lei 14.133/2021 art. 23; Decreto estadual 48.816/2023 arts. 28 a 30.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "cobrado_igual_a_propria_cotacao"
MIN_LINHAS = 3
MIN_UNITARIO = 800.0      # posto de trabalho; insumo barato coincide por acaso
TOL = 0.006

_TIT_PLANILHA = re.compile(r"planilha|mapa|custo", re.I)
_TIT_FALA = re.compile(r"despacho|relat[oó]rio|rapp|parecer", re.I)
_TIT = re.compile(_TIT_PLANILHA.pattern + "|" + _TIT_FALA.pattern, re.I)
_REF = re.compile(r"PESQUISA DE PRE[ÇC]OS?.{0,170}?CNPJ:? ?([\d. ]{10,13}/ ?\d{4}- ?\d\d)", re.I)
_DISTINTOS = re.compile(r"embora[^.]{0,220}?(?:mesma empresa|empresa)[^.]{0,260}?valores (?:considerados )?(?:s[ãa]o )?distintos", re.I)
_N = r"(?:\d{1,3}(?:[.,]\d{3})+[.,]\d{2}|\d+[.,]\d{1,}|\d{3,}(?=\s*\|))"
_LINHA = re.compile(r"(?<![\d.,])(\d{1,4})(?:\.0)?[\s|]+(?:R\$ ?)?(" + _N + r")(?: ?R\$)?[\s|]+(?:R\$ ?)?(" + _N + ")")
_PALAVRA = re.compile(r"[A-Za-zÀ-ú]{4,}")


def _num(s: str) -> float:
    """«7.392,60», «7,392.60» e «7392.6»."""
    return C.num(s) if re.search(r",\d{2}$", s) else float(s.replace(",", ""))


def _plano(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "")


def linhas(texto: str) -> tuple[int, int]:
    """(postos comparáveis, postos em que o unitário cobrado é igual a uma das cotações da mesma linha)."""
    t, total, iguais = _plano(texto), 0, 0
    for m in _LINHA.finditer(t):
        qtd, unit, mensal = int(m[1]), _num(m[2]), _num(m[3])
        if qtd < 1 or unit < MIN_UNITARIO or abs(qtd * unit - mensal) > 1.01:
            continue
        resto = _PALAVRA.split(t[m.end():m.end() + 330].replace("R$", " "))[0]
        cotacoes = [_num(x) for x in re.findall(_N, resto)][:8]
        if len(cotacoes) < 4:
            continue
        total += 1
        iguais += any(abs(x - unit) < TOL for x in cotacoes)
    return total, iguais


def referencias(texto: str) -> set[str]:
    """Raízes de CNPJ das colunas de referência."""
    return {re.sub(r"\D", "", m[1])[:8] for m in _REF.finditer(_plano(texto))}


def declara_distintos(texto: str) -> bool:
    return bool(_DISTINTOS.search(_plano(texto)))


def graduar(total: int, iguais: int, declarou: bool) -> str:
    if total < MIN_LINHAS or iguais * 2 < total:
        return "fraco"
    return "forte" if declarou and iguais == total else "medio"


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    melhor = None
    for d in sel:
        if not _TIT_PLANILHA.search(str(d.get("titulo") or "")):
            continue
        t = C.ler(pasta, man, d)
        refs = referencias(t)
        if refs:
            total, iguais = linhas(t)
            if melhor is None or total > melhor["total"]:
                melhor = {"doc": C.numero_doc(d), "refs": sorted(refs), "total": total, "iguais": iguais}
    if melhor is None:
        return [], {}
    fala = next((C.numero_doc(d) for d in sel if _TIT_FALA.search(str(d.get("titulo") or ""))
                 and declara_distintos(C.ler(pasta, man, d))), None)
    return [{"processo": C.processo(pasta.name), **melhor, "fala": fala}], {"planilhas_com_referencia": 1}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos])
    finally:
        con.close()
    achados, cob["sem_ob"] = [], 0
    for b in brutos:
        ob = obs.get(b["processo"], [])
        cob["sem_ob"] += not ob
        credor = {re.sub(r"\D", "", str(o.get("credor") or ""))[:8] for o in ob
                  if len(re.sub(r"\D", "", str(o.get("credor") or ""))) == 14}
        if not credor & set(b["refs"]):
            continue
        grau = graduar(b["total"], b["iguais"], bool(b["fala"]))
        fala = f"; a peça {b['fala']} afirma que são «valores distintos»" if b["fala"] else ""
        achados.append({
            "processo": b["processo"], "grau": grau, "valor_pago_ob": C.pago(ob), "credor": C.credores(ob),
            "prova": (f"planilha {b['doc']}: a empresa paga está entre as referências de preço; cobrado igual, "
                      f"no centavo, a uma das cotações em {b['iguais']} de {b['total']} postos{fala}"),
            "postos": b["total"], "postos_iguais": b["iguais"],
            "porque": ("comparar a empresa com ela mesma não mede preço de mercado; não prova sobrepreço. Inocentes não excluídas: "
                       "referência tirada de contrato anterior dela, frase padrão copiada. Requerer a pesquisa de origem, as "
                       "propostas assinadas e nova comparação sem a prestadora"),
            "fonte": "planilha comparativa de custos e despacho do setor de preços (SEI) × OB do SIAFE"})
    return C.resultado(ID, len(brutos), cob, achados, "data/sei_arquivo × SIAFE")
