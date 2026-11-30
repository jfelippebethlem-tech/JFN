# -*- coding: utf-8 -*-
"""Bancada ChatGPT (Codex CLI, assinatura do dono) × Opus nas perícias de execução JÁ conferidas (dono 29/11/2026:
«pode usar minhas cotas de Gemini e ChatGPT de assinatura»). O MESMO prompt (sistema + entrada da fila de conferência)
vai ao `codex exec` no it-campo (só leitura, sem chave de API no ambiente); a resposta passa pela MESMA régua da fila
(`llm.normalizadores['pericia_execucao']`) e o nível é comparado com o do Opus (a referência) e o do motor barato.
Não grava nada no sistema: só o relatório em ~/.local/state/jfn-bancada-codex-<data>/.

    python -m tools.bancada_codex --n 12
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
import zlib
from pathlib import Path

TAREFA = "pericia_execucao"
CODEX = r'& "$env:APPDATA\npm\codex.cmd"'


def amostra(con: sqlite3.Connection, n: int) -> list[tuple]:
    """A fila apaga a entrada depois de conferida: só as que ainda a guardam servem (29/11: 13 de 548)."""
    return con.execute("SELECT id, item, entrada, sistema, nivel, nivel_opus FROM fila WHERE tarefa = ? "
                       "AND status = 'conferido' AND entrada IS NOT NULL AND nivel_opus IS NOT NULL "
                       "ORDER BY nivel_opus DESC, id LIMIT ?", (TAREFA, n)).fetchall()


def perguntar_codex(prompt: str, rodar=subprocess.run, timeout: int = 600) -> tuple[str, float]:
    """Só a assinatura: toda variável OPENAI* sai do ambiente antes. O prompt vai pelo stdin do ssh; a última
    mensagem do agente vem do arquivo de saída do codex."""
    t0 = time.time()
    script = (f"Get-ChildItem Env: | Where-Object Name -like 'OPENAI*' | Remove-Item; $p = [Console]::In.ReadToEnd(); $p | {CODEX} exec --skip-git-repo-check "
              "--sandbox read-only -o $env:TEMP\\codex_ult.txt - 2>&1 | Out-Null; Get-Content -Raw $env:TEMP\\codex_ult.txt")
    r = rodar(["ssh", "-o", "BatchMode=yes", "it-campo", script], input=prompt.encode("utf-8"),
              capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace"), time.time() - t0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bancada_codex")
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--db", default=str(Path(__file__).resolve().parents[1] / "data" / "conferencia_opus.db"))
    a = ap.parse_args(argv)
    from compliance_agent.llm.normalizadores import NORMALIZADORES
    norm = NORMALIZADORES[TAREFA]
    pasta = Path.home() / ".local" / "state" / f"jfn-bancada-codex-{time.strftime('%Y%m%d')}"
    pasta.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    res = []
    for fid, item, blob, sistema, nivel, nivel_opus in amostra(con, a.n):
        entrada = zlib.decompress(blob).decode("utf-8", "replace")
        prompt = (f"{sistema}\n\n{entrada}" if sistema else entrada)
        texto, seg = perguntar_codex(prompt)
        _v, n_codex, _ = norm(texto)
        linha = {"id": fid, "item": item, "nivel_barato": nivel, "nivel_opus": nivel_opus, "nivel_codex": n_codex,
                 "segundos": round(seg, 1), "resposta": texto[:4000]}
        res.append(linha)
        print(f"{item}: barato {nivel} · opus {nivel_opus} · codex {n_codex} ({seg:.0f}s)", flush=True)
        (pasta / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = [r for r in res if r["nivel_codex"] is not None]
    igual = sum(r["nivel_codex"] == r["nivel_opus"] for r in ok)
    barato = sum(r["nivel_barato"] == r["nivel_opus"] for r in res)
    perdeu_grave = sum(r["nivel_opus"] == 2 and (r["nivel_codex"] or 0) < 2 for r in ok)
    print(f"\nCodex = Opus em {igual}/{len(ok)} (respondeu {len(ok)}/{len(res)}); barato = Opus em {barato}/{len(res)}; "
          f"graves do Opus que o Codex rebaixou: {perdeu_grave}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
