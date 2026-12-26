# -*- coding: utf-8 -*-
"""Telas impressas do SIAFE-Rio juntadas nos autos (OB, NL, PD, NE, NR, GD) → fatos por CÓDIGO, com citação literal.

26/12/2026, dono: «determinístico». As telas têm rótulos fixos; o leitor por IA deixava de fora parte do valor, das datas
e dos documentos ligados. Aqui cada campo sai pelo rótulo, com a posição no texto; o que não casa não é inventado.
`completa` = número, emissão e valor lidos, com o valor igual ao extenso quando a tela o traz. Só documento feito
inteiramente de telas completas pode dispensar a leitura por IA (`so_telas`)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MOTOR = "codigo:telas_siafe@1"
_NOME = {"OB": "ordem bancária", "NL": "nota de liquidação", "PD": "programação de desembolso", "NE": "nota de empenho",
         "NR": "nota de reserva", "GD": "guia de devolução"}
_RX_INICIO = re.compile(r"Governo do Estado do Rio de Janeiro[ \t]*\n\s*(?P<titulo>[^\n]+)")
_TIPOS = (("OB", re.compile(r"Ordem Banc", re.I)), ("NL", re.compile(r"Nota de Liquida", re.I)),
          ("PD", re.compile(r"Programa\S+ de Desembolso", re.I)), ("NE", re.compile(r"Nota de Empenho", re.I)),
          ("NR", re.compile(r"Nota de Reserva", re.I)), ("GD", re.compile(r"Guia (?:de )?Devolu", re.I)))
_RX_FIM = re.compile(r"SIAFE-Rio\s*/\s*SEFAZ")
_DOC, _DIA, _REAIS = r"20\d\d{t}\d{{5}}", r"\d{1,2}(?:/\d{1,2}/(?:20)?|-\d{1,2}-20)\d\d(?!\d)", r"\d{1,3}(?:\.\d{3})*,\d\d(?!\d)"
_FOLGA = 160                                     # do fim da última tela ao fim do documento (página, carimbo do SEI)


@dataclass
class Tela:
    tipo: str
    inicio: int
    fim: int
    campos: dict[str, str] = field(default_factory=dict)
    fatos: list[dict] = field(default_factory=list)
    completa: bool = False


def _letras(t: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFKD", t.lower()) if c.isascii() and c.isalpha())
    return re.sub(r"^hum", "um", t)


_U = ("", "um", "dois", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze", "treze", "quatorze",
      "quinze", "dezesseis", "dezessete", "dezoito", "dezenove")
_D = ("", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa")
_C = ("", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos", "novecentos")


def _grupo(n: int) -> str:
    if n == 100:
        return "cem"
    dez = [_U[n % 100]] if n % 100 < 20 else [_D[n % 100 // 10], _U[n % 10]]
    return "e".join(x for x in [_C[n // 100], *dez] if x)


def extenso_confere(numero: str, extenso: str) -> bool:
    """O extenso da tela sai com as letras separadas e sem o espaço entre palavras («C e n t o e d o i s m i l»): em vez de
    lê-lo, escreve-se o número e comparam-se as letras."""
    inteiro, cent = numero.replace(".", "").split(",")
    n, partes = int(inteiro), []
    for escala, um, muitos in ((10**9, "bilhao", "bilhoes"), (10**6, "milhao", "milhoes"), (10**3, "mil", "mil"), (1, "", "")):
        g, n = divmod(n, escala)
        if g:
            partes.append(_grupo(g) + (um if g == 1 else muitos))
    dito = _letras(extenso)
    reais = "e".join(partes)
    c = f"{_grupo(int(cent))}centavo{'s' if int(cent) > 1 else ''}" if int(cent) else ""
    moeda = "real" if int(inteiro) == 1 else "reais"
    formas = [f"{reais}{de}{moeda}" for de in ("", "de")] if reais else [""]
    return dito in {f + ("e" if f and c else "") + c for f in formas}


def _mes_na_frente(tela: str) -> bool | None:
    """Parte das telas sai em inglês («7/22/26 10:10 AM»). None = datas que não deixam decidir."""
    datas = re.findall(r"(?<![\d/])(\d{1,2})/(\d{1,2})/\d\d(?![\d/])", tela)
    if any(int(b) > 12 for _a, b in datas) or re.search(r"\d:\d\d(?::\d\d)? ?[AP]M\b", tela):
        return None if any(int(a) > 12 for a, _b in datas) else True
    return True if any(len(a) < 2 or len(b) < 2 for a, b in datas) else False


def _dia(s: str, mes_na_frente: bool | None) -> str | None:
    a, b, ano = re.split("[/-]", s)
    if len(ano) == 2 and mes_na_frente is None:
        return None
    d, m = (b, a) if len(ano) == 2 and mes_na_frente else (a, b)
    return f"{int(d):02d}/{int(m):02d}/{ano if len(ano) == 4 else '20' + ano}" if 1 <= int(m) <= 12 and 1 <= int(d) <= 31 else None


def _ler_tela(texto: str, t: Tela, titulo: str) -> None:
    corpo = texto[t.inicio:t.fim]
    nome, mes_na_frente = _NOME[t.tipo], _mes_na_frente(corpo)

    def grava(campo: str, tipo: str, valor: str, desc: str, a: int, b: int) -> None:
        b = min(b, a + 300)
        while corpo[a].isspace():
            a += 1
        cit = re.split(r"[\0\f]", corpo[a:b])[0].rstrip()       # não atravessa página nem cópia apagada
        if not cit or (len(cit) < b - a and re.search(r"\0|\f", corpo[a:b]) and valor):
            return
        t.campos.setdefault(campo, valor or cit)
        t.fatos.append({"tipo": tipo, "valor": valor, "descricao": desc, "citacao": cit, "inicio": t.inicio + a,
                        "fim": t.inicio + a + len(cit)})

    m = re.search(rf"(?:^|\n)(?P<ug>(?:\d ?){{6}}) ?- [^\n]*\n(?:[^\n]*\n){{0,3}}?\s*(?P<n>{_DOC.format(t=t.tipo)})\s+(?P<d>{_DIA})", corpo[:1500])
    m = m or re.search(rf"\n(?P<ug>\d{{6}}) ?- [^\n]*?\s(?P<n>{_DOC.format(t=t.tipo)})\s+(?P<d>{_DIA})", corpo[:1500])
    if not m:
        return
    num, de, ug = m["n"], f"{nome} {m['n']}", m["ug"].replace(" ", "")
    grava("numero", t.tipo.lower(), num, f"{titulo} nº {num}, UG {ug}", m.start("ug"), m.end("n"))
    t.campos["ug"] = ug

    def data(campo: str, s: str, desc: str, a: int, b: int) -> None:
        if d := _dia(s, mes_na_frente):
            grava(campo, "data", d, desc, a, b)

    data("emissao", m["d"], f"data de emissão da {de}", m.start("n"), m.end("d"))
    ini = m.end()
    corte = re.compile(r"\n(?:Detalhamento|Classifica\S+|I ?t ?e ?n ?s)[ \t]*\n").search(corpo, ini)
    cab = corpo[ini:corte.start() if corte else ini + 900]
    ok_valor = False
    if t.tipo == "NL":
        if v := re.search(rf"Valor Bruto\s+Valor L\S+quido\s+(?P<b>-?{_REAIS})\s+(?P<l>-?{_REAIS})", cab):
            grava("valor", "valor", v["b"], f"valor bruto da {de}", ini + v.start(), ini + v.end("b"))
            grava("liquido", "valor", v["l"], f"valor líquido da {de}", ini + v.start(), ini + v.end())
            ok_valor = True
    elif v := re.search(rf"\nValor(?! por)\s+(?P<x>(?:(?!{_REAIS})[^\n]*\n){{0,4}}?)\s*(?P<v>{_REAIS})(?:\s*\((?P<y>[^)]*)\))?", cab):
        ext = v["y"] or v["x"]
        if t.tipo in ("GD", "NR"):               # sem extenso: entre o rótulo e o valor vêm outros campos; vale o único do bloco
            ext = "" if len(set(re.findall(_REAIS, cab))) == 1 else "?" + ext + "x"
        ok_valor = not _letras(ext) or extenso_confere(v["v"], ext)
        if ok_valor:
            grava("valor", "valor", v["v"], f"valor da {de}", ini + v.start(), ini + v.end("v"))

    def rotulo(rx: str, campo: str, tipo: str, desc: str, valor=None, so_primeiro: bool = True) -> None:
        for r in re.finditer(rx, corpo):
            v = valor(r) if valor else r["v"]
            if v is not None:
                grava(campo, tipo, v, desc, r.start("r") if "r" in r.re.groupindex else r.start(), r.end("v"))
            if so_primeiro:
                break

    for alvo, rots in (("NL", r"Nota Liquida\S+|N\S+mero da NL"), ("NE", r"Nota de Empenho|N\S+mero da NE"),
                       ("PD", r"Programa\S+ de Desembolso\s*\n\s*Documento"), ("OB", r"Ordem Banc\S+"), ("NR", r"Nota de Reserva")):
        if alvo != t.tipo:
            rotulo(rf"\n(?P<r>(?:{rots})\s*\n\s*)(?:\d{{6}}\.)?(?P<v>{_DOC.format(t=alvo)})", alvo.lower(), alvo.lower(),
                   f"{_NOME[alvo]} ligada à {de}", so_primeiro=False)
    if r := re.search(rf"\n(?P<r>Tipo de (?:Altera\S+|Empenho)\s*\n(?:[^\n]*\n){{0,8}}?)\s*(?P<v>{_DOC.format(t=t.tipo)})", corpo[ini:ini + 900]):
        if r["v"] != num:
            grava("alterada", t.tipo.lower(), r["v"], f"documento que a {de} altera", ini + r.start("r"), ini + r.end("v"))
    for rot in ("Favorecido", "Credor"):
        r = re.search(rf"\n{rot}\s*\n(?:Domic\S+ Banc\S+[ \t]*\n(?:Destino\s*\n)?|Domic\S+ Banc\S+ ?Destino\s*\n)?\s*(?P<c>\d{{14}}|\d{{11}}|[A-Z]{{2}}\d+|\d{{6}}) ?- ?(?P<n>[^\n]+)", corpo)
        if r and rot.lower() not in t.campos:
            cnpj = len(r["c"]) == 14
            c = r["c"]
            t.campos["codigo_" + rot.lower()] = c
            # CPF não vira fato: cita-se só o nome
            grava(rot.lower(), "cnpj" if cnpj else "objeto", f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if cnpj else r["n"].strip(),
                  f"{rot.lower()} da {de}", r.start("n") if len(c) == 11 else r.start("c"), r.end("n"))
    for rot, campo, desc in ((r"Data de\s+Envio", "envio", "data de envio ao banco"), (r"Data de\s+retorno", "retorno", "data de retorno do banco"),
                             (r"Data de\s+Programa\S+", "programada", "data programada do pagamento")):
        rotulo(rf"\n(?P<r>{rot}\s*\n\s*)(?P<v>{_DIA})", campo, "data", f"{desc} da {de}", lambda r: _dia(r["v"], mes_na_frente))
    rotulo(r"\n(?P<r>Status de Envio\s*\n)(?P<v>(?!Data)[^\n]+)", "status", "condicao", f"status de envio da {de}")
    rotulo(r"\n(?P<r>Status Complementar\s*\n)(?P<v>(?!Detalhamento)[^\n]+)", "status", "condicao", f"situação da {de}")
    rotulo(r"\n(?P<r>Retorno\s*\n)(?P<v>(?!Programa|Observa|Emitido)[^\n]+(?:\n(?!Programa|Observa|Emitido|Documento)[^\n]+){0,3})", "motivo_retorno",
           "condicao", f"retorno do banco para a {de}", lambda r: re.sub(r"\s+", " ", r["v"]).strip())
    rotulo(r"\n(?P<r>Compet\S+ncia\s*\n)(?P<v>\d{2}/20\d\d)[ \t]*\n", "competencia", "data", f"competência da {de}")
    rotulo(r"\n(?P<r>Contrato\s*\n)(?P<v>(?!0+ ?-)\d{6,} ?- ?[^\n]+)", "contrato", "contrato", f"contrato indicado na {de}")
    rotulo(r"\n(?P<r>Natureza\s*\n)(?P<v>\d{6} ?- ?[^\n]+)", "natureza", "objeto", f"natureza da despesa da {de}")
    rotulo(r"\n(?P<r>Mod\. Licita\S+\s*\n)(?P<v>\d\d ?- ?[^\n]+(?:\n(?!Emb)[^\n]+)?)", "modalidade", "condicao", f"modalidade de licitação da {de}",
           lambda r: re.sub(r"\s+", " ", r["v"]).strip())
    rotulo(r"\n(?P<r>Processo\s*\n)(?P<v>(?:SEI ?-?\s*)?\d[\d./\s-]{8,28}\d)(?=[ \t]*\n)", "processo", "objeto", f"processo indicado na {de}",
           lambda r: re.sub(r"\s+", "", r["v"]))
    rotulo(r"\n(?P<r>Observa\S+[ \t]*\n)(?P<v>(?!Emitido|Registro|Impresso)[^\n]+(?:\n(?!Emitido/|Impresso por|Registro de Envio|SIAFE-Rio|Produtos\b)[^\n]+){0,8})",
           "observacao", "objeto", f"observação da {de}", lambda r: "")
    rotulo(r"\n(?P<r>Emb\. Legal[ \t]*\n)(?P<v>[^\n]+(?:\n(?!Origem|Data Entrega|Local Entrega)[^\n]+){0,8})", "base_legal", "justificativa",
           f"embasamento legal da {de}", lambda r: "")
    rotulo(r"(?P<r>DOCUMENTO ANULADO EM:?\s*)(?P<v>[^\n]+)", "anulado", "ato", f"anulação da {de}")
    rotulo(rf"\n(?P<r>Emitido/contabilizado por [^\n]+? em\s+)(?P<v>{_DIA})", "contabilizada", "data", f"emissão e contabilização da {de}",
           lambda r: _dia(r["v"], mes_na_frente))
    t.completa = ok_valor and "emissao" in t.campos and "numero" in t.campos     # sem número não se sabe de que documento é
    if t.completa:
        _sobras(corpo, t)


_RX_NUMERO = re.compile(rf"{_REAIS}|(?<![\d/]){_DIA}|(?<![A-Z\d])20\d\d[A-Z]{{2}}\d{{5}}(?!\d)")
_RX_SECAO = re.compile(r"^(I ?t ?e ?n ?s|Cronograma|Saldo Dota\S+|Documentos Comprobat\S+|Reten\S+|Pagamentos|Detalhamento|Classifica\S+|Produtos|"
                       r"Registro de Envio|Programa\S+ de Desembolso|Observa\S+|Identifica\S+)[ \t]*$")


def _sobras(corpo: str, t: Tela) -> None:
    """Tabelas da tela (itens, retenções, documentos comprobatórios, cronograma, saldo): cada linha com valor, data ou número de
    documento que nenhum campo citou entra num bloco literal, com o nome da seção. Assim nada da tela se perde."""
    coberto = [(f["inicio"] - t.inicio, f["fim"] - t.inicio) for f in t.fatos]
    ja = {m[0] for a, b in coberto for m in _RX_NUMERO.finditer(corpo[a:b])}
    secao, bloco, pos = "", None, 0

    def fecha() -> None:
        nonlocal bloco
        if bloco and bloco[2]:
            cit = corpo[bloco[0]:bloco[1]].strip()
            a = corpo.index(cit, bloco[0])
            t.fatos.append({"tipo": "valor" if re.search(_REAIS, cit) else "data" if re.search(_DIA, cit) else "objeto", "valor": "",
                            "descricao": f"{bloco[3] or 'demais campos'} da {_NOME[t.tipo]} {t.campos['numero']}", "citacao": cit,
                            "inicio": t.inicio + a, "fim": t.inicio + a + len(cit)})
        bloco = None

    for ln in corpo.splitlines(keepends=True):
        a, pos = pos, pos + len(ln)
        limpa = ln.strip()
        nova = bool(_RX_SECAO.match(limpa))
        # CPF, cópia apagada e quem imprimiu não entram em citação
        if nova or "\0" in ln or "\f" in ln or re.search(r"(?<!\d)\d{11}(?!\d)|^Impresso por|SIAFE-Rio", limpa):
            fecha()
        if nova:
            secao = re.sub(r"(?<=\w) (?=\w\b)", "", limpa) if limpa.startswith("I t") else limpa
        if "\0" in ln or "\f" in ln or re.search(r"(?<!\d)\d{11}(?!\d)|^Impresso por|SIAFE-Rio", limpa) or len(limpa) > 280:
            continue
        if bloco and pos - bloco[0] > 290:
            fecha()
        falta = any(m[0] not in ja for m in _RX_NUMERO.finditer(ln))
        bloco = [bloco[0], pos, bloco[2] or falta, secao] if bloco else [a, pos, falta, secao]
    fecha()


def _apagar_copias(texto: str) -> str:
    """Mesmo tamanho, com as cópias em prefixo de cada página trocadas por NUL (não casa com rótulo nem com espaço). Até
    26/12/2026 o PDF que a casa montava do texto (`sei/pdf_texto.py`) saía com a página escrita várias vezes, cada cópia cortada num
    ponto e seguida do começo da página: lida assim, uma OB ganhava a PD de outra. A última cópia é a inteira."""
    out = []
    for pg in texto.split("\f"):
        cab = re.match(r"\s*\S[\s\S]{40,}?(?=\n)", pg)             # as primeiras linhas, até passar de 40 caracteres
        ini = [m.start() for m in re.finditer(re.escape(cab[0].strip()), pg)] if cab else []
        k = 0                                    # avança enquanto o que há daqui ao próximo recomeço for o começo dele
        while prox := next((n for n in range(k + 1, len(ini))
                            if " ".join(pg[ini[n]:].split()).startswith(" ".join(pg[ini[k]:ini[n]].split()))), None):
            k = prox
        if k:
            pg = pg[:ini[0]] + "\0" * (ini[k] - ini[0]) + pg[ini[k]:]
        out.append(pg)
    return "\f".join(out)


def telas(texto: str) -> list[Tela]:
    """As telas do SIAFE de um documento, na ordem. Relatório, contrato e outras impressões do sistema não entram."""
    texto = _apagar_copias(texto)
    ms = list(_RX_INICIO.finditer(texto))
    out = []
    for i, m in enumerate(ms):
        tipo = next((k for k, rx in _TIPOS if rx.match(m["titulo"].strip())), None)
        limite = ms[i + 1].start() if i + 1 < len(ms) else len(texto)
        pes = list(_RX_FIM.finditer(texto, m.end(), limite))
        if tipo is None or not pes:
            continue
        t = Tela(tipo, m.start(), limite)
        _ler_tela(texto, t, re.sub(r"\s+", " ", m["titulo"]).strip())
        out.append(t)
    return out


def so_telas(texto: str, ts: list[Tela] | None = None) -> bool:
    """O documento é só telas completas: nada antes, entre ou depois delas que ainda precise ser lido."""
    ts = telas(texto) if ts is None else ts
    texto = _apagar_copias(texto).replace("\0", " ")
    if not ts or not all(t.completa for t in ts):
        return False
    if len(re.sub(r"\s", "", texto[:ts[0].inicio])) > _FOLGA or any(a.fim != b.inicio for a, b in zip(ts, ts[1:])):
        return False
    return all(len(re.sub(r"\s", "", texto[[*_RX_FIM.finditer(texto, t.inicio, t.fim)][-1].end():t.fim])) <= _FOLGA for t in ts)


def fatos(texto: str, ts: list[Tela] | None = None) -> list[dict]:
    """Os fatos das telas completas, sem repetir o que a mesma tela impressa duas vezes diz igual."""
    vistos, out = set(), []
    for t in telas(texto) if ts is None else ts:
        for f in t.fatos if t.completa else []:
            k = (f["tipo"], f["valor"], f["descricao"], f["citacao"])
            if k not in vistos:
                vistos.add(k)
                out.append({**f, "motor": MOTOR})
    return out
