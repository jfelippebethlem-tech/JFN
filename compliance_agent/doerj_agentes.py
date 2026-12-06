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
Precisão medida em amostras de 40 linhas sorteadas (05–06/12/2026): 60% na 1ª versão → 40/40 na 5ª, depois de
fechar cada classe de erro com um teste (`tests/test_doerj_agentes.py`). Limites conhecidos: «Suplente:» sem titular no
mesmo ato vira fiscal_substituto; nome todo em minúsculas («Eduardo vaz serrinho») sai cortado.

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
_AP = "['`’]"                                                         # D'Escoffier, D`Ávila
_NOME = re.compile(rf"((?:[A-ZÀ-Ý]{_AP})?[A-ZÀ-Ý][a-zà-ÿ]+(?:\s+(?:(?:d[aeo]s?|e)\b|(?:[A-ZÀ-Ý]{_AP})?[A-ZÀ-Ý][a-zà-ÿ]+(?:{_AP}[A-ZÀ-Ý][a-zà-ÿ]+)?"
                   r"|[A-ZÀ-Ý]\.|(?<=d[aeo]s\s)[a-zà-ÿ]{3,}|(?<=d[aeo]\s)[a-zà-ÿ]{3,}))+|"
                   rf"(?:[A-ZÀ-Ý]{_AP})?[A-ZÀ-Ý]{{2,}}(?:\s+(?:(?:D[AEO]S?|E)\b|(?:[A-ZÀ-Ý]{_AP})?[A-ZÀ-Ý]{{2,}}))+)")
_ROTULOS = {"gestor", "gestora", "gestores", "fiscais", "suplentes", "fiscal", "contrato", "substituto", "substituta", "suplente", "titular", "do", "da",
            "id", "funcional", "matrícula", "matricula", "mat", "servidor", "servidora", "nomear", "designar", "sr",
            "sra", "técnico", "técnica", "requisitante", "administrativo", "administrativa"}
# cargo colado ao nome («Omar da Silva Ferreira (COOENG) - ASSISTENTE II - ID Funcional») não é nome (auditoria 05/12)
_CARGOS = {"assistente", "assessor", "assessora", "analista", "superintendente", "adjunto", "adjunta", "coordenador",
           "coordenadora", "diretor", "diretora", "chefe", "auditor", "auditora", "especialista", "gerente",
           "subsecretário", "subsecretária", "secretário", "secretária", "agente", "oficial", "professor", "professora",
           "engenheiro", "engenheira", "arquiteto", "arquiteta", "contador", "contadora", "motorista", "administrador",
           "inspetor", "delegado", "perito", "médico", "médica", "enfermeiro", "enfermeira", "técnico", "técnica",
           "procurador", "procuradora", "ouvidor", "presidente", "membro", "comissão", "diretoria", "subten", "sgt",
           "cap", "ten", "maj", "cel", "gerência", "superintendência", "coordenadoria", "coordenação", "secretaria",
           "núcleo", "setor", "divisão", "departamento", "assessoria", "subsecretaria", "unidade", "serviço"}
# comissão que SAI do ato («COMPOSIÇÃO ANTERIOR: Gestor: Fulano») até a nova composição ou o fim
_ANTERIOR = re.compile(r"(?:COMPOSI[ÇC][ÃA]O\s+ANTERIOR|-\s*ANTERIOR\s*:?).*?"
                       r"(?=COMPOSI[ÇC][ÃA]O\s+(?:ATUAL|NOVA)|NOVA\s+COMPOSI[ÇC][ÃA]O|COMISS[ÃA]O\s+ATUAL|ATUALIZADA|$)",
                       re.I | re.S)

DDL = """CREATE TABLE IF NOT EXISTS doerj_agentes_contrato (
    id_publicacao INTEGER NOT NULL, data_publicacao TEXT, orgao TEXT, processo_sei TEXT NOT NULL, papel TEXT NOT NULL,
    nome TEXT NOT NULL, id_funcional TEXT NOT NULL, trecho TEXT NOT NULL, gerado_em TEXT NOT NULL,
    PRIMARY KEY (id_publicacao, processo_sei, papel, id_funcional))"""


