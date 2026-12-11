# -*- coding: utf-8 -*-
"""Rotina que pula é rotina ADIADA, não concluída — e o cruzador com a cópia analítica (11/12/2026): o cruzador saía com rc 0 quando a carga passava de 4 (4 noites seguidas
«feito» sem cruzar nada) e o teto da esteira (900 s) era menor que os próprios passos — a cópia analítica do DuckDB
ficou 85 h velha. Estes testes guardam o contrato para quem mexer no script ou no fluxo.yaml depois."""
from __future__ import annotations

import re
from pathlib import Path

from compliance_agent.fluxo import grafo

RAIZ = Path(__file__).resolve().parents[1]
SH = (RAIZ / "tools" / "cruzador.sh").read_text(encoding="utf-8")


def test_teto_da_esteira_cobre_os_passos_do_cruzador():
    passos = sum(int(n) for n in re.findall(r"\btimeout (\d+)", SH))
    assert grafo.carregar().rotinas["cruzador"].timeout_s >= passos, \
        "o teto da rotina tem de cobrir a soma dos timeouts dos passos (senão a esteira mata no meio)"


def test_pular_o_cruzador_e_adiar_nao_concluir():
    """Toda saída antecipada (pausa, carga) é rc 75 — o estágio legado devolve à fila sem gastar tentativa."""
    saidas = re.findall(r"exit (\d+)", SH.split('say "início')[0])
    assert saidas and set(saidas) <= {"75", "1"}, saidas         # 1 = cd falhou (erro de verdade)


def test_copia_analitica_e_rotina_propria_com_prova_de_arquivo():
    r = grafo.carregar().rotinas["snapshot_analitico"]
    assert r.ativa and r.agenda and r.efeito.arquivo == "data/compliance_analitico.db"
    assert "snapshot_analitico" not in re.sub(r"#.*", "", SH), "a cópia saiu do cruzador (não rodar duas vezes)"


def _scripts_das_rotinas_ativas() -> dict[str, Path]:
    out = {}
    for rid, r in grafo.carregar().rotinas.items():
        if not r.ativa:
            continue
        for arg in (r.comando or []) + [a for p in (r.passos or []) for a in p]:
            if arg.startswith("tools/") and arg.endswith(".sh"):
                out[arg] = RAIZ / arg
    return out


def test_nenhuma_rotina_ativa_pula_com_rc_0():
    """Catraca do sistema todo: decidir NÃO trabalhar (carga, pausa, já rodando) e sair 0 faz a esteira gravar
    «feito» sem ter feito — 5 sweeps além do cruzador faziam isso em 11/12/2026. O contrato é rc 75 (adiado)."""
    rx = re.compile(r"(loadavg|load |\.pause|pausad|pula|adia|j[aá] rodando|load alto).*exit 0\b", re.I)
    ruins = [f"{rel}:{n}" for rel, f in _scripts_das_rotinas_ativas().items() if f.exists()
             for n, ln in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
             if rx.search(ln) and not ln.lstrip().startswith("#")]
    assert not ruins, f"pular com rc 0 vira «feito» calado — use exit 75: {ruins}"
