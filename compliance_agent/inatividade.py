# -*- coding: utf-8 -*-
"""O servidor da folha está aposentado? Prova no Diário Oficial (24/12/2026).

A folha do Executivo (GESPERJ) publica o aposentado com o mesmo vínculo «EFETIVO» de quem está na ativa. Caso de origem:
engenheiro do DER, sócio de construtora paga pelo DER em R$ 7,0 milhões, saiu como impedimento crítico; o Diário de
10/02/2022 o traz na lista de inativos do Rioprevidência, antes do primeiro contrato. Aposentado não é agente do órgão.

Três provas, pela matrícula (ID funcional), que não tem homônimo:
  • lista do Rioprevidência («segurado inativo ou pensionista», NOME(ID)). Não vale para quem também recebe PENSÃO: ali o
    nome pode estar como pensionista;
  • ato que aposenta ou fixa os proventos do próprio servidor;
  • vaga aberta «conforme APOSENTADORIA» dele.
Quem tem dois vínculos pode se aposentar de um só: o ato vale para o vínculo que ele cita («/1», «vínculo 02»); sem citar, só
prova quando a folha tem um único vínculo efetivo com aquela matrícula.
Militar não traz ID no ato: vale o posto seguido de «PM RR» ou «PM REF» colado ao NOME, ou o NOME em «proventos de», em «TRANSFERE para a Reserva Remunerada» ou em «REFORMA os
militares», só para vínculo de PM ou BM; o posto e a corporação ao lado têm de ser os dele (homônimo é comum).
Sem prova = None, que é «não sei», nunca «está na ativa»: o Diário coletado não cobre tudo.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter

from compliance_agent.identidade_pessoa import normalizar_nome

VINCULOS = ("EFETIVO", "CONCURSO PUBLICO")        # só quem a folha dá como efetivo; comissionado aposentado está na ativa
_SEP = r"[\s.\-–/]*"
_ANTES = re.compile(r"(?:\bAPOSENTA(?:R|DO|DA)?\b[ ,]|(?i:proventos (?:mensais )?de inatividade d)|(?i:servidor(?:\(?a\)?)? inativ)|"
                    r"(?i:aposentadoria d[oae]+ (?:servidor|[A-Z]{3})))(?:(?!PROCESSO N|\bAPOSENTA).){0,220}$")
_VINC = re.compile(r"^(?:\s*/\s*0?(\d)(?!\d)|,? v[íi]nculo 0?(\d)(?!\d))")
_DEPOIS = re.compile(r"^[^;]{0,90}?(?:FIXADOS,? (?:com validade[^,]{0,40}, )?os proventos|conforme APOSENTADORIA)")


_INATIVA = re.compile(r"TRANSFER(?:E|IR),? PARA [AE]? ?RESERVA|\bREFORMA(?:R)? (?:OS|O|A|EX)\b|RESERVA REMUNERADA PARA (?:A )?DE REFORMADO|"
                      r"\bPROVENTOS D[EOA]S?\b")
_POSTO = {"CORONEL": "(?<!TENENTE )CORONEL|(?<!TEN )CEL", "TENENTE CORONEL": "TENENTE CORONEL|TEN CEL", "MAJOR": "MAJOR|MAJ",
          "CAPITAO": "CAPITAO|CAP", "TENENTE": "(?<!SUB )TENENTE(?! CORONEL)|TEN(?! CEL)", "SUBTENENTE": "SUBTENENTE|SUBTEN|SUB TENENTE",
          "SARGENTO": "SARGENTO|SGT", "CABO": "CABO|CB", "SOLDADO": "SOLDADO|SD"}
_OUTRO_ATO = re.compile(r"\b(?:NOMEIA|DESIGNA|EXONERA|PROMOVE|DISPENSA|CONCEDE|CONCEDO|AUTORIZO|AGREGA|REVERTE|CESSA|LICITA|INDEFIRO|"
                        r"SECRETARIA DE ESTADO|DESPACHOS? D[OAE]|TORNA SEM EFEITO)\b")


def _militar_inativo(texto: str, alvo: str, posto: str, corpo: str) -> bool:
    """O último ato aberto antes do nome é o que leva à reserva ou à reforma?"""
    t = normalizar_nome(texto)
    sigla = rf"(?:{_POSTO.get(posto, posto)}) {corpo} (?:RR|REF)"     # «SUBTEN PM RR»: reserva remunerada; «REF»: reformado
    if re.search(rf"\b{re.escape(alvo)} {sigla}\b|\b{sigla} (?:RG )?{re.escape(alvo)}\b", t):
        return True
    for m in re.finditer(rf"\b{re.escape(alvo)}\b", t):
        antes = t[:m.start()]
        atos = list(_INATIVA.finditer(antes))
        if not atos or _OUTRO_ATO.search(antes, atos[-1].end()):
            continue
        perto = t[max(0, m.start() - 45):m.end() + 45]
        corpos = set(re.findall(r"\b[PB]M\b", perto))
        if re.search(rf"\b(?:{_POSTO.get(posto, posto)})\b", perto) and (not corpos or corpo in corpos):
            return True
    return False


def _junta(texto: str) -> str:
    t = re.sub(r"-[ \t]*\n\s*", "", texto or "")
    m = " ".join(t.split())      # página de Diário tem ~120 mil letras: `split` sai bem mais barato que `\s+` por regex
    return f"{' ' * t[0].isspace()}{m}{' ' * t[-1].isspace()}" if m else " " * bool(t)


def _id(matricula: str | None) -> str:
    """`28354451-1` (ID funcional + vínculo) → `28354451`."""
    d = re.sub(r"\D", "", str(matricula or "").partition("-")[0])
    return d if 6 <= len(d) <= 9 else ""


def _consulta_id(d: str) -> str:
    corpo, dv = d[:-1], d[-1]
    milhar = f"{int(corpo):,}".replace(",", " ")
    return " OR ".join(f'"{x}"' for x in dict.fromkeys((d, f"{corpo} {dv}", f"{milhar} {dv}")))


def _paginas(con: sqlite3.Connection, consulta: str):
    # o texto só depois da ordem: ordenar levando 80 páginas inteiras custava mais que achar o nome, e a 1ª prova encerra a busca
    for rowid, data in con.execute(
            "SELECT p.id, p.data_publicacao FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid "
            "WHERE fts_doerj MATCH ? ORDER BY p.data_publicacao LIMIT 80", (consulta,)).fetchall():
        texto = con.execute("SELECT texto FROM publicacoes_doerj WHERE id = ?", (rowid,)).fetchone()[0]
        yield str(data or "")[:10], _junta(texto)


_CACHE: dict[tuple, tuple[set[str], set[str]]] = {}


def _vinculos(con: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """(matrículas com mais de um vínculo efetivo, matrículas que recebem pensão) — uma leitura por versão da folha."""
    arquivo = con.execute("PRAGMA database_list").fetchone()[2]
    chave = (arquivo, con.execute("SELECT max(rowid) FROM registros_folha").fetchone()[0])
    if not arquivo or chave not in _CACHE:       # base em memória (teste) não tem nome: lê sempre
        efetivos: Counter = Counter()
        pensao: set[str] = set()
        for mat, v in con.execute("SELECT DISTINCT matricula, vinculo FROM registros_folha WHERE vinculo IN "
                                  "('EFETIVO','CONCURSO PUBLICO') OR vinculo LIKE 'PENS%' OR vinculo LIKE 'BENEF%'"):
            d = _id(mat)
            if v in VINCULOS:
                efetivos[d] += 1
            else:
                pensao.add(d)
        _CACHE.clear()
        _CACHE[chave] = ({d for d, n in efetivos.items() if n > 1}, pensao)
    return _CACHE[chave]


def aposentado_desde(con: sqlite3.Connection, matricula: str | None, nome: str | None = None,
                     cargo: str | None = None, vinculo: str | None = None) -> dict | None:
    """{desde: AAAA-MM-DD da 1ª publicação que o dá como inativo, prova: texto curto} ou None (sem prova)."""
    if (vinculo or "").strip().upper() not in VINCULOS:
        return None
    d = _id(matricula)
    try:
        if d:
            v_folha = str(matricula).partition("-")[2].lstrip("0")
            rx = re.compile(r"(?<!\d)" + _SEP.join(d) + r"(?!\d)")
            for data, t in _paginas(con, _consulta_id(d)):
                lista = "segurado inativo ou pensionista" in t
                for m in rx.finditer(t):
                    ato = _ANTES.search(t[max(0, m.start() - 260):m.start()]) or _DEPOIS.search(t[m.end():m.end() + 140])
                    na_lista = lista and t[m.start() - 1:m.start()] == "(" and t[m.end():m.end() + 1] == ")"
                    if not (ato or na_lista):
                        continue
                    citado = _VINC.match(t[m.end():m.end() + 20])
                    if citado and v_folha and (citado[1] or citado[2]) != v_folha:
                        continue
                    if not citado and d in _vinculos(con)[0]:
                        continue
                    if ato:
                        return {"desde": data, "prova": f"ato de aposentadoria no DOERJ de {data}"}
                    if d not in _vinculos(con)[1]:
                        return {"desde": data, "prova": f"lista de inativos do Rioprevidência no DOERJ de {data}"}
        if nome and re.search(r"\b[PB]M\b", cargo or ""):
            alvo = normalizar_nome(nome)
            corpo = re.search(r"\b[PB]M\b", cargo)[0]
            posto = normalizar_nome(re.sub(r"\b[PB]M\b", "", cargo))
            for data, t in _paginas(con, f'"{alvo}"'):
                if _militar_inativo(t, alvo, posto, corpo):
                    return {"desde": data, "prova": f"reserva, reforma ou proventos de inatividade no DOERJ de {data}"}
    except sqlite3.OperationalError:           # base sem o Diário indexado: não sei
        return None
    return None
