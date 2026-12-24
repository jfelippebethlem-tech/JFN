# -*- coding: utf-8 -*-
"""Diretor de unidade da Fundação Saúde que é SÓCIO da empresa paga sem contrato (TAC), com a unidade e as datas conferidas.

O que a folha sozinha não diz: qual unidade a pessoa dirige e desde quando. Isso está na portaria (DOERJ: NOMEIA/EXONERA …
«com lotação na UPA …»); a unidade que a empresa atende está no extrato do TAC (DOERJ); a sociedade, na Receita. Só entra quem era
diretor e sócio AO MESMO TEMPO e tem os seis dígitos do CPF da Receita iguais aos da folha do Estado (nome sozinho não basta).
Lei 14.133/2021, art. 9º, § 1º: agente público do contratante não participa, nem indiretamente, da execução. Indício, não acusação:
sociedades de médicos têm dezenas de sócios, e ser sócio pode ser só a forma de receber o plantão."""
from __future__ import annotations

import re
import sqlite3
import unicodedata

from compliance_agent.identidade_pessoa import normalizar_nome

FONTE = "gesperj_estado"
_RX_ATO = re.compile(r"\b(NOMEI?A|EXONERA)R?\s*(?:,?\s*(?:a pedido|de of[ií]cio)\s*,?)?\s*(?:[-–]\s+)?([A-ZÀ-Ú' ]{8,70}?)\s*,.{0,260}?cargo de livre provimento de ([^,]{4,60}?),?\s*com lota[cç][aã]o "
                     r"n[oa]s?\s+(.{5,140}?),\s*da Funda", re.S | re.I)
_GENERICO = re.compile(r"\b(?:UNIDADE DE PRONTO ATENDIMENTO|PRONTO ATENDIMENTO|UPA|24 ?H?|HOSPITAL ESTADUAL|HOSPITAL|ESTADUAL)\b")


def _sem_acento(s: str) -> str:
    """Como `normalizar_nome`, mas mantém os algarismos («UPA 24H» não pode virar «UPA H» colado ao nome da unidade)."""
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", unicodedata.normalize("NFKD", (s or "").upper()).encode("ascii", "ignore").decode()).split())


def _limpo(t: str) -> str:
    return re.sub(r"(\w)-\s+(\w)", r"\1\2", " ".join((t or "").split()))      # o DOERJ quebra palavra no fim da linha


def nucleo(unidade: str) -> str:
    """O nome próprio da unidade: «UPA 24H Campos dos Goytacazes» → «CAMPOS DOS GOYTACAZES»."""
    return " ".join(_GENERICO.sub(" ", _sem_acento(unidade)).split())


def atende(objeto: str, unidade: str) -> bool:
    n = nucleo(unidade)
    return len(n) > 3 and bool(re.search(rf"\b{re.escape(n)}\b", _sem_acento(objeto)))


def mandatos(textos) -> dict[str, list[dict]]:
    """`textos` = (AAAA-MM-DD, texto do DOERJ). Nome → períodos de direção: {unidade, cargo, de, ate}; ponta sem ato publicado = None."""
    atos: dict[tuple[str, str], list] = {}
    # 24/12/2026: dois «diretores na escala» eram falsos: «EXONERA, a pedido, NOME» não era lido e a exoneração chamava a
    # unidade pelo nome comprido («… do Complexo Penitenciário de Bangu»); o cargo ficava aberto para sempre
    for dia, tx in textos:
        for m in _RX_ATO.finditer(_limpo(tx)):
            cargo = normalizar_nome(m[3])
            if "DIRETOR" in cargo and nucleo(m[4]):
                atos.setdefault((normalizar_nome(m[2]), nucleo(m[4])), []).append((dia, m[1][0].upper(), cargo, " ".join(m[4].split())))
    for (nome, uni), lista in atos.items():
        if all(a[1] == "E" for a in lista):                  # exoneração sem nomeação: é da unidade de nome contido no dela?
            par = next((k for k in atos if k[0] == nome and k[1] != uni and (k[1] in uni or uni in k[1])
                        and any(a[1] == "N" for a in atos[k])), None)
            if par:
                atos[par] = atos[par] + lista
                atos[(nome, uni)] = []
    out: dict[str, list[dict]] = {}
    for (nome, _), lista in atos.items():
        aberto = None
        for dia, tipo, cargo, uni in sorted(set(lista)):
            if tipo == "N":
                aberto = {"unidade": uni, "cargo": cargo, "de": dia, "ate": None}
                out.setdefault(nome, []).append(aberto)
            elif aberto and not aberto["ate"]:
                aberto["ate"] = dia
            elif not aberto:
                out.setdefault(nome, []).append({"unidade": uni, "cargo": cargo, "de": None, "ate": dia})
    return out


def diretores(fonte: sqlite3.Connection) -> dict[str, list[dict]]:
    return mandatos(fonte.execute(
        "SELECT p.data_publicacao, p.texto FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid WHERE fts_doerj MATCH ?",
        ('"livre provimento" AND ("NOMEIA" OR "NOMEAR" OR "EXONERA" OR "EXONERAR")',)))


