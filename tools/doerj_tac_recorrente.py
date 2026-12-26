# -*- coding: utf-8 -*-
"""Termos de Ajuste de Contas (TAC) publicados no DOERJ — quem recebe por TAC, quantas vezes, quanto.

TAC é o instrumento pelo qual o Estado paga serviço prestado SEM cobertura contratual regular
(Decreto 47.283/2020). Um TAC é exceção; TAC recorrente com o mesmo fornecedor é o padrão do caso
[[casos/idesi-fundacao-saude-rj]] (a contratação regular nunca chega e o pagamento vira rotina).
Desde 09/09/2026 o corpus do DOERJ é o PDF integral; este módulo lê os extratos de TAC e materializa:

  doerj_tac (data_doe, numero_tac, orgao, fornecedor, cnpj, valor, processo, objeto, id_publicacao)

e imprime o ranking por fornecedor (n de TAC, soma, órgãos). Só sinal positivo e só o que o texto
diz: valor ausente fica NULL, nunca zero; fornecedor não lido fica "(não lido)".

    python -m tools.doerj_tac_recorrente            # materializa e imprime o ranking
    python -m tools.doerj_tac_recorrente --resumo   # só imprime
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import unicodedata
import sys
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
from compliance_agent.reporting.intel_base import moeda  # noqa: E402

DB = _REPO / "data" / "compliance.db"

# O PDF quebra palavras com hífen no fim da linha ("Con- tas", "Ajus- te") e espalha espaços
# ("PA R T E S"). Normaliza-se ANTES de qualquer regex.
_RE_HIFEN_QUEBRA = re.compile(r"(?<=\w)-\s+(?=\w)")   # "RESTAU- RANTE", "OBJE-\nTO": hífen de quebra, sem espaço ANTES
_RE_ESPACADO = re.compile(r"\b(?:[A-ZÇÃÕÉÍÓÚÂÊ] ){2,}[A-ZÇÃÕÉÍÓÚÂÊ]\b")

_RE_TAC = re.compile(r"Termo\s+de\s+Ajuste\s+de\s+Contas(?:\s+e\s+Quita[çc][ãa]o)?(?:\s*[-–]?\s*(?:N\.?I\.?|n[º°o.]*)\s*(\d{1,5}/\d{4}))?", re.I)   # NI antes de nº: o ramo curto casava e engolia o número
def _rotulo(palavra: str) -> str:
    """O rótulo como o PDF o parte: "VA LOR", "VA - LOR", "PA R - TES" (o hífen de quebra com espaço antes fica no texto)."""
    return r"\s*(?:-\s*)?".join(palavra)


_VALOR, _PARTES, _OBJETO = _rotulo("VALOR"), _rotulo("PARTES"), _rotulo("OBJETO")
_FUNDAMENTO, _INSTRUMENTO, _EXTRATO = _rotulo("FUNDAMENTO"), _rotulo("INSTRUMENTO"), _rotulo("EXTRATO")
_RE_VALOR = re.compile(_VALOR + r"(?:\s+TOTAL|\s+GLOBAL)?[^:R$]{0,30}(?::?\s*R\$|:)\s*([\d][\d.]*,\d{2})", re.I)
# 25/12/2026: «referente à NF 27099 no valor de R$ 314.960,00 (…) VALOR TOTAL: R$ 934.720,00». O valor citado no meio do objeto cortava o
# objeto e virava o valor do termo; os outros meses saíam como «pagos sem termo». Rótulo é o que vem com dois-pontos ou, sem eles, em
# frase nova; o citado vale só quando não há rótulo.
_RE_VALOR_ROTULO = re.compile(rf"\b{_VALOR}\b(?:\s+(?:TOTAL|GLOBAL)|\s+D[AEO]S?(?:\s+\w+){{1,6}})*\s*:\s*(?:R\s*\$?\s*([\d][\d.]*,\d{{2}})|([\d][\d.]*,\d{{2}})|[^$:]{{0,140}}?R\s*\$\s*([\d][\d.]*,\d{{2}}))", re.I)
_FIM_OBJETO = (rf"\b(?:{_FUNDAMENTO}|{_VALOR}|DATA|PROCESSO|{_PARTES}|PRAZO)\b[^.:;$]{{0,45}}:|(?<=[.;)])\s*(?:{_FUNDAMENTO}|{_VALOR}|DATA|PROCESSO|{_PARTES}|PRAZO)\b|"
               rf"\bDATA\s+D[AE]\s+{_rotulo('ASSINATURA')}|\bId:")
_RE_PARTES = re.compile(rf"(?:{_PARTES}\s*:|(?-i:\b{_PARTES}\s)(?=\s*[A-ZÀ-Ú]))\s*(.+?)(?=\s(?:{_OBJETO}|{_FUNDAMENTO}|{_VALOR}|DATA|PROCESSO|Id:)\b|$)", re.I | re.S)
_RE_PROCESSO = re.compile(r"SEI\s*-?\s*((?:\d\s?){6}/\s?(?:\d\s?){6}/\s?(?:\d\s?){4})", re.I)   # dígitos podem vir espaçados no PDF
_RE_OBJETO = re.compile(rf"{_OBJETO}\s*:\s*(.+?)(?={_FIM_OBJETO}|$)", re.I | re.S)
_RE_DENTRO_DO_OBJETO = re.compile(rf"{_OBJETO}\s*:\s*(?:(?:o|este)\s+)?(?:presente\s+)?$", re.I)   # "OBJETO: O presente Termo de Ajuste de Contas…"
_RE_EM_FAVOR = re.compile(r"\bem\s+favor\s+d[aeo]\s+(?:empresa\s+)?((?-i:[A-ZÀ-Ú0-9]).{4,120}?)(?=,|\.\s|;|\s+no\s+valor|\s+CNPJ|\s+inscrit|\s+referente)", re.I | re.S)   # despacho que reconhece a dívida "via TAC"
# fim do extrato: o Id do D.O. ou o próximo cabeçalho. 25/12/2026: o PDF parte «INSTRUMEN TO» e «EXTR ATO S DE», e o termo engolia o
# extrato do vizinho (ELMED: R$ 2.740.182,68 do contrato de outra empresa no lugar de R$ 19.760,00)
_RE_FIM_EXTRATO = re.compile(rf"\bId:\s*\d|\b{_INSTRUMENTO}\s*:|\b{_EXTRATO}\s*S?\s+DE\s+(?:TERMO|CONTRATO|INSTRUMENTO)", re.I)
_RE_DATA = re.compile(rf"DATA\s+D[AE]\s+{_rotulo('ASSINATURA')}\s*:?\s*((?:\d\s?){{2}}/\s?(?:\d\s?){{2}}/\s?(?:\d\s?){{3}}\d)", re.I)
_RE_CNPJ = re.compile(r"CNPJ[^\d]{0,12}((?:\d\s?){2}\.?\s?(?:\d\s?){3}\.?\s?(?:\d\s?){3}/\s?(?:\d\s?){4}-?\s?(?:\d\s?){2})", re.I)


_RE_CIFRAO_SUJO = re.compile(r"R\s*\$\s*(?:R\s*\$|Á)\s*(?=\d)")      # «R$ R$ 1.394.457,46», «R$ Á 51.000,00»: o termo ficava sem valor
_RE_VALOR_SUJO = re.compile(r"\bVA\s*-\s*Á\s*LOR\b")


def normalizar(texto: str) -> str:
    t = re.sub(r"[\x00-\x08\x0b-\x1f]", " ", texto or "")   # fonte de PDF vaza bytes de controle no nome
    t = _RE_HIFEN_QUEBRA.sub("", t)
    t = _RE_ESPACADO.sub(lambda m: m.group(0).replace(" ", ""), t)
    t = _RE_VALOR_SUJO.sub("VALOR", _RE_CIFRAO_SUJO.sub("R$ ", t))
    return re.sub(r"[ \t]+", " ", t)


def _valor_br(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


_RE_REAIS = re.compile(r"R\s*\$\s*(\d[\d.]*,\d{2})(?!\d)")
_RE_FIM_VALOR = re.compile(rf"\b(?:{_FUNDAMENTO}|DATA|PROCESSO|{_PARTES}|PRAZO|{_OBJETO})\b[^.:;$]{{0,45}}:|\bDATA\s+D[AE]\s|\bId:", re.I)
_RE_NOTA = re.compile(r"\b(?:nota\s+fiscal|NF-?e?)\b", re.I)
_RE_LEIA_SE = re.compile(r"\bleia\s*-?\s*se\b", re.I)


def _valor_do_termo(seg: str) -> float | None:
    """O valor do termo. 26/12/2026: valia o PRIMEIRO «R$» do campo, e o termo pago por duas notas fiscais saía pela metade (LOCASEM e
    San Marino, confirmados pela ordem bancária). Com vários valores no campo: vale o total que a conta confirma; sem total, a soma, só
    se cada valor vier da sua nota fiscal; fora disso fica o primeiro (glosa, saldo e outro ato colado pelo PDF não se somam)."""
    if le := _RE_LEIA_SE.search(seg):                          # errata: o primeiro valor é justamente o que ela corrige
        corrigido = _valor_do_termo(seg[le.end():])
        if corrigido is not None:
            return corrigido
    v = _RE_VALOR_ROTULO.search(seg) or _RE_VALOR.search(seg)
    if not v:
        return None
    lido = _valor_br(next(g for g in v.groups() if g))
    fim = _RE_FIM_VALOR.search(seg, v.end())
    campo = seg[v.start():fim.start() if fim else len(seg)]
    ms = list(_RE_REAIS.finditer(campo))
    vs = [_valor_br(m.group(1)) for m in ms]
    if len(vs) < 2 or vs[0] != lido:
        return lido
    if len(vs) > 2:
        if abs(vs[0] - sum(vs[1:])) < 0.01:
            return lido
        if (total := next((x for i, x in enumerate(vs) if i > 1 and abs(x - sum(vs[:i])) < 0.01), None)) is not None:
            return total
    antes = [0] + [m.end() for m in ms]
    if all(_RE_NOTA.search(campo, antes[i], m.start()) for i, m in enumerate(ms)):
        return round(sum(vs), 2)
    return lido


# o nome do ÓRGÃO também tem " e " ("Desenvolvimento Social e Direitos Humanos", "Águas e Esgotos"): cortar no primeiro
# grudava o fim do órgão na empresa (415 TACs até 25/12/2026)
_RE_RESTO_DO_ORGAO = re.compile(
    r"(?:DIREITOS\s+HUMANOS|ESGOTOS|(?:[AÀ]\s+)?ADOLESC[ÊE]NCIA|EDUCA[ÇC][ÃA]O\s+SUPERIOR\s+A\s+DIST|FORMA[ÇC][ÃA]O\s+DE\s+SERVIDORES|"
    r"DEFESA\s+DO\s+CONSUMIDOR|MEDIDAS\s+DO\s+ESTADO|OBRAS\s+P[ÚU]BLICAS|SUSTENTABILIDADE|LOG[ÍI]STICA\s*-|ECONOMIA\s+CRIATIVA|INOVA[ÇC][ÃA]O,|"
    r"SANEAMENTO\s+B[ÁA]SICO\s+DO\s+ESTADO|DO\s+SOM\s+DO\s+RIO)", re.I)
_RE_E = re.compile(r",?\s+e\s+(?:a\s+empresa\s+|a\s+|o\s+)?(?=[A-ZÀ-Ú0-9])", re.I)


def _partes(seg: str) -> tuple[str | None, str | None]:
    m = _RE_PARTES.search(seg)
    if not m:
        return None, None
    p = re.sub(r"\s+", " ", m.group(1)).strip(" .")
    # "Fundação Saúde do Estado do Rio de Janeiro e a empresa X" / "… e X LTDA"
    # "Estado do RJ, através da Secretaria X, e EMPRESA" / "Fundação Y e a empresa Z" / "… e a Z LTDA"
    # a SEEDUC publica em CAIXA ALTA ("…, E A EMPRESA AGILE…"): o divisor tem de ser case-insensitive
    cortes = list(_RE_E.finditer(p))
    corte = next((m for m in cortes if not _RE_RESTO_DO_ORGAO.match(p, m.end())), cortes[0] if cortes else None)
    if corte:
        div = [p[:corte.start()], p[corte.end():]]
        orgao = div[0]
        m2 = re.search(r"(?:atrav[ée]s|por\s+interm[ée]dio)\s+d[aeo]s?\s+(.+)$", orgao, re.I)
        if m2:
            orgao = m2.group(1)
        forn = re.split(r",?\s*(?:inscrit[ao]\s+no\s+)?CNPJ\b|,?\s*inscrit[ao]\s+no\s*$", div[1], maxsplit=1, flags=re.I)[0]   # o CNPJ tem campo próprio
        # "a LEFE…", "sociedade empresária GÉRANCE…": sai o que vem em minúscula antes do nome; frase sem nome não é empresa
        forn = re.sub(r"^(?:[a-zà-ú][^\s]*\s+)+(?=[A-ZÀ-Ú0-9])", "", forn)
        if forn[:1].islower():
            return p[:120], None
        return orgao.strip(" ,")[:120], forn.strip(" .,")[:120]
    return p[:120], None


def extrair_tacs(texto: str) -> list[dict]:
    """Cada ocorrência de 'Termo de Ajuste de Contas' vira um registro com o que o entorno diz."""
    t = normalizar(texto)
    out: list[dict] = []
    # O SEGMENTO É PARA A FRENTE, do instrumento até o próximo (2026-09-10). A janela de ±900 chars
    # fabricava extratos híbridos: numa página com vários TACs em sequência (~700 chars cada), o
    # primeiro VALOR/SEI-/nº que a regex via era o do extrato ANTERIOR — a CMP saiu com o nº, o valor
    # e o processo dos vizinhos (PANTHER e GUERREIRO), e 75% dos processos não batiam com o credor
    # da OB no SIAFE. O extrato do D.O. é sempre INSTRUMENTO → PARTES → OBJETO → VALOR → FUNDAMENTO
    # (processo) → DATA; nada do próprio extrato vem antes do instrumento.
    # MENÇÃO dentro do OBJETO ("OBJETO: Termo de Ajuste de Contas tem por objeto regularizar…", layout da
    # SEEDUC) não começa extrato: partia o segmento real ao meio e fabricava uma linha fantasma com o
    # VALOR e o processo do extrato de cima (48 linhas = R$ 84 mi "sem fornecedor" em 10/09).
    matches = [m for m in _RE_TAC.finditer(t) if not _RE_DENTRO_DO_OBJETO.search(t[max(0, m.start() - 60):m.start()])]
    for i, m in enumerate(matches):
        fim = matches[i + 1].start() if i + 1 < len(matches) else len(t)
        fim = min(fim, m.start() + 3000)      # 1500 cortava o processo ou o valor de 21 extratos longos (25/12/2026)
        corte = _RE_FIM_EXTRATO.search(t, m.end(), fim)
        if corte:
            fim = corte.start()
        seg = t[m.start():fim]
        orgao, forn = _partes(seg)
        if not orgao and not m.group(1) and (fv := _RE_EM_FAVOR.search(seg)):
            forn = re.sub(r"\s+", " ", fv.group(1)).strip(" .,")
        pr = _RE_PROCESSO.search(seg)
        ob = _RE_OBJETO.search(seg)
        dt = _RE_DATA.search(seg)
        # só do nome da empresa em diante: antes dele o CNPJ é do órgão (a NOAH saía com o da Polícia Militar)
        corrido = re.sub(r"\s+", " ", seg)
        cj = _RE_CNPJ.search(corrido, corrido.find(forn[:20])) if forn and forn[:20] in corrido else None
        out.append({
            "cnpj": re.sub(r"\D", "", cj.group(1)) if cj else None,
            "numero_tac": m.group(1),
            "orgao": orgao,
            "fornecedor": forn,
            "valor": _valor_do_termo(seg),
            "processo": "SEI-" + re.sub(r"\s", "", pr.group(1)) if pr else None,
            "objeto": re.sub(r"\s+", " ", ob.group(1)).strip()[:4000] if ob else None,
            "data_assinatura": re.sub(r"\s", "", dt.group(1)) if dt else None,
        })
    # MENÇÃO não é extrato: resolução que delega "assinar Termo de Ajuste de Contas", sindicância que cita o
    # TAC — sem nº, sem partes e sem valor não entra (medido 09/09: eram a maioria dos "(não lido)").
    # Só o VALOR também não prova: um despacho de apuração de R$ 108,7 mi, publicado duas vezes, somava como TAC (25/12/2026).
    out = [r for r in out if r["numero_tac"] or r["fornecedor"]]
    # a mesma publicação repete o TAC (apostilamento cita o TAC original): dedupe por nº + fornecedor
    vistos, dedup = set(), []
    for r in out:
        k = (r["numero_tac"], (r["fornecedor"] or "")[:40])
        if k in vistos:
            continue
        vistos.add(k)
        dedup.append(r)
    return dedup


def materializar() -> dict:
    con = sqlite3.connect(DB, timeout=120)
    con.execute("PRAGMA busy_timeout=120000")
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = con.execute("SELECT id, data_publicacao, texto FROM publicacoes_doerj "
                       "WHERE texto LIKE '%Ajuste de Con%'").fetchall()
    # lê tudo antes de tocar na tabela: o painel não pode vê-la vazia nem o banco ficar preso durante a leitura
    novos = [(str(data), r["numero_tac"], r["orgao"], r["fornecedor"], r["cnpj"], r["valor"], r["processo"], r["objeto"],
              r["data_assinatura"], pid, agora) for pid, data, texto in rows for r in extrair_tacs(texto)]
    n = len(novos)
    con.execute("""CREATE TABLE IF NOT EXISTS doerj_tac (
            data_doe TEXT, numero_tac TEXT, orgao TEXT, fornecedor TEXT, cnpj TEXT, valor REAL, processo TEXT,
            objeto TEXT, data_assinatura TEXT, id_publicacao INTEGER, gerado_em TEXT)""")
    con.execute("CREATE INDEX IF NOT EXISTS ix_doerj_tac_forn ON doerj_tac(fornecedor)")
    with con:
        con.execute("DELETE FROM doerj_tac")
        con.executemany("INSERT INTO doerj_tac VALUES (?,?,?,?,?,?,?,?,?,?,?)", novos)
    conc = concordancia_siafe(con)
    gravar_meta(con, conc, n)
    con.close()
    return {"publicacoes_com_tac": len(rows), "tacs": n, "concordancia_siafe": conc}


def gravar_meta(con, conc: dict, n_tacs: int) -> None:
    """Guarda a medida do controle externo para o painel mostrar (KPI com procedência), não só o log."""
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS doerj_tac_meta (chave TEXT PRIMARY KEY, valor REAL, texto TEXT, em TEXT)")
        em = datetime.now(timezone.utc).isoformat(timespec="seconds")
        con.execute("INSERT OR REPLACE INTO doerj_tac_meta VALUES ('concordancia_siafe', ?, ?, ?)",
                    (conc.get("taxa"), f"{conc.get('batem', 0)} de {conc.get('com_ob', 0)} processos com OB casam o credor", em))
        con.execute("INSERT OR REPLACE INTO doerj_tac_meta VALUES ('tacs', ?, ?, ?)", (n_tacs, "extratos materializados", em))


def _tokens_nome(s: str | None) -> set[str]:
    t = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return {x for x in re.findall(r"[A-Z]{3,}", t) if x not in _GENERICOS}


_GENERICOS = {"LTDA", "EIRELI", "SERVICOS", "MEDICOS", "MEDICA", "SAUDE", "DISTRIBUIDORA", "COMERCIO",
              "HOSPITALAR", "PRODUTOS", "CLINICA", "SOCIEDADE", "SIMPLES", "EPP"}


def concordancia_siafe(con) -> dict:
    """CONTROLE EXTERNO do extrator (10/09): processo do TAC → credor da OB no SIAFE. O extrator com janela
    de ±900 chars passou nos testes e a tabela 'parecia' certa, mas 75% dos processos eram do extrato
    vizinho. Medir a cada materialização é o que impede a regressão silenciosa; abaixo de 80% é defeito."""
    try:
        rows = con.execute(
            "SELECT t.fornecedor, o.nome_credor FROM doerj_tac t JOIN ob_orcamentaria_siafe o ON o.processo = t.processo "
            "WHERE t.processo IS NOT NULL AND t.processo <> '' AND t.fornecedor IS NOT NULL GROUP BY t.processo").fetchall()
    except sqlite3.OperationalError:   # sem a tabela do SIAFE (teste/base parcial): não há controle
        return {"com_ob": 0, "batem": 0, "taxa": None}
    batem = sum(1 for f, c in rows if _tokens_nome(f) & _tokens_nome(c))
    return {"com_ob": len(rows), "batem": batem, "taxa": round(batem / len(rows), 3) if rows else None}


def resumo(top: int = 15) -> list[dict]:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
    rows = con.execute(
        "SELECT coalesce(fornecedor,'(não lido)') f, count(*) n, count(valor) n_com_valor, round(sum(valor),2) soma, "
        "count(DISTINCT orgao) n_orgaos, min(data_doe), max(data_doe) FROM doerj_tac GROUP BY f "
        "ORDER BY n DESC, soma DESC LIMIT ?", (top,)).fetchall()
    con.close()
    return [dict(zip(("fornecedor", "n", "n_com_valor", "soma", "n_orgaos", "de", "ate"), r)) for r in rows]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--resumo", action="store_true")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()
    if not a.resumo:
        print(json.dumps(materializar(), ensure_ascii=False))
    for r in resumo(a.top):
        print(f"{r['n']:3} TAC | {moeda(r['soma'] or 0):>18} ({r['n_com_valor']} c/ valor) | {r['n_orgaos']} órgão(s) | "
              f"{r['de']}→{r['ate']} | {r['fornecedor']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
