# -*- coding: utf-8 -*-
"""Bancada Freebuff × Opus nas perícias de execução JÁ conferidas (dono 30/11/2026: «o freebuff entrará substituindo
o opus em tudo. testa isso comparando resultados e mantém as IAs grátis onde estão»). Mesmo molde de
`tools/bancada_codex.py`: o MESMO prompt da fila de conferência, a MESMA régua (`normalizadores['pericia_execucao']`),
amostra estratificada (graves do Opus primeiro — concordância geral alta esconde o grave perdido).

O Freebuff NÃO tem modo não interativo (0.2.38: só a interface de terminal, `login` e `doctor`). Por isso ele roda
como agente de código numa pasta só dele: o prompt vai em `prompt.txt`, a resposta volta em `resposta.txt`; um chat
novo (`/new`) por caso, numa sessão só (a cota grátis conta em sessões de uma hora). CPF mascarado antes de sair da
máquina (`llm.cruzamento.mascarar`; a política deles permite treino e venda do que se envia). Não grava nada no
sistema: só o relatório em ~/.local/state/jfn-bancada-freebuff-<data>/.

    python -m tools.bancada_freebuff --graves 6 --nao-graves 6
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import zlib
from pathlib import Path

from tools.bancada_codex import TAREFA, amostra, amostra_graves

LANCADOR = Path.home() / "freebuff-teste" / "node_modules" / "freebuff" / "index.js"
SESSAO = "jfn-freebuff"
PEDIDO = ("Leia o arquivo prompt.txt desta pasta e cumpra exatamente o que ele pede. Grave SOMENTE a sua resposta "
          "final, completa e no formato que o prompt exige, no arquivo resposta.txt (crie o arquivo). Nao altere nem "
          "crie nenhum outro arquivo e nao rode comandos.")


def _tmux(*a: str) -> str:
    return subprocess.run(["tmux", *a], capture_output=True, text=True).stdout


def abrir(pasta: Path) -> None:
    _tmux("kill-session", "-t", SESSAO)
    _tmux("new-session", "-d", "-s", SESSAO, "-x", "200", "-y", "50", f"cd {pasta} && node {LANCADOR}")
    time.sleep(20)


def perguntar(pasta: Path, prompt: str, timeout: int = 600) -> tuple[str, float]:
    """Um chat novo por caso; espera `resposta.txt` existir e ficar estável por 6 s."""
    (pasta / "resposta.txt").unlink(missing_ok=True)
    (pasta / "prompt.txt").write_text(prompt, encoding="utf-8")
    _tmux("send-keys", "-t", SESSAO, "/new", "Enter")
    time.sleep(3)
    _tmux("send-keys", "-t", SESSAO, PEDIDO, "Enter")
    t0, tam, estavel = time.time(), -1, 0
    while time.time() - t0 < timeout:
        time.sleep(3)
        r = pasta / "resposta.txt"
        if r.exists() and r.stat().st_size > 0:
            n = r.stat().st_size
            estavel = estavel + 3 if n == tam else 0
            tam = n
            if estavel >= 6:
                return r.read_text(encoding="utf-8", errors="replace"), time.time() - t0
    return "", time.time() - t0


def horas_restantes() -> str:
    tela = _tmux("capture-pane", "-t", SESSAO, "-p")
    for linha in tela.splitlines():
        if "hours remaining" in linha:
            return linha.strip(" │")
    return "não visível"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bancada_freebuff")
    ap.add_argument("--graves", type=int, default=6)
    ap.add_argument("--nao-graves", type=int, default=6)
    ap.add_argument("--db", default=str(Path(__file__).resolve().parents[1] / "data" / "conferencia_opus.db"))
    a = ap.parse_args(argv)
    from compliance_agent.llm.cruzamento import mascarar
    from compliance_agent.llm.normalizadores import NORMALIZADORES
    norm = NORMALIZADORES[TAREFA]
    saida = Path.home() / ".local" / "state" / f"jfn-bancada-freebuff-{time.strftime('%Y%m%d')}"
    saida.mkdir(parents=True, exist_ok=True)
    pasta = Path.home() / "freebuff-teste" / "bancada"
    shutil.rmtree(pasta, ignore_errors=True)
    pasta.mkdir(parents=True)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    graves = amostra_graves(con, a.graves) if a.graves else []
    nao = [(f, i, zlib.decompress(b).decode("utf-8", "replace"), s, nv, no, True)
           for f, i, b, s, nv, no in amostra(con, a.nao_graves * 3) if no != 2][:a.nao_graves]
    abrir(pasta)
    print("antes:", horas_restantes(), flush=True)
    res = []
    for fid, item, entrada, sistema, nivel, nivel_opus, idem in [*graves, *nao]:
        prompt = mascarar(f"{sistema}\n\n{entrada}" if sistema else entrada)
        texto, seg = perguntar(pasta, prompt)
        _v, n_fb, _ = norm(texto)
        res.append({"id": fid, "item": item, "nivel_barato": nivel, "nivel_opus": nivel_opus, "nivel_freebuff": n_fb,
                    "entrada_identica": idem, "segundos": round(seg, 1), "resposta": texto[:4000]})
        print(f"{item}: barato {nivel} · opus {nivel_opus} · freebuff {n_fb} ({seg:.0f}s)"
              f"{'' if idem else ' · autos mudaram desde a conferência'}", flush=True)
        (saida / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("depois:", horas_restantes(), flush=True)
    _tmux("kill-session", "-t", SESSAO)
    ok = [r for r in res if r["nivel_freebuff"] is not None]
    igual = sum(r["nivel_freebuff"] == r["nivel_opus"] for r in ok)
    perdeu = sum(r["nivel_opus"] == 2 and (r["nivel_freebuff"] or 0) < 2 for r in ok)
    n_gr = sum(r["nivel_opus"] == 2 for r in ok)
    alarme = sum(r["nivel_opus"] != 2 and r["nivel_freebuff"] == 2 for r in ok)
    print(f"\nFreebuff = Opus em {igual}/{len(ok)} (respondeu {len(ok)}/{len(res)}); graves do Opus rebaixados: "
          f"{perdeu}/{n_gr}; alarmes falsos (grave onde o Opus não viu): {alarme}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
