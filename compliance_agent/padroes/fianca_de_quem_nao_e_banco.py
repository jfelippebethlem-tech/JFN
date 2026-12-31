# -*- coding: utf-8 -*-
"""Garantia do contrato em carta de fiança de empresa que não é banco.

ORIGEM (31/12/2026): SEI-030001/038806/2025, Simula RJ. A carta FDEC-2026/000037 (147710063), de R$ 697.213,87, é de uma empresa de
intermediação de negócios, e a cláusula 11.9 do contrato pedia banco autorizado pelo Banco Central. A nota do caso contava como «sem regra
que o pegue»; no acervo há outras, quase todas de «garantidoras» e «afiançadoras» que se obrigam pelos arts. 818 a 839 do Código Civil.

NORMA: Lei 14.133/2021, art. 96, § 1º, III («fiança bancária emitida por banco ou instituição financeira devidamente autorizada a operar no
País pelo Banco Central do Brasil»); Lei 8.666/1993, art. 56, § 1º, III («fiança bancária»).

SINAL: a carta de fiança está nos autos e quem se declara fiador não tem nome de banco nem de sociedade de crédito. GRAU: `forte` quando a
Receita registra atividade fora da divisão 64 (serviços financeiros) para o CNPJ do fiador; `medio` quando o CNPJ dele não está na base local
ou ele se diz autorizado pelo Banco Central: aí o que falta é conferir na relação do BC, que o programa não tem.

MEDIÇÃO (31/12/2026, 41.300 pastas; 92 cartas com fiador lido, 26 sem): 44 achados de 17 fiadores, com o fiador conferido no texto da carta em
todos; nenhum despacho achado recusando a carta. Ficam de fora Itaú, Citibank, BNP Paribas, Deutsche Bank, Santander e as sociedades de crédito.
"""
from __future__ import annotations

import re
import sqlite3

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.sei.cotacoes_acervo import cnpj_valido

ID = "fianca_de_quem_nao_e_banco"
_TITULO = re.compile(r"fian[çc]|garantia|ap[óo]lice|endosso|cau[çc][ãa]o", re.I)
_CARTA = re.compile(r"carta (?:de )?fian[çc]a|fian[çc]a banc[áa]ria", re.I)
_CNPJ = re.compile(r"(\d{2})\.?(\d{3})\.?(\d{3})/?(\d{4})-?(\d{2})(?!\d)")
# pela raiz do CNPJ, porque o nome às vezes fica longe dele: Itaú, Citibank, BNP Paribas, Deutsche, BB, Bradesco, Santander, Caixa, BTG, Safra, ABC
# e a DANK, que assina como «sociedade de crédito direto», tipo autorizado pelo Banco Central (030001/103373/2024, 93007510)
_RAIZ_DE_BANCO = frozenset("60701190 33479023 01522368 62331228 00000000 60746948 90400888 00360305 30306294 58160789 28195667 48430050".split())
_BANCO = re.compile(r"\bbanco\b(?! central)|\bita[úu]\b|bradesco|santander|citibank|\bbnp\b|\bcaixa econ|sociedade de cr[ée]dito|\bscfi\b|cooperativa de cr[ée]dito|"
                    r"\bcfi\b|deutsche bank|\bswift\b|\bbank of\b", re.I)
_ROTULO = re.compile(r"\bfiadora?\s*(?:\(a\))?\s*:?\s+(?!e\b|na\b|por\b|de\b|do\b|se\b)(?=[A-ZÀ-Ü])", re.I)
_DECLARA = re.compile(r"(?:declara(?:-se)?|obriga-se|constituir-se|afirmamos)\b[^.]{0,120}?\bfiador|na qualidade de fiador|"
                      r"declara assumir total responsabilidade", re.I)
_OUTRO = re.compile(r"(?:benefici[áa]ri[oa]|favorecid[oa]|credora?|afian[çc]ad[oa]|tomadora?|contratante|contratad[oa])\b[^;]{0,170}$", re.I)
_INSCRITA = re.compile(r"\b(?:in|e)scrit[ao]\b[^.;:]{0,40}CNPJ[^\d]{0,20}$", re.I)
_VALOR = re.compile(r"R\$\s*\*?\s*(\d{1,3}(?:\.\d{3})+,\d{2})")
_AUTORIZADA = re.compile(r"institui[çc][ãa]o financeira|sisbacen", re.I)


