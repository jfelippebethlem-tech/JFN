"""Planilha grande em PDF remontada linha a linha, por código (24/12/2026, dono: «ou essas planilhas são inúteis?»).

O texto do PDF solta cada célula numa linha e perde a ligação item ↔ quantidade ↔ preço ↔ total; aqui as palavras voltam à
linha pela posição na página, com TAB entre as células (a citação segue achável no texto original, que ignora espaço).
Medido: orçamento de 1.293 páginas e 4,7 milhões de caracteres = o catálogo de preços inteiro com 780 linhas de item usado.
Linha com número diferente de zero fica SEMPRE, até repetida (a mesma pessoa duas vezes na folha é o que se procura). Sai, contado
e declarado: linha só com zeros, texto sem número já visto igual, bloco longo de texto sem número e o catálogo — mais de
`CATALOGO` linhas seguidas sem nenhuma com dois números (preço de tabela sem quantidade não é item comprado)."""
from __future__ import annotations

import re
from pathlib import Path

VERSAO = "pl-2"
MIN_CHARS = 100_000              # o mesmo piso de `periciar.PLANILHA_MIN_CHARS`: abaixo disso o documento vai inteiro
FRACAO_COM_NUMERO = 0.15         # 25/12/2026: contrato em prosa 0,09; pesquisa e proposta de descrição longa 0,20 a 0,30
ESPACADA = 0.7                   # fração de palavras de UMA letra que faz a página ser de letra espaçada («2 . 5 9 4 , 1 1»)
MARCA = "[PLANILHA REMONTADA POR CÓDIGO"
DESTOAM_MAX = 40
BLOCO_SEM_NUMERO = 60            # linhas seguidas sem número: acima disto é catálogo, e ficam só as pontas
CATALOGO = 1500                  # ~30 páginas; lista de preços de uma proposta é menor que isto
PONTAS = 5
PROVAS = 5                       # contas diferentes, sem «× 1», para dizer que a tabela é quantidade × preço
_RX_NUM = re.compile(r"^(?:R\$)?\s*[-(]?\d[\d.]*(?:,\d+)?\)?\s*%?$")
_RX_SEMPRE = re.compile(r"\b(sub)?total|valor global|cnpj|cpf|lote|raz[aã]o social|fornecedor|licitante|proponente|bdi"
                        r"|vencedor|inabilit|desclassific|recusad|homologad|^=== ", re.I)
_RX_VALOR = re.compile(r"\d[\d.]*,\d{2,4}(?!\d)")            # valor no meio da frase: «Valor Estimado: R$ 24.039,0000»


