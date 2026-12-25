# -*- coding: utf-8 -*-
"""Contratos que o Diário Oficial encerrou antes do prazo e o cadastro mantém «Ativo».

25/12/2026: o contrato 2024010508 da Enge Service (UPA SEAP) ia a 01/01/2026 no cadastro; o Diário de 30/06/2025 publicou a
rescisão unilateral do «contrato nº 510/2024», e os termos à Conserv a partir de julho saíam como «outra empresa tinha o contrato».

O Diário usa o número do órgão (510/2024) e o cadastro, o da contratação (2024010508). A ponte é o extrato do próprio contrato no
Diário: mesmo número, mesma empresa e o MESMO valor total. Sem essa prova a rescisão não corta nada."""
from __future__ import annotations

import functools
import re
import sqlite3
import unicodedata
from datetime import date
from pathlib import Path

_RX_ATO = re.compile(r"\bId ?: ?\d{6,8}\b", re.I)
_RX_ASSUNTO = re.compile(r"res-?\s*ci-?\s*s|dis-?\s*tra|re-?\s*si-?\s*li", re.I)      # no texto cru, com a palavra partida no fim da linha
_RX_FIM = re.compile(r"RESCISAO UNILATERAL|TERMO DE (?:RESCISAO|DISTRATO|RESILICAO)|\bDISTRATO\b|RESCISAO AMIGAVEL|RESILICAO")
# o que só anuncia, estuda ou desfaz a rescisão não encerra contrato
_RX_NAO_ENCERRA = re.compile(r"SEM EFEITO|A SER DEFINIDA|VISANDO A RESCISAO|PARA FINS DE RESCISAO|SOB PENA DE|SUSPENS|DEFESA PREVIA|TERMO DE COLABORACAO|"
                              r"CANCELAMENTO (?:PARCIAL )?DA AQUISICAO|RESCISAO (?:CONTRATUAL |UNILATERAL |E )*PARCIAL\b")
_RX_EXTRATO = re.compile(r"\bI ?N ?S ?T ?R ?U ?M ?E ?N ?T ?O ?:|\bEXTRATO (?:DE|DO)\b")
_RX_NUMERO = re.compile(r"CONTRATOS? N ?[O0.]{0,2} ?((?:\d{1,4}/20\d\d(?: ?(?:,|E) ?)?)+)")
_RX_DIA = re.compile(r"(?:A CONTAR D[EO]|A PARTIR D[EO]|DATA DA ASSINATURA ?:?) ?(\d{2})/(\d{2})/(\d{4})")
_JURIDICO = set("LTDA EIRELI EIRELL EPP EMPRESA COMERCIO COMERCIAL COMERCIALIZACAO SERVICOS SERVICO INSTITUTO GRUPO SOCIEDADE ASSOCIACAO CONSTRUTORA BRASIL "
                "GERAL GERAIS HOSPITALAR HOSPITALARES PRODUTOS EQUIPAMENTOS MATERIAIS MEDICAMENTOS INDUSTRIA IMPORTACAO EXPORTACAO DISTRIBUIDORA LOCACAO "
                "ESPECIAIS RIO JANEIRO ESTADO DAS DOS DE DA DO EM ME SA SPE".split())
_SEM_ACENTO = {i: unicodedata.normalize("NFKD", chr(i))[0] for i in range(0xC0, 0x180)} | {ord("º"): "o", ord("°"): "o", ord("ª"): "a"}
_RX_OBJETO = re.compile(r"\bO ?B ?J ?E ?T ?O ?:")
DDL = """CREATE TABLE IF NOT EXISTS contrato_rescisao_doe (
    contratacao TEXT PRIMARY KEY, fim TEXT NOT NULL, numero_doe TEXT, trecho TEXT, gerado_em TEXT)"""


def _limpo(texto: str) -> str:
    """Maiúsculas sem acento, com a palavra partida no fim da linha colada («LT- DA», «Con- tratos»)."""
    t = (texto or "").translate(_SEM_ACENTO).upper()
    return re.sub(r"(?<=[A-Z])- (?=[A-Z])", "", re.sub(r"\s+", " ", t))