def diretor_na_escala(fonte: sqlite3.Connection, horarios: list[tuple]) -> list[dict]:
    """`horarios` = (processo, cnpj_raiz, empresa, de, pago, doc_id, nome, vezes). Quem dirigia unidade no mês e tem hora de entrada e
    saída nos papéis da contratada. O papel só traz o nome: `folha` diz se a folha do Estado tem a pessoa como diretora naquele mês."""
    dirige = {n: m for n, m in diretores(fonte).items() if len(n.split()) >= 3}
    objeto = {str(p).replace("SEI-", ""): o or "" for p, o in fonte.execute("SELECT processo, objeto FROM doerj_tac WHERE processo IS NOT NULL")}
    ach: dict[tuple, dict] = {}
    for proc, raiz, empresa, de, pago, doc, nome, vezes in horarios:
        if not de:
            continue
        for n, ms in dirige.items():
            if f" {n} " not in f" {nome} ":
                continue
            m = next((m for m in ms if (m["de"] or "0") <= de + "-16" <= (m["ate"] or "9")), None)
            if not m:
                continue
            x = ach.setdefault((n, raiz), {"nome": n, "cnpj_raiz": raiz, "empresa": empresa, "cargo": m["cargo"], "unidade": m["unidade"],
                                           "cargo_de": m["de"], "cargo_ate": m["ate"], "processos": {}})
            y = x["processos"].setdefault(proc, {"processo": proc, "de": de, "pago": float(pago or 0), "doc_id": doc, "plantoes": 0,
                                                 "mesma_unidade": atende(objeto.get(proc, ""), m["unidade"])})
            if vezes > y["plantoes"]:                    # escala e cartão repetem o mesmo plantão: vale o papel que mais mostra, sem somar
                y |= {"plantoes": vezes, "doc_id": doc}
    for x in ach.values():
        x["processos"] = sorted(x["processos"].values(), key=lambda y: y["de"])
        meses = {y["de"] for y in x["processos"]}
        x["folha"] = sorted(meses & {c for (c,) in fonte.execute(
            "SELECT DISTINCT competencia FROM registros_folha WHERE nome = ? AND fonte = ? AND cargo LIKE '%DIRETOR%'", (x["nome"], FONTE))})
        x["processos"] = [y for y in x["processos"] if y["de"] in x["folha"]]       # sem a folha do mês, é só um nome igual
        x["socio"] = bool(fonte.execute("SELECT 1 FROM socios_receita WHERE cnpj_basico = ? AND nome_socio = ?", (x["cnpj_raiz"], x["nome"])).fetchone())
        x["mesma_unidade"] = any(y["mesma_unidade"] for y in x["processos"])
        x["plantoes"] = sum(y["plantoes"] for y in x["processos"])
        x["pago"] = round(sum(y["pago"] for y in x["processos"]), 2)
    return sorted((x for x in ach.values() if x["processos"]), key=lambda x: (not x["mesma_unidade"], -x["plantoes"], x["nome"]))


def diretor_socio(fonte: sqlite3.Connection, alvos: list[tuple]) -> list[dict]:
    """`alvos` = (processo, cnpj_raiz, empresa, de, ate, pago), com `de` AAAA-MM. Um item por pessoa, empresa e mandato."""
    dirige = diretores(fonte)
    objeto = {str(p).replace("SEI-", ""): o or "" for p, o in fonte.execute("SELECT processo, objeto FROM doerj_tac WHERE processo IS NOT NULL")}
    por: dict[str, list[tuple]] = {}
    for a in alvos:
        por.setdefault(a[1], []).append(a)
    itens = []
    for raiz, tacs in por.items():
        socios = fonte.execute("SELECT nome_socio, doc_socio, data_entrada, qualificacao_txt FROM socios_receita WHERE cnpj_basico = ?", (raiz,)).fetchall()
        for nome, doc, entrada, qual in socios:
            for m in dirige.get(normalizar_nome(nome), []):
                socio_de = f"{entrada[:4]}-{entrada[4:6]}-{entrada[6:8]}" if entrada and len(entrada) == 8 else None
                if not socio_de or (m["ate"] and socio_de >= m["ate"]):       # virou sócio depois de sair: não é ao mesmo tempo
                    continue
                folha = [c for c, d6 in fonte.execute(
                    "SELECT competencia, substr(cpf, 3, 6) FROM registros_folha WHERE nome = ? AND fonte = ? AND cargo LIKE '%DIRETOR%'",
                    (nome, FONTE)) if d6 == (doc or "")[3:9]]
                if not folha:                                                  # só o nome: não entra
                    continue
                ini = max(socio_de, m["de"] or socio_de)
                fim = m["ate"] or max(folha) + "-31"             # sem exoneração publicada: até o último mês visto na folha
                # mês só conta com ao menos metade dos dias no cargo e na sociedade: quem saiu no dia 5 não responde pelo mês
                serv = [t for t in tacs if t[3] and ini <= t[3] + "-16" <= fim]
                na = [t for t in serv if atende(objeto.get(t[0], ""), m["unidade"])]
                itens.append({"nome": nome, "cnpj_raiz": raiz, "empresa": tacs[0][2], "cargo": m["cargo"], "unidade": m["unidade"],
                              "cargo_de": m["de"], "cargo_ate": m["ate"], "folha_ate": max(folha), "socio_de": socio_de,
                              "qualificacao": qual, "socios": len(socios), "mesmo_dia": sum(s[2] == entrada for s in socios),
                              "mesma_unidade": bool(na), "sem_extrato": sum(not objeto.get(t[0]) for t in serv),      # sem extrato não se sabe a unidade: não é «outra»
                              "outros_meses": sorted({t[3] for t in tacs if t[3] and t not in serv and atende(objeto.get(t[0], ""), m["unidade"])}),
                              "pago": round(sum(float(t[5] or 0) for t in (na or serv)), 2),
                              "processos": [{"processo": t[0], "de": t[3], "pago": float(t[5] or 0)} for t in sorted(na or serv, key=lambda t: t[3])]})
    return sorted(itens, key=lambda x: (not x["mesma_unidade"], not x["outros_meses"], -x["pago"], x["nome"]))
