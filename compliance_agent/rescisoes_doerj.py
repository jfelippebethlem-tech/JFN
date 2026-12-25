# -*- coding: utf-8 -*-
"""Contratos que o Diário Oficial encerrou antes do prazo e o cadastro mantém «Ativo».

25/12/2026: o contrato 2024010508 da Enge Service (UPA SEAP) ia a 01/01/2026 no cadastro; o Diário de 30/06/2025 publicou a
rescisão unilateral do «contrato nº 510/2024», e os termos à Conserv a partir de julho saíam como «outra empresa tinha o contrato».

O Diário usa o número do órgão (510/2024) e o cadastro, o da contratação (2024010508). A ponte é o extrato do próprio contrato no
Diário: mesmo número, mesma empresa e o MESMO valor total. Sem essa prova a rescisão não corta nada."""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from datetime import date
from pathlib import Path

_RX_ATO = re.compile(r"\bId ?: ?\d{6,8}\b", re.I)
_RX_ASSUNTO = re.compile(r"res-?\s*ci-?\s*s|dis-?\s*tra|re-?\s*si-?\s*li", re.I)      # no texto cru, com a palavra partida no fim da linha
_RX_FIM = re.compile(r"RESCISAO UNILATERAL|TERMO DE (?:RESCISAO|DISTRATO|RESILICAO)|\bDISTRATO\b|RESCISAO AMIGAVEL|RESILICAO")
# o que só anuncia, estuda ou desfaz a rescisão não encerra contrato
_RX_NAO_ENCERRA = re.compile(r"SEM EFEITO|A SER DEFINIDA|VISANDO A RESCISAO|PARA FINS DE RESCISAO|SOB PENA DE|SUSPENS|DEFESA PREVIA|TERMO DE COLABORACAO")
_RX_NUMERO = re.compile(r"CONTRATOS? N ?[O0.]{0,2} ?((?:\d{1,4}/20\d\d(?: ?(?:,|E) ?)?)+)")
_RX_DIA = re.compile(r"(?:A CONTAR D[EO]|A PARTIR D[EO]|DATA DA ASSINATURA ?:?) ?(\d{2})/(\d{2})/(\d{4})")
_JURIDICO = set("LTDA EIRELI EIRELL EPP EMPRESA COMERCIO COMERCIAL COMERCIALIZACAO SERVICOS SERVICO INSTITUTO GRUPO SOCIEDADE ASSOCIACAO CONSTRUTORA BRASIL "
                "GERAL GERAIS HOSPITALAR HOSPITALARES PRODUTOS EQUIPAMENTOS MATERIAIS MEDICAMENTOS INDUSTRIA IMPORTACAO EXPORTACAO DISTRIBUIDORA LOCACAO "
                "ESPECIAIS RIO JANEIRO ESTADO DAS DOS SPE".split())
_SEM_ACENTO = {i: unicodedata.normalize("NFKD", chr(i))[0] for i in range(0xC0, 0x180)} | {ord("º"): "o", ord("°"): "o", ord("ª"): "a"}
_RX_OBJETO = re.compile(r"\bO ?B ?J ?E ?T ?O ?:")
DDL = """CREATE TABLE IF NOT EXISTS contrato_rescisao_doe (
    contratacao TEXT PRIMARY KEY, fim TEXT NOT NULL, numero_doe TEXT, trecho TEXT, gerado_em TEXT)"""


def _limpo(texto: str) -> str:
    """Maiúsculas sem acento, com a palavra partida no fim da linha colada («LT- DA», «Con- tratos»)."""
    t = (texto or "").translate(_SEM_ACENTO).upper()
    return re.sub(r"(?<=[A-Z])- (?=[A-Z])", "", re.sub(r"\s+", " ", t))


def _nome(fornecedor: str) -> list[str]:
    return [p for p in re.findall(r"[A-Z0-9]{3,}", _limpo(fornecedor)) if p not in _JURIDICO][:2]


def _da_empresa(fornecedor: str, ato: str) -> bool:
    nome = _nome(fornecedor)
    return bool(nome) and bool(re.search(r"\b" + r"\W+(?:\w+\W+){0,2}".join(nome) + r"\b", ato))


def _atos(con: sqlite3.Connection, busca: str, tem: re.Pattern):
    """(dia, ato limpo) dos atos que casam com `tem`. Recorta antes de limpar: a edição inteira são 136 MB e levava minutos."""
    for dia, texto in con.execute(
            "SELECT p.data_publicacao, p.texto FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid WHERE fts_doerj MATCH ?", (busca,)):
        for ato in _RX_ATO.split(texto or ""):
            fim = -1
            for m in tem.finditer(ato):
                if m.start() > fim:                             # ato comprido é lista de despachos: vale a vizinhança da menção
                    ini, fim = (0, len(ato)) if len(ato) <= 6000 else (max(0, m.start() - 1500), m.start() + 2500)
                    yield str(dia)[:10], _limpo(ato[ini:fim])


