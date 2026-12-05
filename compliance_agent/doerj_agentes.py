# -*- coding: utf-8 -*-
"""Gestores e fiscais de contrato designados no DOERJ (pedido do dono, 05/12/2026: «quem são os fiscais e gestores dos
contratos» — base das ideias 1, fornecedor que acompanha o gestor, e 6, efeito saída).

A âncora é a IDENTIFICAÇÃO FUNCIONAL ou a MATRÍCULA do servidor: o nome vem colado nela e o papel (gestor, fiscal,
suplente, substituto) está no mesmo item da lista. O processo SEI é o do MESMO ato (um registro de
`publicacoes_doerj` pode juntar vários atos, separados por «Id: NNNNNNN»). Cada linha guarda o trecho literal como
prova. Nome de servidor designado em ato oficial é dado público; CPF não é lido nem gravado.

Formatos medidos no DOERJ (05/12/2026):
  «Gestor do Contrato: Gael Ferreira da Silva - ID Funcional n.º 5148303-3;»
  «-Paulo Marques dos Santos - ID Funcional nº 5138815-4 - Gestor do Contrato;»
  «GESTOR DO CONTRATO: Pedro Ivo Fuser, mat.: 38.169-9. FISCAL DO CONTRATO: …»
Item sem papel reconhecível ou sem processo SEI no ato não vira linha (nunca adivinhar o vínculo).

    python -m compliance_agent.doerj_agentes [--ensaio]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "data" / "compliance.db"

_ATO = re.compile(r"\bId:\s*\d{6,8}\b")
_SEI = re.compile(r"SEI\s*-?\s*(\d{6})\s*/\s*(\d{6})\s*/\s*(\d{4})")
_IDF = re.compile(r"(?:ID\.?\s*Funcional|Id\.?\s*funcional|Identidade\s+Funcional|mat(?:r[íi]cula)?\.?)\s*(?:n[º°.o]*\.?\s*)?:?\s*"
                  r"(\d[\d.]{2,10}-?\s?\d?)", re.I)
_NOME = re.compile(r"([A-ZÀ-Ý][a-zà-ÿ]+(?:\s+(?:d[aeo]s?|e|[A-ZÀ-Ý][a-zà-ÿ]+|[A-ZÀ-Ý]\.|(?<=d[aeo]s\s)[a-zà-ÿ]{3,}"
                   r"|(?<=d[aeo]\s)[a-zà-ÿ]{3,}))+|"
                   r"[A-ZÀ-Ý]{2,}(?:\s+(?:D[AEO]S?|E|[A-ZÀ-Ý]{2,}))+)")
_ROTULOS = {"gestor", "fiscal", "contrato", "substituto", "suplente", "do", "da", "id", "funcional", "matrícula",
            "matricula", "mat", "servidor", "servidora"}

DDL = """CREATE TABLE IF NOT EXISTS doerj_agentes_contrato (
    id_publicacao INTEGER NOT NULL, data_publicacao TEXT, orgao TEXT, processo_sei TEXT NOT NULL, papel TEXT NOT NULL,
    nome TEXT NOT NULL, id_funcional TEXT NOT NULL, trecho TEXT NOT NULL, gerado_em TEXT NOT NULL,
    PRIMARY KEY (id_publicacao, processo_sei, papel, id_funcional))"""


def _limpo(t: str) -> str:
    t = re.sub(r"-\s*\n\s*", "", t)                  # hifenização de fim de linha do PDF («Con-\ntrato»)
    return re.sub(r"\s+", " ", t)


_RE_PAPEL = re.compile(r"(gestor|fiscal|suplente)a?(?:\s+(?:do\s+contrato\s+)?(substitut[oa]|suplente))?", re.I)
# quem está SAINDO da função («em substituição ao Fulano») não é designado (amostra de 05/12/2026, 1 em 12)
_SAINDO = re.compile(r"(?:em\s+substitui[çc][ãa]o\s+(?:ao|[àa]|de)|substituindo\s+(?:o|a)|dispensa(?:r|ndo)?\s+(?:o|a)?)\s*"
                     r"(?:servidor[a]?\s+)?$", re.I)


def _papel(trecho: str, ultimo: bool = False) -> str | None:
    """Papel do rótulo mais PRÓXIMO do nome: o último antes dele (`ultimo`) ou o primeiro depois da identificação
    — o cabeçalho do artigo («Designar como Gestor do Contrato e o Gestor Substituto») não decide o papel de cada um."""
    ms = list(_RE_PAPEL.finditer(trecho))
    if not ms:
        return None
    m = ms[-1] if ultimo else ms[0]
    base, sub = m.group(1).lower(), m.group(2)
    if base == "suplente":
        return "fiscal_substituto"
    return f"{base}_substituto" if sub else base


def _nome(antes: str) -> str | None:
    """Último nome próprio antes da identificação, sem rótulos («Gestor do Contrato:») nem cargos."""
    cands = _NOME.findall(antes)
    for c in reversed(cands):
        palavras = c.split()
        while palavras and palavras[0].lower().strip(".:") in _ROTULOS:      # rótulo só sai do COMEÇO
            palavras = palavras[1:]
        if any(p.lower().strip(".:") in _ROTULOS - {"do", "da"} for p in palavras):
            continue                                                          # «Gestor do Contrato» não é nome
        if len(palavras) >= 2 and not all(p.lower() in ("da", "de", "do", "das", "dos", "e") for p in palavras[1:]):
            n = " ".join(palavras)
            while n.split()[-1].lower() in ("da", "de", "do", "das", "dos", "e"):
                n = " ".join(n.split()[:-1])
            return n.title() if n.isupper() else n
    return None


def extrair(texto: str) -> list[dict]:
    out = []
    for ato in _ATO.split(texto or ""):
        t = _limpo(ato)
        seis = ["SEI-%s/%s/%s" % m for m in _SEI.findall(t)]
        if not seis or not re.search(r"gestor|fiscal", t, re.I):
            continue
        processo = seis[0]
        ms = list(_IDF.finditer(t))
        for i, m in enumerate(ms):
            ini = ms[i - 1].end() if i else max(0, m.start() - 220)
            fim = ms[i + 1].start() if i + 1 < len(ms) else min(len(t), m.end() + 80)
            antes = t[ini:m.start()]
            depois = t[m.end():fim].split(";")[0].split(". ")[0]
            papel = _papel(depois) if re.match(r"\s*-\s*\w", depois) else None
            papel = papel or _papel(re.split(r"[;\n]", antes)[-1][-120:], ultimo=True)
            ult = re.split(r";|\. (?=[A-ZÀ-Ý])", antes)[-1]
            nome = _nome(ult)
            if nome and _SAINDO.search(ult[:ult.rfind(nome.split()[0])] if nome.split()[0] in ult else ""):
                continue
            if not (papel and nome):
                continue
            out.append({"processo_sei": processo, "papel": papel, "nome": nome,
                        "id_funcional": re.sub(r"\s", "", m.group(1)).rstrip(".-"),
                        "trecho": t[max(ini, m.start() - 160):m.end() + 40].strip()})
    vistos, unicos = set(), []
    for r in out:
        k = (r["processo_sei"], r["papel"], r["id_funcional"])
        if k not in vistos:
            vistos.add(k)
            unicos.append(r)
    return unicos


def main(argv=None) -> int:
    from datetime import datetime
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ensaio", action="store_true")
    a = ap.parse_args(argv)
    con = sqlite3.connect(DB, timeout=120)
    agora = datetime.now().isoformat(timespec="seconds")
    linhas = []
    for pid, data, orgao, texto in con.execute(
            "SELECT id, data_publicacao, orgao, texto FROM publicacoes_doerj WHERE texto LIKE '%estor%' "
            "OR texto LIKE '%iscal%' OR texto LIKE '%ESTOR%' OR texto LIKE '%ISCAL%'"):
        for r in extrair(texto):
            linhas.append((pid, data, orgao, r["processo_sei"], r["papel"], r["nome"], r["id_funcional"],
                           r["trecho"], agora))
    rel = {"linhas": len(linhas), "processos": len({x[3] for x in linhas}), "pessoas": len({x[6] for x in linhas})}
    if not a.ensaio:
        con.execute(DDL)
        con.executemany("INSERT OR REPLACE INTO doerj_agentes_contrato VALUES (?,?,?,?,?,?,?,?,?)", linhas)
        con.commit()
    print(json.dumps(rel, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