def _nome(fornecedor: str) -> list[str]:
    return [p for p in re.findall(r"[A-Z0-9]{2,}", _limpo(fornecedor)) if p not in _JURIDICO][:2]


@functools.lru_cache(maxsize=None)
def _rx_empresa(nome: tuple[str, ...]) -> re.Pattern:
    return re.compile(r"\b" + r"\W+(?:\w+\W+){0,2}".join(nome) + r"\b")


def _da_empresa(fornecedor: str, ato: str) -> bool:
    nome = tuple(_nome(fornecedor))
    return bool(nome) and bool(_rx_empresa(nome).search(ato))


def _atos(con: sqlite3.Connection, busca: str, tem: re.Pattern):
    """(dia, ato limpo) dos atos que casam com `tem`. Recorta antes de limpar: a edição inteira são 136 MB e levava minutos."""
    for dia, texto in con.execute(
            "SELECT p.data_publicacao, p.texto FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid WHERE fts_doerj MATCH ?", (busca,)):
        if not tem.search(texto or ""):
            continue
        for ato in _RX_ATO.split(texto):
            fim = -1
            for m in tem.finditer(ato):
                if m.start() > fim:                             # ato comprido é lista de despachos: vale a vizinhança da menção
                    ini, fim = (0, len(ato)) if len(ato) <= 6000 else (max(0, m.start() - 1500), m.start() + 2500)
                    yield str(dia)[:10], _limpo(ato[ini:fim])


def _trechos(ato: str):
    """O extrato em volta de cada menção à rescisão. Um «Id» só pode trazer dez extratos, de dez empresas: sem isto a rescisão de uma
    encerrava o contrato das vizinhas."""
    fim = -1
    for m in _RX_FIM.finditer(ato):
        if m.start() > fim:
            cortes = [c.start() for c in _RX_EXTRATO.finditer(ato)]
            ini = max([c for c in cortes if c <= m.start()] + [m.start() - 900, 0])
            fim = min([c for c in cortes if c > m.end() + 40] + [m.start() + 900, len(ato)])
            yield ato[ini:fim], m.start() - ini


def encerramentos(con: sqlite3.Connection) -> list[tuple[str, date, str]]:
    """(número no órgão, último dia de vigência, extrato) de cada rescisão ou distrato publicado. O número é o mais próximo da menção."""
    out = []
    for pub, ato in _atos(con, "rescis* OR distrato OR resili*", _RX_ASSUNTO):
        for t, i in _trechos(ato):
            perto = min(_RX_NUMERO.finditer(t), key=lambda g: g.start() - i if g.start() >= i else i - g.end(), default=None)
            if not perto or _RX_NAO_ENCERRA.search(t):
                continue
            d = _RX_DIA.search(t, i) or _RX_DIA.search(t)
            try:
                dia = date(int(d[3]), int(d[2]), int(d[1])) if d else date.fromisoformat(pub)
            except ValueError:
                dia = date.fromisoformat(pub)
            out += [(n, dia, t) for n in set(re.findall(r"\d{1,4}/20\d\d", perto[1]))]
    return out


def _extratos(con: sqlite3.Connection, fornecedor: str, chave: str) -> list[tuple[str, str]]:
    """(antes do objeto, do objeto em diante) de cada extrato do Diário com esta empresa e esta chave: o valor exato ou o número do contrato.
    O nome vai junto na busca, e o número só vale depois de «contrato»: «1/2024» é também mês e ano e casava em toda data."""
    if not (nome := _nome(fornecedor)):
        return []
    out, formas, tem = [], [chave], re.compile(re.escape(chave))
    if "/" in chave:
        num, ano = chave.lstrip("0").split("/")
        formas = sorted({f"{num.zfill(z)}/{ano}" for z in range(1, 5)})
        tem = re.compile(rf"contrato[^/]{{0,15}}?(?<!\d)0*{num}/{ano}", re.I)
    chaves = " OR ".join(f'"{x}"' for x in formas)
    for _, ato in _atos(con, " AND ".join([f"({chaves})", *(f'"{x}"' for x in nome)]), tem):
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


