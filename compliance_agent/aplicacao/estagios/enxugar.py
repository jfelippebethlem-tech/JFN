"""Tira do documento o TEXTO-MODELO oficial antes de fatiar a perícia (23/12/2026).

Por que ANTES: `sem_linha_repetida` e as outras limpezas agem depois que a fatia fechou em 22 mil caracteres — o rodapé
saía e a fatia ia meio vazia. Como 42% da resposta do modelo é custo fixo por fatia, a economia era ~1% (A/B de 12/12).
Limpando antes, saem MENOS fatias do MESMO tamanho.

Só sai o que `config/pericia_texto_modelo.yaml` lista. Resultado de certidão, validade, valor, data, nome e cargo ficam.
A citação do achado segue conferida no documento ORIGINAL (`periciar.ancorar_achado`)."""
from __future__ import annotations

import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

ENV = "JFN_PERICIA_ENXUGAR"
CONFIG = Path(__file__).resolve().parents[3] / "config" / "pericia_texto_modelo.yaml"
MIN_PEDACO = 30                 # linha menor só sai como CONTINUAÇÃO da linha-modelo que acabou de sair: «setembro de 2022»
                                # sozinho é mês de referência, não amparo legal da assinatura
MIN_REPETIDA = 28               # menor que isto a marca não economiza
REPETIDA = "[↑ repetida]"
_AMPARO = re.compile(r",?\s*conforme\s+hor[áa]rio\s+oficial\s+de\b.*$", re.I)
_VERIFICADOR = re.compile(r"^(informando\s+)?o?\s*c[óo]digo\s+verificador\s+\d+\s+e\s+o\s+c[óo]digo\s+CRC\s+\w+\.?$", re.I)


def ligado() -> bool:
    return os.environ.get(ENV, "0").strip() == "1"


def _n(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(s.split())


@lru_cache(maxsize=1)
def _modelo() -> tuple[str, frozenset, dict]:
    import yaml
    d = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return ("\n".join(_n(p) for p in d["passagens"]), frozenset(_n(x) for x in d["linhas"]),
            {_n(k): tuple(_n(x) for x in v) for k, v in d["nulos"].items()})


def enxugar(texto: str) -> str:
    """O texto sem as linhas-modelo; a última linha diz quantas saíram. Sem nada a tirar, volta igual."""
    linhas, fora = _linhas(texto)
    if not fora:
        return "\n".join(t for t, _, _ in linhas)
    return "\n".join(t for t, _, _ in linhas).rstrip() + f"\n[{fora} linhas de texto-modelo oficial omitidas]"


def localizar(citacao: str, original: str) -> tuple[int, int] | None:
    """(início, fim) no ORIGINAL de uma citação que o modelo fez pulando uma linha retirada. Só a diferença de espaços é
    tolerada, como em `fatos.localizar`; o trecho devolvido é o do original, com a linha que estava no meio."""
    partes = (citacao or "").split()
    if not partes:
        return None
    linhas, fora = _linhas(original)
    if not fora:
        return None
    m = re.search(r"\s+".join(re.escape(p) for p in partes), "\n".join(t for t, _, _ in linhas))
    if not m:
        return None
    pos, ini, fim = 0, None, None
    for t, a, b in linhas:
        if ini is None and m.start() <= pos + len(t):
            ini = a
        if m.end() <= pos + len(t):
            fim = b
            break
        pos += len(t) + 1
    return None if ini is None or fim is None else (ini, fim)


def _linhas(texto: str) -> tuple[list[tuple[str, int, int]], int]:
    """([(linha como vai ao modelo, início, fim no original)], quantas linhas-modelo saíram)."""
    passagens, exatas, nulos = _modelo()
    todos_nulos = tuple(x for v in nulos.values() for x in v)
    saida: list[tuple[str, int, int]] = []
    vistas: set[str] = set()
    fora, cauda = 0, ""         # `cauda` = o pedaço de passagem que acabou de sair
    fim = -1
    for ln in (texto or "").split("\n"):
        ini, fim = fim + 1, fim + 1 + len(ln)
        limpa = " ".join(ln.replace("\u200b", " ").split())
        if "\f" in ln:
            limpa = "\f" + limpa         # quebra de página do PDF
        n = _n(limpa)
        if not n:
            if saida and saida[-1][0] != "":
                saida.append(("", ini, fim))
            continue
        segue = bool(cauda) and f"{cauda} {n}" in passagens
        if segue or (len(n) >= MIN_PEDACO and n in passagens):
            cauda = f"{cauda} {n}" if segue else n
            fora += 1
            continue
        cauda = ""
        if n in exatas or _VERIFICADOR.match(limpa):
            fora += 1
            continue
        if n.startswith(todos_nulos):
            k = next((i for i in range(len(saida) - 1, -1, -1) if saida[i][0]), None)
            if k is not None and any(n.startswith(v) for v in nulos.get(_n(saida[k][0]), ())):
                del saida[k:]
                fora += 1
            fora += 1
            continue
        curta = _AMPARO.sub("", limpa)
        amparo = _n(limpa[len(curta):]).lstrip(", ")
        if amparo and amparo in passagens:
            limpa, cauda = curta, amparo
        if len(limpa) >= MIN_REPETIDA and not re.search(r"\d", limpa):
            if limpa in vistas:
                saida.append((REPETIDA, ini, fim))
                continue
            vistas.add(limpa)
        saida.append((limpa, ini, fim))
    return saida, fora