def linhas(palavras: list) -> list[list[str]]:
    """As palavras de uma página (x0, y0, x1, y1, texto, …) em linhas de células."""
    grupos: list[tuple[float, list]] = []
    for w in sorted(palavras, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        y = (w[1] + w[3]) / 2
        if grupos and abs(grupos[-1][0] - y) <= 0.45 * (w[3] - w[1]):
            grupos[-1][1].append(w)
        else:
            grupos.append((y, [w]))
    out = []
    # só a página inteira decide: numa tabela comum, «1 2 3» na mesma célula são três números
    junta = "" if sum(len(w[4]) == 1 for w in palavras) >= ESPACADA * max(1, len(palavras)) else " "
    for _, g in grupos:
        g.sort(key=lambda w: w[0])
        celulas, fim = [g[0][4]], g[0][2]
        for w in g[1:]:
            if w[0] - fim > 0.55 * (w[3] - w[1]) and celulas[-1] != "R$":
                celulas.append(w[4])
            else:
                celulas[-1] += junta + w[4]
            fim = w[2]
        out.append(celulas)
    return out


def _numeros(celulas: list[str]) -> tuple[int, int]:
    """(quantas células são número, quantas delas diferentes de zero)."""
    n = [c for c in celulas if _RX_NUM.match(c)]
    return len(n), sum(bool(re.search(r"[1-9]", c)) for c in n)


def condensar(paginas: list[list[list[str]]]) -> tuple[str, dict]:
    """(texto, contagem) das linhas de todas as páginas; o que sai em bloco deixa uma marca no lugar."""
    r = {"linhas": 0, "mantidas": 0, "so_zeros": 0, "repetidas": 0, "sem_numero": 0, "catalogo": 0}
    vistas: set[str] = set()
    fica: list[tuple[int, str, int]] = []                    # (página, linha, números diferentes de zero)
    for pag, ls in enumerate(paginas, 1):
        for celulas in ls:
            r["linhas"] += 1
            t = "\t".join(celulas)
            n, uteis = _numeros(celulas)
            if not uteis:
                uteis = int(any(re.search(r"[1-9]", v) for v in _RX_VALOR.findall(t)))
            sempre = bool(_RX_SEMPRE.search(t))
            if n and not uteis and not sempre:
                r["so_zeros"] += 1
            elif not uteis and t in vistas:
                r["repetidas"] += 1
            else:
                fica.append((pag, t, max(uteis, 2 * sempre)))
            vistas.add(t)
    fica = _sem_bloco(fica, CATALOGO, 2, "catalogo", "de catálogo (preço de tabela sem quantidade)", r)
    fica = _sem_bloco(fica, BLOCO_SEM_NUMERO, 1, "sem_numero", "de texto sem número", r)
    out, atual = [], 0
    for pag, t, _ in fica:
        if pag != atual:
            out.append(f"[pág. {pag}]")
            atual = pag
        out.append(t)
    r["mantidas"] = r["linhas"] - sum(r[k] for k in ("so_zeros", "repetidas", "sem_numero", "catalogo"))
    return "\n".join(out), r


def _sem_bloco(ls: list[tuple[int, str, int]], maximo: int, minimo: int, chave: str, nome: str, r: dict) -> list:
    """Troca por uma marca o miolo de cada sequência de mais de `maximo` linhas com menos de `minimo` números."""
    out: list[tuple[int, str, int]] = []
    i = 0
    while i < len(ls):
        j = i
        while j < len(ls) and ls[j][2] < minimo:
            j += 1
        if j - i > maximo:
            fora = ls[i + PONTAS:j - PONTAS]
            r[chave] += len(fora)
            out += ls[i:i + PONTAS]
            out.append((fora[0][0], f"[{len(fora)} linhas {nome}, págs. {fora[0][0]} a {fora[-1][0]}, fora daqui]", minimo))
            out += ls[j - PONTAS:j]
        else:
            out += ls[i:j]
        if j < len(ls):
            out.append(ls[j])
        i = j + 1
    return out


def _valor(c: str) -> float | None:
    c = re.sub(r"R\$|\s", "", c)
    if not re.fullmatch(r"-?\d[\d.]*(,\d+)?", c):
        return None
    if "," in c:
        return float(c.replace(".", "").replace(",", "."))
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", c):
        return float(c.replace(".", ""))
    return float(c) if c.count(".") < 2 else None


def _fecha(v: tuple[float, float, float]) -> bool:
    q, u, t = v
    return abs(q * u - t) <= max(0.05, 0.006 * max(abs(q), abs(u)))


def contas(paginas: list[list[list[str]]], minimo: int = 8, regra: float = 0.9) -> dict:
    """Quantidade × preço = total, conferido em TODAS as linhas. A conta não é suposta: em cada tabela (mesmas colunas, mesmos
    tipos de célula) procura-se o trio de colunas em que ela vale para `regra` das linhas; só então a linha que destoa é
    apontada. {"linhas", "fecham", "destoam": [(página, linha)]}"""
    tabelas: dict[tuple, list] = {}
    for pag, ls in enumerate(paginas, 1):
        for celulas in ls:
            # item em percentual (1,00 % de R$ 159,99) e memória de cálculo (19 x 14 x 0,60) não são quantidade × preço
            if "%" in celulas or sum(c.lower() == "x" for c in celulas) >= 2:
                continue
            v = [_valor(c) for c in celulas]
            tipo = tuple("x" if n is None else "m" if "R$" in c else "d" if "," in c or "." in c else "i"
                         for c, n in zip(celulas, v, strict=True))
            if sum(t != "x" for t in tipo) >= 3:
                tabelas.setdefault(tipo, []).append((pag, "\t".join(celulas), v))
    r: dict = {"linhas": 0, "fecham": 0, "destoam": []}
    for tipo, ls in tabelas.items():
        cols = [i for i, t in enumerate(tipo) if t != "x"][:12]
        melhor: tuple[int, list, list] = (0, [], [])
        for t in cols:
            for i, q in enumerate(cols):
                for u in cols[i + 1:]:
                    if t in (q, u):
                        continue
                    uteis = [x for x in ls if x[2][q] and x[2][u] and x[2][t]]
                    sim = [x for x in uteis if _fecha((x[2][q], x[2][u], x[2][t]))]
                    if len(uteis) < minimo or len(sim) < regra * len(uteis) or len(sim) <= melhor[0]:
                        continue
                    # 25/12/2026: em folha de pagamento, «× 1» e a mesma rubrica repetida pareciam conta (5 alarmes falsos)
                    if len({(x[2][q], x[2][u]) for x in sim if x[2][q] != 1 and x[2][u] != 1}) >= PROVAS:
                        melhor = (len(sim), uteis, [x for x in uteis if x not in sim])
        r["linhas"] += len(melhor[1])
        r["fecham"] += melhor[0]
        r["destoam"] += [(p, t) for p, t, _ in melhor[2]]
    r["destoam"].sort()
    return r


def montar(paginas: list[list[list[str]]]) -> dict | None:
    """{"versao", "texto", "contagem", "contas"} ou None quando o documento não é planilha."""
    todas = [c for ls in paginas for c in ls]
    if not todas or sum(_numeros(c)[0] > 0 for c in todas) < FRACAO_COM_NUMERO * len(todas):
        return None
    texto, r = condensar(paginas)
    k = contas(paginas)
    cab = [f"{MARCA}: {r['mantidas']} de {r['linhas']} linhas, {len(paginas)} páginas. Fora daqui: {r['so_zeros']} linhas só com "
           f"zeros, {r['repetidas']} textos repetidos sem número, {r['sem_numero']} de texto sem número e {r['catalogo']} de "
           "catálogo de preços sem quantidade.]"]
    if k["linhas"]:
        cab.append(f"[Contas conferidas por código em todas as linhas: quantidade × preço = total em {k['fecham']} de "
                   f"{k['linhas']}." + (" Não fecham (pode ser perda, encargo ou arredondamento previsto; conferir):]" if k["destoam"] else "]"))
        cab += [f"pág. {p}: {t}" for p, t in k["destoam"][:DESTOAM_MAX]]
        if (resto := len(k["destoam"]) - DESTOAM_MAX) > 0:
            cab.append(f"[mais {resto} que não fecham]")
    return {"versao": VERSAO, "texto": "\n".join([*cab, texto]), "contagem": r, "contas": k}


def de_office(paginas) -> list[list[list[str]]]:
    return [[[c.strip() for c in ln.split(" | ")] for ln in t.splitlines() if ln.strip()] for t in paginas]


def remontar(pdf: Path, textos: list[str] | None = None) -> dict | None:
    """`textos` (pacote): o texto do E4 por página. A página que veio do Office já tem a linha inteira; a de PDF é remontada."""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        if textos is None:
            return montar([linhas(pg.get_text("words")) for pg in doc])
        if len(textos) != doc.page_count:
            raise ValueError(f"o pacote tem {doc.page_count} páginas e o texto lido, {len(textos)}")
        return montar([de_office([t])[0] if " | " in t else linhas(pg.get_text("words")) for pg, t in zip(doc, textos, strict=True)])


_RX_PAG = re.compile(r"^(?:\[pág\. (\d+)\]$|pág\. (\d+): )", re.M)


def pagina_em(texto: str, pos: int) -> int | None:
    """A página do documento de um ponto do texto remontado (`pos` contado do texto que contém a MARCA)."""
    if (ini := texto.find(MARCA)) < 0 or pos < ini:
        return None
    fim_linha = texto.find("\n", pos)
    achadas = _RX_PAG.findall(texto[ini:fim_linha if fim_linha > 0 else len(texto)])
    return int(achadas[-1][0] or achadas[-1][1]) if achadas else 1