def encerramentos(con: sqlite3.Connection) -> list[tuple[str, date, str]]:
    """(número no órgão, último dia de vigência, ato) de cada rescisão ou distrato publicado."""
    out = []
    for pub, ato in _atos(con, "rescis* OR distrato OR resili*", _RX_ASSUNTO):
        if (m := _RX_FIM.search(ato)) and not _RX_NAO_ENCERRA.search(ato):
            nums = {n for g in _RX_NUMERO.findall(ato) for n in re.findall(r"\d{1,4}/20\d\d", g)}
            d = _RX_DIA.search(ato, m.start()) or _RX_DIA.search(ato)
            try:
                dia = date(int(d[3]), int(d[2]), int(d[1])) if d else date.fromisoformat(pub)
            except ValueError:
                dia = date.fromisoformat(pub)
            out += [(n, dia, ato) for n in nums]
    return out


def _extratos(con: sqlite3.Connection, fornecedor: str, chave: str) -> list[tuple[str, str]]:
    """(antes do objeto, do objeto em diante) de cada extrato do Diário com esta empresa e esta chave: o valor exato ou o número do contrato.
    O nome vai junto na busca: só o número, que é também mês e ano, lia 123 mil edições."""
    if not (nome := _nome(fornecedor)):
        return []
    out = []
    for _, ato in _atos(con, " AND ".join(f'"{x}"' for x in (chave, *nome)), re.compile(re.escape(chave))):
        for m in _RX_OBJETO.finditer(ato):
            antes = ato[max(0, m.start() - 700):m.end()]
            if _da_empresa(fornecedor, antes[-500:]):
                out.append((antes, ato[m.end():m.end() + 1500]))
    return out


def _br(valor: float) -> str:
    return f"{valor:,.2f}".translate(str.maketrans(",.", ".,"))


def objeto_publicado(con: sqlite3.Connection, fornecedor: str, valor: float) -> str:
    """O objeto do contrato como o Diário o publicou; '' quando não há extrato. É onde se lê de qual unidade é o lote: o cadastro
    repete, em cada um, o objeto do edital com as onze UPAs."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'fts_doerj'").fetchone():
        return ""
    v = _br(valor)
    return " ".join(sorted({obj[:obj.find(v)][:900] for _, obj in _extratos(con, fornecedor, v) if v in obj}))


def ligar(con: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    """(contratação no cadastro, último dia, número no órgão, trecho do ato)."""
    por: dict[tuple[str, str], list[tuple[str, str, float]]] = {}
    for num, forn, valor, dia in con.execute("SELECT contratacao, fornecedor, valor_contrato, coalesce(data_assinatura, data_contratacao) "
                                             "FROM contratos_siga WHERE valor_contrato > 0"):
        if (nome := _nome(forn)) and (ano := re.search(r"20\d\d", str(dia or ""))):
            por.setdefault((nome[0], ano[0]), []).append((num, forn, float(valor)))
    extratos: dict[tuple[str, str], list[str]] = {}
    out: dict[str, tuple] = {}
    for n, dia, ato in encerramentos(con):
        ano = int(n[-4:])
        cands = {c for p in set(re.findall(r"[A-Z0-9]{3,}", ato)) for a in (ano, ano + 1) for c in por.get((p, str(a)), ()) if _da_empresa(c[1], ato)}
        rx = re.compile(rf"CONTRATO N ?[O0.]{{0,2}} ?0*{n.lstrip('0')}\b")
        certos = set()
        for num, forn, valor in cands:
            k = (n, " ".join(_nome(forn)))
            if k not in extratos:
                extratos[k] = [obj for antes, obj in _extratos(con, forn, n) if rx.search(antes)]
            if any(_br(valor) in obj for obj in extratos[k]):
                certos.add(num)
        if len(certos) == 1:                                    # dois de mesmo valor: não se sabe qual acabou
            num, i = certos.pop(), _RX_FIM.search(ato).start()
            if num not in out or dia.isoformat() < out[num][1]:
                out[num] = (num, dia.isoformat(), n, ato[max(0, i - 200):i + 500])
    return sorted(out.values())


def gravar(caminho) -> int:
    con = sqlite3.connect(caminho, timeout=120)
    try:
        linhas = ligar(con)
        with con:                                               # tabela derivada: refeita inteira, numa transação só
            con.execute(DDL)
            con.execute("DELETE FROM contrato_rescisao_doe")
            con.executemany("INSERT INTO contrato_rescisao_doe VALUES (?,?,?,?,datetime('now','localtime'))", linhas)
        return len(linhas)
    finally:
        con.close()


def rescindidos(con: sqlite3.Connection) -> dict[str, date]:
    """Nº da contratação no cadastro → dia em que o Diário diz que o contrato acabou. Lê a tabela que `tools/cruzador.sh` refaz."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'contrato_rescisao_doe'").fetchone():
        return {}
    return {n: date.fromisoformat(d) for n, d in con.execute("SELECT contratacao, fim FROM contrato_rescisao_doe")}


if __name__ == "__main__":
    print("contratos com rescisão publicada:", gravar(Path(__file__).resolve().parent.parent / "data" / "compliance.db"))