def fiador(texto: str) -> dict | None:
    """{cnpj, nome, diz_ser_banco, valor} de quem assina a carta como fiador; None = não é carta de fiança, ou o fiador não foi lido."""
    t = re.sub(r"\s+", " ", texto or "")
    if not _CARTA.search(t[:4000]):
        return None
    c = _cnpj_do_fiador(t)
    if not c:
        return None
    perto = " ".join(t[max(0, m.start() - 260):m.end() + 40] for m in _CNPJ.finditer(t) if m.groups() == c)      # inclui a assinatura digital
    v = _VALOR.search(t)
    return {"cnpj": "".join(c), "banco": "".join(c[:3]) in _RAIZ_DE_BANCO or bool(_BANCO.search(perto)),
            "diz_ser_banco": bool(_AUTORIZADA.search(perto)), "valor": C.num(v[1]) if v else None}


def _cnpj_do_fiador(t: str) -> tuple | None:
    # 1º «FULANA, CNPJ …, declara assumir … como fiador»; 2º «Fiadora: FULANA, CNPJ …»; 3º o frontispício «A Fulana Bank, inscrita no CNPJ …»
    trechos = [(t[max(0, m.start() - 700):m.start()], -1) for m in _DECLARA.finditer(t)]
    trechos += [(t[m.end():m.end() + 330], 0) for m in _ROTULO.finditer(t)] + [(t[:6000], 0)]
    for n, (tr, qual) in enumerate(trechos, 1):
        cs, fim = [], 0
        for c in _CNPJ.finditer(tr):                     # o rótulo que vale é o que está entre o CNPJ anterior e este
            antes, fim = tr[max(fim, c.start() - 200):c.start()], c.end()
            if cnpj_valido("".join(c.groups())) and not _OUTRO.search(antes) and (n < len(trechos) or _INSCRITA.search(antes)):
                cs.append(c)
        if cs:
            return cs[qual].groups()
    return None


def _atividade(cnpj: str) -> str | None:
    p = C.RAIZ / "data" / "receita_estab.db"
    if not p.exists():
        return None
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        r = con.execute("SELECT cnae_principal FROM estabelecimentos WHERE cnpj = ?", (cnpj,)).fetchone()
    finally:
        con.close()
    return str(r[0]) if r and r[0] else None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    vistos: dict[str, dict] = {}
    cob = {"cartas": 0, "fiador_nao_lido": 0}
    for d in sel:
        texto = C.ler(pasta, man, d, 60_000)
        if not _CARTA.search(texto[:4000]):
            continue
        f = fiador(texto)
        if not f:
            cob["fiador_nao_lido"] += 1
            continue
        cob["cartas"] += 1
        if not f["banco"]:
            v = vistos.setdefault(f["cnpj"], {**f, "docs": []})
            v["docs"].append(C.numero_doc(d))
            v["valor"] = max(v["valor"] or 0, f["valor"] or 0) or None
    out = []
    for f in vistos.values():
        cnae = _atividade(f["cnpj"])
        if cnae and cnae.startswith("64"):
            continue
        out.append({"processo": C.processo(pasta.name), **f, "cnae": cnae})
    return out, cob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TITULO, _do_processo, so, limite)
    C.completar_com_ob(brutos)
    achados = []
    for b in brutos:
        quem = (f"a Receita registra a atividade {b['cnae']}, fora dos serviços financeiros" if b["cnae"] else
                "o cadastro dela não está na base local da Receita")
        achados.append({
            "processo": b["processo"], "grau": "forte" if b["cnae"] else "medio", "valor_pago_ob": b["valor_pago_ob"], "credor": b["credor"],
            "cnpj_fiador": b["cnpj"], "valor_garantia": b["valor"], "fato": " ".join([b["cnpj"], *b["docs"]]),
            "prova": f"carta de fiança ({', '.join(b['docs'][:4])}) emitida pelo CNPJ {b['cnpj']}"
                     + (f", garantia de R$ {C.fmt(b['valor'])}" if b["valor"] else "") + f": {quem}"
                     + (". A carta diz que o fiador é instituição financeira: conferir na relação do Banco Central" if b["diz_ser_banco"] else ""),
            "porque": ("a lei só aceita fiança de banco ou instituição autorizada pelo Banco Central; se quem afiança não é, o contrato corre sem "
                       "garantia e o Estado não tem de quem cobrar. Não prova dano nem má-fé da contratada. Inocentes não excluídas: o órgão "
                       "recusou a carta e pediu outra; a emissora tem autorização que o cadastro da Receita não mostra. Requerer a consulta ao "
                       "Banco Central e o despacho que aceitou a garantia"),
            "fonte": "carta de fiança nos autos (SEI) × cadastro da Receita × OB do SIAFE"})
    return C.resultado(ID, cob.get("cartas", 0), cob, achados, "data/sei_arquivo × Receita × SIAFE")