def objeto_do_processo(con: sqlite3.Connection, fornecedor: str, processos: str) -> str:
    """O objeto dos extratos da empresa que citam o processo do contrato; '' quando não há. Serve quando o valor publicado difere do
    cadastrado. O número vem antes de «INSTRUMENTO:» («PROCESSO N° SEI-080007/002700/2023. INSTRUMENTO: 4º Termo Aditivo»)."""
    ps = {(m[1], m[2], m[3]) for m in re.finditer(r"(\d{6})/(\d{6})(?:[/-]+\w+)?/(\d{4})\b", str(processos or ""))}
    if not ps or not (nome := _nome(fornecedor)) or not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'fts_doerj'").fetchone():
        return ""
    achados = set()
    for orgao, num, ano in ps:
        tem = re.compile(rf"{orgao}/{num}(?:[/-]+\w+)?/{ano}\b")
        for _, ato in _atos(con, " AND ".join([f'"{num}"', *(f'"{x}"' for x in nome)]), tem):
            cortes = [c.start() for c in _RX_EXTRATO.finditer(ato)] + [len(ato)]
            for m in tem.finditer(ato):
                i = next((k for k, c in enumerate(cortes[:-1]) if m.end() <= c <= m.end() + 60), None)
                if i is None:
                    i = next((k for k in range(len(cortes) - 1) if cortes[k] <= m.start() < cortes[k + 1]), None)
                trecho = ato[cortes[i]:cortes[i + 1]] if i is not None else ""
                if (o := _RX_OBJETO.search(trecho)) and _da_empresa(fornecedor, trecho[:o.end()][-500:]):
                    achados.add(trecho[o.end():o.end() + 900])
    return " ".join(sorted(achados))


def ligar(con: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    """(contratação no cadastro, último dia, número no órgão, trecho do ato)."""
    por: dict[tuple[str, int], dict[tuple[str, ...], list[tuple[str, str, str]]]] = {}
    for num, forn, valor, dia in con.execute("SELECT contratacao, fornecedor, valor_contrato, coalesce(data_assinatura, data_contratacao) "
                                             "FROM contratos_siga WHERE valor_contrato > 0"):
        if (nome := tuple(_nome(forn))) and (ano := re.search(r"20\d\d", str(dia or ""))):
            por.setdefault((nome[0], int(ano[0])), {}).setdefault(nome, []).append((num, forn, _br(float(valor))))
    out: dict[str, tuple] = {}
    for n, dia, ato in encerramentos(con):
        ano, certos = int(n[-4:]), set()
        rx = re.compile(rf"CONTRATO N ?[O0.]{{0,2}} ?0*{n.lstrip('0')}\b")
        empresas: dict[tuple[str, ...], list] = {}
        for p in set(re.findall(r"[A-Z0-9]{2,}", ato)):
            for a in (ano, ano + 1):
                for nome, contratos in por.get((p, a), {}).items():
                    if _rx_empresa(nome).search(ato):
                        empresas.setdefault(nome, []).extend(contratos)
        for contratos in empresas.values():
            objs = [obj for antes, obj in _extratos(con, contratos[0][1], n) if rx.search(antes)]
            certos |= {num for num, _, v in contratos if any(v in obj for obj in objs)}
        if len(certos) == 1:                                    # dois de mesmo valor: não se sabe qual acabou
            num, i = certos.pop(), _RX_FIM.search(ato).start()
            if num not in out or dia.isoformat() < out[num][1]:
                out[num] = (num, dia.isoformat(), n, ato[max(0, i - 200):i + 500])
    return sorted(out.values())


def gravar(caminho) -> int:
    con = sqlite3.connect(caminho, timeout=900)      # 7 min de conta não se perdem por uma escrita alheia demorada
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
