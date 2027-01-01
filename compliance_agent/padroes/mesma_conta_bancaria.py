# -*- coding: utf-8 -*-
"""Duas empresas diferentes pagas na MESMA conta bancária.

ORIGEM: consultas dos usuários do FlexVision (`Domicílio Bancário Destino`, 27/12/2026) e pedido nº 45 do dono. A conta está
impressa na Ordem Bancária juntada ao SEI; a base de OB não a traz.

SINAL: o mesmo banco, agência e conta como destino de dois ou três CNPJ de raízes diferentes, em OB orçamentária. A conta
tem um titular só: ou as empresas são ligadas, ou uma recebeu na conta da outra. Também conta a OB
que imprime, ao lado da conta, CNPJ de outra empresa. Grau `medio` nesse caso e quando as duas foram pagas no mesmo processo;
`fraco` no resto. Nunca `forte`: o primeiro caso real (SEI-150001/004088/2025) era empenho no nome do credor errado.
FORA (por código): Programação de Desembolso (não é pagamento, e a refeita por credor errado dava falso), matriz e filial, órgão público, retenção, boleto (CODBARRAS), pessoa física, conta que também é destino de
unidade gestora e conta de quatro empresas ou mais (depósito judicial, instituição de pagamento, operadora).
Inocentes que o código não exclui: cessão de crédito, sucessão ou incorporação, consórcio pago na conta da líder e conta
digitada errada com devolução posterior, credor errado no empenho. Indício para requerer a ficha cadastral da conta, não acusação.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from compliance_agent.padroes import _pagamento_comum as C

ID = "mesma_conta_bancaria"
GREP = r"domic.{1,2}lio banc.{1,2}rio destino"
NOMES = ["ordem", "ob", "anexo"]
MAX_EMPRESAS = 3                # acima disto é conta coletora

_TIPO = re.compile(r"Ordem\s+Banc[áa]ria\s+Or[çc]ament[áa]ria", re.I)
_DESTINO = re.compile(r"Favorecido\s*\n\s*Domic[íi]lio\s+Banc[áa]rio\s+Destino\s*\n\s*(\d{6}|\d{14})\s*-\s*([^\n]{2,120})\n([^\n]{8,120})", re.I)
_CREDOR = re.compile(r"(?:Credor|Favorecido)\s*\n\s*(\d{6}|\d{11}|\d{14})\s*-\s*([^\n]{2,120})", re.I)
_SO_DESTINO = re.compile(r"Domic[íi]lio\s+Banc[áa]rio\s+Destino\s*\n([^\n]{8,120})", re.I)
_CONTA = re.compile(r"^\s*(\d{3})\s*-\s*(\d{1,5})\s*-\s*(\d{4,20})(?!\w)")
_TITULAR = re.compile(r"\((\d{14})\)")
_NUMERO = re.compile(r"\b(20\d{2}OB\d{5})\b")


def ler(texto: str) -> dict | None:
    """Favorecido (CNPJ ou unidade gestora) e conta de destino de uma OB orçamentária."""
    texto = texto or ""
    if m := _DESTINO.search(texto):
        documento, nome, linha, antes = m[1], m[2], m[3], m.start()
    else:                                       # layout de 2026: o credor fica no detalhamento, longe da conta
        credores, d = {x[0]: x[1] for x in _CREDOR.findall(texto)}, _SO_DESTINO.search(texto)
        if len(credores) != 1 or not d:
            return None
        (documento, nome), linha, antes = next(iter(credores.items())), d[1], d.start()
    if len(documento) == 11 or not _TIPO.search(texto[:antes]):
        return None
    c = _CONTA.match(re.sub(r"(?<=\d) (?=\d)", "", linha))      # o SIAFE às vezes espaça letra por letra
    if not c or not (conta := c[3].lstrip("0")) or len(conta) < 4:
        return None
    n = _NUMERO.search(texto)
    return {"documento": documento, "nome": re.sub(r"\s+", " ", nome).strip(), "conta": (c[1], c[2].lstrip("0"), conta),
            "titular": t[1] if (t := _TITULAR.search(linha)) else None,
            "numero": n[1] if n else None}


def mascarar(conta: tuple[str, str, str]) -> str:
    return f"banco {conta[0]}, agência {conta[1]}, conta final {conta[2][-3:]}"


def cruzar(pagamentos: list[dict], publico) -> list[dict]:
    """[{conta, empresas: {raiz: [pagamentos]}}]. `publico(documento)` diz se o favorecido é órgão."""
    por_conta = defaultdict(lambda: defaultdict(list))
    for p in pagamentos:
        por_conta[p["conta"]][p["documento"][:8]].append(p)
    return [{"conta": conta, "empresas": dict(emp)} for conta, emp in por_conta.items()
            if 2 <= len(emp) <= MAX_EMPRESAS
            and not any(len(ps[0]["documento"]) == 6 or publico(ps[0]["documento"]) for ps in emp.values())]


def conta_de_outro(pagamentos: list[dict], publico) -> list[dict]:
    """OB em que o CNPJ impresso ao lado da conta é de empresa diferente do credor."""
    return [p for p in pagamentos if len(p["documento"]) == 14 and p["titular"] and p["titular"][:8] != p["documento"][:8]
            and not publico(p["documento"]) and not publico(p["titular"])]


def _publico():
    est = sqlite3.connect(f"file:{C.RAIZ / 'data' / 'receita_estab.db'}?mode=ro", uri=True, timeout=30)

    def publico(documento: str) -> bool:
        r = est.execute("SELECT natureza_cod FROM empresas WHERE cnpj_basico = ?", (documento[:8],)).fetchone()
        return bool(r and str(r[0] or "").startswith("1"))
    return publico


def varrer(limite: int | None = None) -> dict:
    cob = {"docs_com_domicilio": 0, "docs_ilegiveis": 0, "pagamentos_lidos": 0,
           "nao_coberto": "OB lida por OCR com número trocado, com mais de um credor, ou não juntada aos autos"}
    lidos, tags = [], set()
    for tag, arqs in C.grep_candidatos(GREP, None, limite, nomes=NOMES).items():
        pasta = C.ACERVO / tag
        man = C.manifesto(pasta)
        idx = C.docs_por_arquivo(man) if man else {}
        for a in arqs:
            if a not in idx:
                continue
            cob["docs_com_domicilio"] += 1
            tags.add(tag)
            if not (texto := C.ler(pasta, man, idx[a], teto=6000)):
                cob["docs_ilegiveis"] += 1
            elif p := ler(texto):
                cob["pagamentos_lidos"] += 1
                lidos.append({**p, "tag": tag, "doc": C.numero_doc(idx[a])})
    cob["com_titular_impresso"] = sum(bool(p["titular"]) for p in lidos)
    publico, achados, vistos = _publico(), [], set()
    for p in conta_de_outro(lidos, publico):
        if (p["tag"], p["conta"], p["documento"]) in vistos:
            continue
        vistos.add((p["tag"], p["conta"], p["documento"]))
        nome = C.mascarar_cpf(p["nome"])
        achados.append({
            "processo": C.processo(p["tag"]), "grau": "medio", "conta": mascarar(p["conta"]), "outro_processo": None,
            "empresas": [p["documento"], p["titular"]],
            "prova": f"{p['numero'] or 'OB'} a {nome} ({C.processo(p['tag'])}, {p['doc']}): conta do CNPJ {p['titular']}",
            "porque": (f"A Ordem Bancária paga {nome} ({p['documento']}) em conta que ela mesma diz ser do CNPJ {p['titular']} "
                       f"({mascarar(p['conta'])}). Inocentes não excluídas: credor errado no empenho, cessão de crédito, sucessão e "
                       "consórcio pago na conta da líder. Requerer o ato que autorizou o pagamento nessa conta"),
            "fonte": "Ordem Bancária juntada ao SEI (data/sei_arquivo)"})
    for g in cruzar(lidos, publico):
        emp = sorted(g["empresas"].values(), key=lambda ps: (len(ps), ps[0]["documento"]))
        menor, outras = emp[0], emp[1:]
        processos = [{p["tag"] for p in ps} for ps in emp]
        junto = any(a & b for i, a in enumerate(processos) for b in processos[:i])
        nomes = " e ".join(f"{C.mascarar_cpf(ps[0]['nome'])} ({ps[0]['documento']})" for ps in emp)
        for tag in sorted({p["tag"] for p in menor}):        # o processo da empresa menos comum naquela conta
            if (tag, g["conta"], menor[0]["documento"]) in vistos:
                continue
            p = next(x for x in menor if x["tag"] == tag)
            achados.append({
                "processo": C.processo(tag), "grau": "medio" if junto else "fraco", "conta": mascarar(g["conta"]),
                "outro_processo": C.processo(outras[0][0]["tag"]), "empresas": [ps[0]["documento"] for ps in emp],
                "prova": " | ".join(f"{x['numero'] or 'OB'} a {C.mascarar_cpf(x['nome'])} ({C.processo(x['tag'])}, {x['doc']})"
                                    for x in (p, *(ps[0] for ps in outras))),
                "porque": (f"{nomes} receberam na mesma conta ({mascarar(g['conta'])}). Conta bancária tem um titular: ou as "
                           "empresas são ligadas, ou uma recebeu na conta da outra. Inocentes não excluídas: cessão de crédito, "
                           "sucessão, consórcio pago na conta da líder e conta digitada errada. Requerer a ficha cadastral da conta "
                           "e o ato que autorizou o pagamento nela"),
                "fonte": "Ordem Bancária juntada ao SEI (data/sei_arquivo)"})
    C.completar_com_ob(achados)
    return C.resultado(ID, len(tags), cob, achados, "data/sei_arquivo × Receita × SIAFE")
