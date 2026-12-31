"""Roda todos os detectores de `compliance_agent/padroes/` (ou um, com --id) e grava `data/padroes/<id>.json`.

Contrato em docs/PADROES-DE-IRREGULARIDADE.md. Uso: nice -n 19 .venv/bin/python -m tools.padroes_varrer [--id X] [--limite N]
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import pkgutil
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
SAIDA = RAIZ / "data" / "padroes"


def ids() -> list[str]:
    import compliance_agent.padroes as pac
    return sorted(m.name for m in pkgutil.iter_modules(pac.__path__) if not m.name.startswith("_"))


def ultima(i: str) -> tuple[float, float]:
    """(quando saiu, quantos segundos levou) da última rodada do detector; (0, 0) se nunca rodou."""
    f = SAIDA / f"{i}.json"
    if not f.exists():
        return 0.0, 0.0
    try:
        seg = float(json.loads(f.read_text(encoding="utf-8")).get("segundos") or 0)
    except (ValueError, OSError):
        seg = 0.0
    return f.stat().st_mtime, seg


VALE_DO_MAIOR_S = 7 * 86400


def pastas_locais() -> int:
    try:
        return sum(1 for _ in os.scandir(RAIZ / "data" / "sei_arquivo"))
    except OSError:
        return 0


def pastas_lidas(d: dict) -> int:
    """De quantas pastas do acervo saiu este resultado."""
    cob, funil = d.get("cobertura"), d.get("funil")
    return max(d.get("acervo_pastas") or 0, (cob.get("pastas") or 0) if isinstance(cob, dict) else 0,
               (funil.get("processos") or 0) if isinstance(funil, dict) else 0)


def cobertura() -> dict[str, int]:
    """{regra: pastas lidas} dos resultados deste nó; o ilegível fica de fora."""
    out = {}
    for i in ids():
        try:
            out[i] = pastas_lidas(json.loads((SAIDA / f"{i}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def sobrepostos(la: dict[str, int]) -> list[str]:
    """Regras cujo resultado no outro nó (`la`) saiu de um acervo bem menor que o daqui, com o daqui ainda dentro da semana."""
    return [i for i, n in cobertura().items() if i in la and n > 1.2 * la[i] and time.time() - ultima(i)[0] <= VALE_DO_MAIOR_S]


def de_acervo_maior(i: str, aqui: int) -> bool:
    """A saída que está lá veio, há menos de 7 dias, de um acervo bem maior que o deste nó? 31/12/2026: a varredura do it-campo (34.953
    pastas) achou a nota 402 paga duas vezes (SEI-300001/003854/2026) e, 80 min depois, o rodízio de reserva da VM-1 (16.594) gravou zero."""
    f = SAIDA / f"{i}.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        velha = time.time() - f.stat().st_mtime > VALE_DO_MAIOR_S
    except (OSError, ValueError):
        return False
    return not velha and pastas_lidas(d) > 1.2 * aqui


def rodizio(orcamento_s: float, todos: list[str] | None = None) -> list[str]:
    """Detectores desta rodada (19/11/2026: os 25 juntos levam ~5,2 h — não cabem numa tarefa do despachante): o de saída
    mais velha (ou nunca rodado) primeiro; entra enquanto a duração da última vez couber no que sobra. O primeiro entra
    sempre — senão um detector mais longo que o orçamento nunca rodaria. Fica de fora o que um acervo maior já varreu."""
    aqui = pastas_locais()
    est = {i: ultima(i) for i in (todos if todos is not None else ids()) if not de_acervo_maior(i, aqui)}
    escolha, resta = [], orcamento_s
    for i in sorted(est, key=lambda i: est[i][0]):
        if not escolha or est[i][1] <= resta:
            escolha.append(i)
            resta -= est[i][1]
    return escolha


_RX_ONDE = re.compile(r"doc \d+|sei:?\s?\d+|(?:SEI-?)?\d{6}/\d{6}/\d{4}|\b\d{7,9}\b", re.I)


# o que distingue um ato do outro com a mesma frase: a nota de empenho, a data da assinatura ou um valor de R$ 10 mil para cima
_RX_IDENTIDADE = re.compile(r"20\d\dNE\d+|assinado (?:em )?\d|R\$ ?\d{2,3}(?:\.\d{3})+,\d\d|R\$ ?\d(?:\.\d{3}){2,},\d\d")


def marcar_repetidos(achados: list[dict]) -> int:
    """Quantos fatos diferentes há nos achados. 27/12/2026: o mesmo termo ou empenho volta em cada processo que paga o contrato.
    Nenhum achado sai da lista (o parecer procura pelo processo): o repetido ganha `repete` com o primeiro. O fato é o `fato` que
    o detector declara ou, sem ele, a mesma prova, com o mesmo credor e órgão, desde que ela traga algo que identifique o ato;
    frase-padrão igual em TACs diferentes (medido em `cobrado_igual_a_propria_cotacao`) não é o mesmo fato."""
    vistos: dict[tuple, str] = {}
    for n, a in enumerate(achados):
        proc, prova = str(a.get("processo") or ""), _RX_ONDE.sub("#", str(a.get("prova") or ""))
        if a.get("fato"):
            chave = ("fato", a["fato"])
        elif _RX_IDENTIDADE.search(prova):
            chave = (proc.removeprefix("SEI-")[:6], str(a.get("credor") or ""), " ".join(prova.split()))
        else:
            chave = ("único", n)
        if chave in vistos:
            a["repete"] = vistos[chave]
        else:
            vistos[chave] = proc
    return len(vistos)


def rodar(id_: str, limite: int | None = None) -> dict:
    mod = importlib.import_module(f"compliance_agent.padroes.{id_}")
    t0 = time.time()
    r = mod.varrer(limite=limite)
    r["segundos"] = round(time.time() - t0, 1)
    r["acervo_pastas"] = pastas_locais()
    r["fatos_distintos"] = marcar_repetidos([a for a in r.get("achados") or [] if isinstance(a, dict)])
    SAIDA.mkdir(parents=True, exist_ok=True)
    tmp = SAIDA / f"{id_}.json.tmp"
    tmp.write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(SAIDA / f"{id_}.json")
    return r


def mem_disponivel_gb() -> float:
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemAvailable:"):
                return int(ln.split()[1]) / 1e6
    except OSError:
        pass
    return 99.0


ESPERA_MEM_S = 600       # quanto um detector espera pela memória antes de ser adiado; cada um gasta de 0,1 a 0,8 GB (medido em 31/12/2026)


def em_paralelo(lista: list[str], n: int, limite: int | None = None, mem_min_gb: float | None = None,
                orcamento_s: float | None = None) -> int:
    """Cada detector num processo próprio, `n` de cada vez (19/11/2026: réplica no it-campo — 24 núcleos; os 25 em
    série levam ~5,2 h na VM-1). Só começa um detector com `mem_min_gb` disponíveis (o WSL é dividido com o OCR da
    GPU e as sessões do SEI). Um detector que quebra não derruba os outros; o código de saída diz quantos falharam.

    Com `orcamento_s` (27/12/2026), o de saída mais velha vai primeiro e, passado o começo, só entra quem cabe no que
    sobra. Em ordem alfabética, a rodada cortada pelo tempo deixou de «kit» em diante dois dias sem rodar."""
    mem_min = float(os.environ.get("JFN_PADROES_MEM_MIN_GB", "2.5")) if mem_min_gb is None else mem_min_gb
    falhas, adiados, sem_memoria = [], [], []
    est = {i: ultima(i) for i in lista}
    if orcamento_s:
        lista = sorted(lista, key=lambda i: est[i][0])
    primeiros, t0 = set(lista[:max(1, n)]), time.monotonic()

    def um(i: str) -> None:
        if orcamento_s and i not in primeiros and est[i][1] > orcamento_s - (time.monotonic() - t0):
            adiados.append(i)
            return
        limite_espera = time.monotonic() + ESPERA_MEM_S
        while (livre := mem_disponivel_gb()) < mem_min:
            if time.monotonic() >= limite_espera:           # 31/12/2026: esperava calado, sem fim, com a trava das regras na mão
                sem_memoria.append(i)
                print(json.dumps({"ev": "sem_memoria", "id": i, "livre_gb": round(livre, 1), "piso_gb": mem_min}), flush=True)
                return
            time.sleep(30)
        cmd = [sys.executable, "-m", "tools.padroes_varrer", "--id", i] + (["--limite", str(limite)] if limite else [])
        r = subprocess.run(cmd, cwd=str(RAIZ), capture_output=True, text=True)
        print((r.stdout.strip().splitlines() or [json.dumps({"id": i, "rc": r.returncode})])[-1], flush=True)
        if r.returncode != 0:
            falhas.append(i)
            print(json.dumps({"id": i, "rc": r.returncode, "erro": r.stderr.strip()[-300:]}, ensure_ascii=False),
                  flush=True)

    with ThreadPoolExecutor(max(1, n)) as ex:
        list(ex.map(um, lista))
    if adiados:
        print(json.dumps({"ev": "adiados_por_tempo", "ids": adiados}, ensure_ascii=False), flush=True)
    if sem_memoria:
        print(json.dumps({"ev": "adiados_por_memoria", "ids": sem_memoria}, ensure_ascii=False), flush=True)
    return len(falhas) + len(sem_memoria)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", action="append")
    ap.add_argument("--limite", type=int)
    ap.add_argument("--orcamento-s", type=float, help="rodízio: saída mais velha primeiro, até gastar o orçamento")
    ap.add_argument("--paralelo", type=int, default=1, help="N detectores ao mesmo tempo, um processo cada")
    ap.add_argument("--cobertura", action="store_true", help="JSON {regra: pastas lidas} dos resultados deste nó")
    ap.add_argument("--sobrepostos", action="store_true", help="lê o --cobertura do outro nó e lista os .json daqui que devem ir para lá")
    a = ap.parse_args(argv)
    if a.cobertura:
        print(json.dumps(cobertura()))
        return 0
    if a.sobrepostos:
        print("".join(f"{i}.json\n" for i in sobrepostos(json.loads(sys.stdin.read() or "{}"))), end="")
        return 0
    paralelo = a.paralelo > 1
    lista = a.id or (rodizio(a.orcamento_s) if a.orcamento_s and not paralelo else ids())
    if paralelo and len(lista) > 1:
        return 1 if em_paralelo(lista, a.paralelo, a.limite, orcamento_s=a.orcamento_s) else 0
    for i in lista:
        r = rodar(i, a.limite)
        print(json.dumps({"id": i, "universo": r.get("universo"), "achados": len(r.get("achados") or []),
                          "segundos": r["segundos"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
