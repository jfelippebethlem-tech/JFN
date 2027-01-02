# -*- coding: utf-8 -*-
"""Leitura comum do EXTRATO de contrato e de termo aditivo publicado no Diário Oficial do Estado (`publicacoes_doerj`, desde 2021).

O jornal traz os rótulos com letras espaçadas («I N S T R U M E N TO», «A S S I N AT U R A», «0 5 / 08 / 2 0 2 6») e cola um extrato no outro. Aqui cada extrato vai do seu
«INSTRUMENTO:» ao «Id:», ao primeiro rótulo repetido ou ao título de outro órgão, o que vier antes. A busca usa o índice de texto (`fts_doerj`): não percorre a tabela.
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent.padroes import _pagamento_comum as C


def _espacado(rotulo: str) -> str:
    return r"\s*(?:- )?".join({"Ç": "[ÇC]", "Ê": "[ÊE]", "É": "[ÉE]"}.get(x, x) for x in rotulo if x != " ")


_ROTULOS = {"INSTRUMENTO": "INSTRUMENTO", "ESPÉCIE": "INSTRUMENTO", "PARTES": "PARTES", "OBJETO": "OBJETO", "PRAZO": "PRAZO", "VIGÊNCIA": "VIGÊNCIA", "VALOR": "VALOR", "FUNDAMENTO": "FUNDAMENTO",
            "FUNDAMENTAÇÃO": "FUNDAMENTO", "PROCESSO": "PROCESSO", "DATA DA ASSINATURA": "ASSINATURA", "DATA DE ASSINATURA": "ASSINATURA", "DATA ASSINATURA": "ASSINATURA", "ASSINATURA": "ASSINATURA"}
_RX_ROTULO = re.compile(r"(?<![A-Za-zÀ-ú])(?:" + "|".join(f"(?P<r{i}>{_espacado(r)})" for i, r in enumerate(_ROTULOS)) + r")(?P<resto>(?: (?:d[aeo]s? )?[A-ZÀ-Úa-zà-ú ]{1,25})?)\s*:")
_NOMES = list(_ROTULOS.values())
_FIM = re.compile(r"\bId\s*:\s*\d|Secretaria de Estado [^.:]{3,70} SECRETARIA DE ESTADO|(?<=[.\d] )SECRETARIA DE ESTADO|ADMINISTRA[ÇC][ÃA]O VINCULADA|\bE\s*X\s*T\s*R\s*AT\s*O|\bA\s?V\s?I\s?S\s?O\b|D\s?E\s?S\s?PA\s?C\s?H\s?O")
_RX_DATA = re.compile(r"\d{1,2}/\d{1,2}/\d{4}|\d{1,2}[º°o]?\s+de\s+[A-Za-zç]+\s+de\s+\d{4}")
_RX_DURACAO = re.compile(r"(\d{1,3})\s*(?:\([^)]{2,40}\)\s*)?(dias?|m[eê]s(?:es)?|anos?)\b", re.I)
_RX_CONTRATO = re.compile(r"contrato\b[^0-9]{0,45}?(\d{1,4})\s*/\s*(?:[A-Za-z ]{1,12}/\s*)?(20\d\d)", re.I)
_RX_PROCESSO = re.compile(r"(\d{6})\s*/\s*(\d{6})\s*/\s*(20\d\d)")
_RX_TERMO = re.compile(r"aditivo|aditamento|apostila|\bprorroga", re.I)
_ORDINAIS = {"primeiro": 1, "segundo": 2, "terceiro": 3, "quarto": 4, "quinto": 5, "sexto": 6, "setimo": 7, "oitavo": 8}


def limpar(texto: str) -> str:
    """Uma linha só, sem a hifenização da coluna."""
    return re.sub(r"\s+", " ", re.sub(r"(?<=[a-zà-ú])-\s+(?=[a-zà-ú])", "", texto or ""))


def data(s: str | None) -> date | None:
    """Primeira data de `s`, em número ou por extenso."""
    m = _RX_DATA.search(s or "")
    if not m:
        return None
    if "/" in m[0]:
        return C.data_br(m[0])
    d, mes, ano = re.split(r"\s+de\s+", m[0])
    return C.data_ymd(ano, C.mes_num(mes), re.sub(r"\D", "", d))


def dias(s: str | None) -> int | None:
    """A primeira duração escrita em `s`, em dias corridos."""
    m = _RX_DURACAO.search(s or "")
    return round(int(m[1]) * {"d": 1, "m": 30.44, "a": 365}[m[2][0].lower()]) if m else None


def _campos(bloco: str) -> tuple[dict[str, str], str]:
    """({rótulo: texto}, o bloco até onde é deste extrato). Rótulo repetido é começo de outro extrato."""
    out, ms, fim = {}, list(_RX_ROTULO.finditer(bloco)), len(bloco)
    for k, m in enumerate(ms):
        nome = _NOMES[next(i for i in range(len(_NOMES)) if m[f"r{i}"])]
        if nome in out and nome != "VALOR" and not (nome in ("PRAZO", "VIGÊNCIA") and m["resto"].strip()):
            fim = m.start()
            break
        if nome not in out:
            out[nome] = bloco[m.end():ms[k + 1].start() if k + 1 < len(ms) else len(bloco)].strip(" .;")
    return out, bloco[:fim]


def _ordinal(cab: str) -> int | None:
    if m := re.search(r"\b(\d{1,2})\s*[º°ª]", cab):
        return int(m[1])
    return next((n for p, n in _ORDINAIS.items() if p in C.norm(cab)), None)


def _processo(campos: dict[str, str], bloco: str) -> str | None:
    for s in (campos.get("PROCESSO", "") or campos.get("FUNDAMENTO", ""), bloco):
        if m := _RX_PROCESSO.search(re.sub(r"(?<=\d)\s+(?=\d)", "", s)):      # o jornal espaça os algarismos
            return f"SEI-{m[1]}/{m[2]}/{m[3]}"
    return None


def extratos(texto: str) -> list[dict]:
    """Os extratos da publicação: {cabecalho, contrato, termo, ordinal, partes, valor, assinatura, processo, campos, texto}. Função pura."""
    t = limpar(texto)
    inicios = [m.start() for m in _RX_ROTULO.finditer(t) if _NOMES[next(i for i in range(len(_NOMES)) if m[f"r{i}"])] == "INSTRUMENTO"]
    out = []
    for a, b in zip(inicios, [*inicios[1:], len(t)]):
        bloco = t[a:min(b, a + 4000)]
        if f := _FIM.search(bloco, 20):
            bloco = bloco[:f.start()]
        campos, bloco = _campos(bloco)
        cab = campos.get("INSTRUMENTO", "")
        n = _RX_CONTRATO.search(cab)
        ps = _processo(campos, bloco)
        v = re.search(r"R\$\s*(" + C.MOEDA + ")", campos.get("VALOR", ""))
        out.append({"cabecalho": cab, "contrato": f"{int(n[1])}/{n[2]}" if n else None, "termo": bool(_RX_TERMO.search(cab) or re.search("prorroga[çc]", campos.get("OBJETO", "")[:150], re.I)), "ordinal": _ordinal(cab), "partes": campos.get("PARTES", ""),
                    "valor": C.num(v[1]) if v else None, "assinatura": data(re.sub(r"(?<=[\d/])\s+(?=[\d/])", "", campos.get("ASSINATURA", "")[:45])),
                    "processo": ps, "campos": campos, "texto": bloco})
    return out


def publicados(con, consulta: str):
    """Extratos das publicações que casam a `consulta` do índice de texto; cada um com `publicado` (date), `orgao` e `id_publicacao`."""
    for i, d, orgao, texto in con.execute("SELECT p.id, p.data_publicacao, p.orgao, p.texto FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid WHERE fts_doerj MATCH ?", (consulta,)):
        for x in extratos(texto):
            yield {**x, "publicado": date.fromisoformat(str(d)[:10]), "orgao": orgao or "", "id_publicacao": i}


def ultimos(xs) -> list[dict]:
    """Um extrato por contrato, termo, assinatura e órgão: o republicado corrige o anterior."""
    por = {}
    for x in sorted(xs, key=lambda x: x["publicado"]):
        por[(x["contrato"], x["termo"], x["ordinal"], x["assinatura"], re.sub(r"\W", "", C.norm(x["partes"]))[:35])] = x
    return list(por.values())


def assinatura_plausivel(x: dict) -> bool:
    """Assinatura depois da publicação, ou seis meses antes dela, é data errada no extrato."""
    return not x.get("publicado") or 0 <= (x["publicado"] - x["assinatura"]).days <= 180


_EMPRESA = re.compile(r"\bL\s*T\s*-?\s*D\s*A\b|\bS\s*[/.]\s*A\b|LIMITADA|EIREL|\bEPP\b|\bME\b|CNPJ|CONS[ÓO]RCIO|COOPERATIVA|GET[ÚU]LIO VARGAS", re.I)


def partes_publicas(partes: str) -> str:
    """As partes, se o contratado traz tipo de empresa; nome de pessoa física não sai."""
    return partes[:160] if _EMPRESA.search(partes) else "contratado sem tipo de empresa no extrato (nome omitido)"


def e_empresa(partes: str) -> bool:
    return bool(_EMPRESA.search(partes))


_GENERICO = set("ltda eireli epp empresa companhia servicos servico comercio representacoes distribuicao distribuidora importacao construcao construcoes construtora civil engenharia manutencao conservacao instalacoes refrigeracao "
                "consultoria assessoria empresarial gestao solucoes tecnologia informatica industria recuperacao judicial consorcio estado rio janeiro secretaria fundacao instituto departamento geral estadual publica publicas".split())


def mesmo_contrato(a: dict, b: dict) -> bool:
    """Mesmo número e mesmo processo, ou 75% das palavras próprias das partes (órgão e empresa) em comum, duas ao menos: o número se repete em cada órgão."""
    if a["contrato"] != b["contrato"]:
        return False
    x, y = _proprias(a["partes"]), _proprias(b["partes"])
    return bool(a["processo"]) and a["processo"] == b["processo"] or len(x & y) >= 2 and len(x & y) >= 0.75 * min(len(x), len(y))


def _proprias(partes: str) -> set[str]:
    return {p for p in re.findall(r"[a-z0-9]{3,}", re.sub(r"(?<=[a-z])- (?=[a-z])", "", C.norm(partes))) if p not in _GENERICO and p not in ("dos", "das", "por", "pela", "cnpj", "sob", "inscrita")}