def _limpo(t: str) -> str:
    t = re.sub(r"-\s*\n\s*", "", t)                  # hifenização de fim de linha do PDF («Con-\ntrato»)
    t = re.sub(r"\s+", " ", t)
    t = _ESPACADO.sub(lambda m: m.group(0).replace(" ", ""), t)     # «S I LV E I R A», «G E S TO R» do PDF
    return _ANTERIOR.sub(" ", t)


_RE_PAPEL = re.compile(r"(gestor(?:es|as|a)?|fisca(?:l|is)|suplentes?)(?:\s+(?:do\s+contrato\s+)?(substitut[oa]s?|suplentes?))?",
                       re.I)
# quem está SAINDO da função («em substituição ao Fulano») não é designado (amostra de 05/12/2026, 1 em 12)
_SAINDO = re.compile(r"(?:em\s+substitui[çc][ãa]o\s+(?:ao|[àa]|de)|substituindo\s+(?:o|a)|dispensa(?:r|ndo)?\s+(?:o|a)?|"
                     r"cessa\w*\s+os\s+efeitos\s+da\s+designa[çc][ãa]o\s+(?:d[oa]\s+)?|anteriormente\s+ocupad[oa]\s+por)\s*"
                     r"(?:servidor[a]?\s+)?$", re.I)
_DO_ANTERIOR = re.compile(r"(?:como|condi[çc][ãa]o\s+de|qualidade\s+de)\s+$", re.I)
_ROTULO = re.compile(r"[\wÀ-ÿ\s()]{0,40}:")                                # «Como Gestor Suplente: Fulana» — rótulo do SEGUINTE     # «Fulano, como gestor» — papel do nome de ANTES
# «Auditor Fiscal», «Junta de Revisão Fiscal», «Receita Fiscal» — cargo ou órgão, não papel no contrato
_CARGO_AUDITOR = re.compile(r"(?:auditor[a]?|revis[ãa]o|receita|conselho|junta|exerc[íi]cio|nota|cupom|benef[íi]cio|"
                            r"incentivo|regime|ajuste|responsabilidade|ano|intelig[êe]ncia)\s+(?:de\s+)?$", re.I)
_NAO_CONTRATO = re.compile(r"\s+d[eoa]s?\s+(?:bens|patrim[ôo]nio|almoxarifado|sistema|cadastro|frota\s+pr[óo]pria|transporte)", re.I)
_ESPACADO = re.compile(r"\b(?:[A-ZÀ-Ý]{1,2} ){2,}[A-ZÀ-Ý]{1,2}\b")
_PAPEL_DEPOIS = re.compile(r"\s*(?:-\s*\w|\)?\s*,?\s*(?:como|na\s+(?:condi[çc][ãa]o|qualidade)\s+de)\s)", re.I)


def _papel(trecho: str, ultimo: bool = False, anterior: str | None = None) -> str | None:
    """Papel do rótulo mais PRÓXIMO do nome: o último antes dele (`ultimo`) ou o primeiro depois da identificação
    — o cabeçalho do artigo («Designar como Gestor do Contrato e o Gestor Substituto») não decide o papel de cada um.
    Antes do nome, rótulo precedido de «como»/«na condição de» é do nome ANTERIOR e não conta. «Suplente» sem
    qualificador herda o titular anterior do mesmo ato (`anterior`); «suplente/substituto» perto do rótulo → substituto."""
    todos = list(_RE_PAPEL.finditer(trecho))
    fora = [(m.start(), m.end() + 40) for m in todos if _NAO_CONTRATO.match(trecho, m.end())]  # rótulo inteiro sai
    ms = [m for m in todos if not _CARGO_AUDITOR.search(trecho[:m.start()])
          and not any(a <= m.start() < b for a, b in fora)
          and not (ultimo and _DO_ANTERIOR.search(trecho[:m.start()]) and not _ROTULO.match(trecho, m.end()))]
    if not ms or (not ultimo and _ROTULO.match(trecho, ms[0].end())):
        return None                     # depois da ID, «Como Fiscais Titulares: Beltrano» é rótulo do próximo nome
    if ultimo and len([x for x in ms if x.start() > len(trecho) - 110
                       and not trecho[x.end():x.end() + 3].lower().startswith("iz")]) >= 3:
        return None                     # cabeçalho de tabela («GESTOR FISCAL TÉCNICO FISCAL REQUISITANTE…»): papel ilegível
    m = ms[-1] if ultimo else ms[0]
    g = m.group(1).lower()
    perto = trecho[max(0, m.start() - 25):m.end() + 25].lower()
    sub = bool(m.group(2)) or (g[0] != "s" and ("suplente" in perto or "substitut" in perto))
    if g.startswith("suplente"):        # «suplente técnico/requisitante/administrativo» é de FISCAL, não herda gestor
        if re.match(r"\s+(?:t[ée]cnic|requisitante|administrativ|setorial)", trecho[m.end():], re.I):
            return "fiscal_substituto"
        return f"{anterior or 'fiscal'}_substituto"
    base = "gestor" if g.startswith("gestor") else "fiscal"
    return f"{base}_substituto" if sub else base


def _nome(antes: str) -> str | None:
    """Último nome próprio antes da identificação, sem rótulos («Gestor do Contrato:») nem cargos."""
    cands = _NOME.findall(antes)
    for c in reversed(cands):
        palavras = c.split()
        while palavras and palavras[0].lower().strip(".:") in _ROTULOS:      # rótulo sai do COMEÇO…
            palavras = palavras[1:]
        while palavras and palavras[-1].lower().strip(".:") in _ROTULOS:     # …e do FIM («ESTEVES ID Funcional»)
            palavras = palavras[:-1]
        if palavras and palavras[0].lower().strip(".:") in _CARGOS:
            continue                                                          # «ASSISTENTE II», «Assessor da Diretoria»
        if any(p.lower().strip(".:") in _ROTULOS - {"do", "da"} for p in palavras):
            continue                                                          # «Gestor do Contrato» não é nome
        if not palavras or not palavras[0][0].isupper():
            continue                                                          # «Gestores das áreas» → «das áreas»
        if len(palavras) > 8:
            return None                                                       # nomes de tabela colados num só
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
        sei_pos = [(m.start(), "SEI-%s/%s/%s" % m.groups()) for m in _SEI.finditer(t)]
        ms = list(_IDF.finditer(t))
        anterior = None
        for i, m in enumerate(ms):
            ini = ms[i - 1].end() if i else max(0, m.start() - 220)
            fim = ms[i + 1].start() if i + 1 < len(ms) else min(len(t), m.end() + 80)
            antes = t[ini:m.start()]
            depois = t[m.end():fim].split(";")[0].split(". ")[0]
            papel = _papel(depois, anterior=anterior) if _PAPEL_DEPOIS.match(depois) else None
            seg = re.split(r"[;\n]|\. (?=[A-ZÀ-Ý])", antes)[-1][-120:]       # rótulo não atravessa fim de frase
            papel = papel or _papel(seg, ultimo=True, anterior=anterior)
            ult = re.split(r";|\. (?=[A-ZÀ-Ý])", antes)[-1]
            nome = _nome(ult)
            k = ult.upper().rfind(nome.split()[0].upper()) if nome else -1     # nome sai em .title(); texto pode ser CAIXA ALTA
            if nome and k >= 0 and _SAINDO.search(ult[:k]):
                continue
            if not (papel and nome):
                continue
            anterior = papel.split("_")[0]
            # processo = último SEI ANTES da pessoa no ato (publicação com vários contratos); sem nenhum antes, o 1º
            processo = ([p for pos, p in sei_pos if pos < m.start()] or [seis[0]])[-1]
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
        con.execute("DELETE FROM doerj_agentes_contrato")      # tabela DERIVADA: regra nova refaz tudo (linha velha errada some)
        con.executemany("INSERT OR REPLACE INTO doerj_agentes_contrato VALUES (?,?,?,?,?,?,?,?,?)", linhas)
        con.commit()
    print(json.dumps(rel, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
