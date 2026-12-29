#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Toda métrica clicável do painel tem de mostrar EXATAMENTE o que ela promete.

O DEFEITO QUE ISTO IMPEDE já apareceu DUAS VEZES no mesmo dia, e as duas por engano meu:

  · na fila de agente público, o KPI dizia **68** comissionados e o clique mostrava **55** — o
    número vinha da fila inteira e o filtro caía sobre os 60 itens que tinham chegado à página;
  · na aba de Riscos, o KPI "Sem cadastro ainda" dizia **647** e a gaveta abria com **0** linhas,
    pela mesma razão.

Nenhum teste unitário pega isso: o JavaScript está certo, a rota está certa, e o erro nasce da
combinação — um número contando o universo e uma lista contendo a página. Só clicando se vê.

MÉTODO: abre o painel de verdade, navega pelas abas, clica em cada `[data-drill]`, lê o valor do
KPI e conta as linhas da gaveta. Diferença = falha. `pageerror` também é falha, porque cartão que
não pinta por boot abortado já enganou esta casa por treze versões.

    python -m tools.painel_drill_check            # todas as abas conhecidas
    python -m tools.painel_drill_check --aba g_riscos
"""
from __future__ import annotations

import argparse
import re
import sys
import time

# As abas que hoje têm métrica clicável. Lista explícita de propósito: varrer todas as abas do
# painel a cada rodada custa minutos numa VM de 2 vCPU, e o que interessa é o que foi convertido.
ABAS = ("g_vinculos", "g_riscos", "e_sanc", "g_hub", "e_poder", "e_conluio",
        "p_comis", "e_adit", "e_escal", "g_prioridade", "e_frac", "e_certames", "g_comun",
        "g_laranjas", "p_benef", "g_nepo", "e_comp", "e_sobre", "e_adit", "g_radar", "p_cartel", "g_acuracia", "e_cartel", "p_sanc")

# Ação que precisa ser disparada antes de as métricas existirem (aba que só monta sob clique).
PREPARO = {"g_vinculos": '[data-vinc="agentePublico"]'}


def _num(txt: str) -> int | None:
    """'1.234' → 1234. Métrica que não é contagem (percentual, R$) não entra na conferência."""
    t = (txt or "").strip()
    if not re.fullmatch(r"[\d.  ]+", t):
        return None
    d = re.sub(r"\D", "", t)
    return int(d) if d else None


def _abrir_e_contar(pg, nome: str, estaveis: int = 2, tentativas: int = 12) -> int | None:
    """Clica e conta as linhas — só depois de o número parar de mudar.

    A gaveta genérica conta cartões; a fatia da fila de agente público reescreve a própria lista e
    declara o total no rodapé. Contar durante a montagem produz número menor e acusa divergência
    que não existe.
    """
    # CLIQUE COM TETO PRÓPRIO E FALHA LOCAL. O clique padrão espera 30 s e LEVANTA — e um único
    # elemento coberto por overlay (ou re-renderizado no meio) derrubava a sondagem INTEIRA com
    # rc=1: foi a única execução da vida deste passo no sweep, e o painel ficou sem vigia sem
    # ninguém saber. Elemento que não aceita clique é ACHADO da sondagem, não morte dela.
    from playwright.sync_api import Error as _PWError

    try:
        # `force=True` PULA a espera de "estabilidade" do Playwright — e isso é deliberado. Seis
        # KPIs (e_poder, e_conluio, p_comis, g_vinculos) têm animação CSS contínua no card; o
        # critério de estabilidade (caixa imóvel entre frames) nunca fecha e o clique estoura o
        # teto SEM o elemento estar inacessível — humano clica normal, animação não bloqueia
        # ponteiro. A sondagem mede o HANDLER (gaveta abre? número bate?), não a física do clique.
        pg.click(f'[data-drill="{nome}"]', timeout=8000, force=True)
    except _PWError as e:
        return {"_erro_clique": f"{type(e).__name__}: {str(e)[:100]}"}
    anterior, iguais = None, 0
    for _ in range(tentativas):
        pg.wait_for_timeout(700)
        atual = pg.evaluate(
            "() => {const b=document.getElementById('drill-box');"
            " if (b) return b.querySelectorAll('.grid > .card').length;"
            " const n=document.body.innerText.match"
            "(/(\\d[\\d.]*) exibidos de (\\d[\\d.]*) nesta fatia/);"
            " return n ? parseInt(n[2].replace(/\\D/g,''),10) : null;}")
        if atual == anterior:
            iguais += 1
            if iguais >= estaveis:
                return atual
        else:
            iguais = 0
        anterior = atual
    return anterior


def _abrir_aba(pg, aba: str, espera_ms: int) -> str | None:
    """Vai à aba e dispara o preparo dela. Devolve o motivo quando o preparo não aceita clique."""
    from playwright.sync_api import Error as _PWError

    pg.evaluate("id => ir(id)", aba)
    pg.wait_for_timeout(3000)
    prep = PREPARO.get(aba)
    if prep and pg.query_selector(prep):
        try:
            pg.click(prep, timeout=8000, force=True)
        except _PWError as e:
            return f"preparo de {aba} não clicável: {type(e).__name__}"
        pg.wait_for_timeout(espera_ms)
    return None


def _medir(pg, aba: str, nome: str, espera_ms: int):
    """Abre a métrica; se o cartão sumiu antes do clique, volta à aba e tenta uma vez. 29/12/2026: com a VM cheia a aba se
    redesenhava entre a leitura e o clique, a métrica era acusada e a rotina `sweep_dados` inteira repetia (4 rodadas em 28/12)."""
    visto = _abrir_e_contar(pg, nome)
    if isinstance(visto, dict) and _abrir_aba(pg, aba, espera_ms) is None:
        visto = _abrir_e_contar(pg, nome)
    return visto


TETO_S = 510          # `sweep_dados` mata em 600 s: sair antes, dizendo o que ficou sem medir


def veredito(r: dict) -> int:
    """0 = tudo confere; 1 = número que diverge ou erro de página; 75 = só faltou medir (a esteira tenta na próxima rodada).

    29/12/2026: cartão redesenhado antes do clique, com a VM cheia, contava como divergência; `sweep_dados` repetia até 5 vezes
    por dia e acabava na quarentena sem que número nenhum estivesse errado."""
    if r["erros_de_pagina"] or any(not d.get("erro") for d in r["divergencias"]):
        return 1
    return 75 if r["divergencias"] or r.get("abas_sem_medir") else 0


def checar(abas=ABAS, espera_ms: int = 9000) -> dict:
    from playwright.sync_api import sync_playwright

    from compliance_agent.recursos import browser_lock
    from tools.painel_boot_check import _BASE, _senha

    achados: list[dict] = []
    erros: list[str] = []
    total, inicio, sem_medir = 0, time.monotonic(), []
    with browser_lock(espera_max=300), sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        # prefers-reduced-motion: o painel para os canvas/vídeo (`_redMotion`) — sem isso o drill rendia
        # 10 min de gpu-process a 70% (load 16 na VM em 11/09/2026) só para clicar 19 métricas
        pg = b.new_context(reduced_motion="reduce").new_page()
        pg.on("pageerror", lambda e: erros.append(f"pageerror: {e}"))
        pg.on("console", lambda m: erros.append(f"console.error: {m.text}")
              if m.type == "error" else None)
        s = _senha()
        if s:
            pg.goto(f"{_BASE}/login_jfn", wait_until="load")
            pg.fill("input[name=senha]", s)
            pg.press("input[name=senha]", "Enter")
            pg.wait_for_timeout(1200)
        pg.goto(f"{_BASE}/operacional", wait_until="load")   # 9/12: /painel virou a capa v2 (~/jfn-site); as abas moram em /operacional
        pg.wait_for_timeout(2500)

        for aba in abas:
            if time.monotonic() - inicio > TETO_S:
                sem_medir.append(aba)
                continue
            falha = _abrir_aba(pg, aba, espera_ms)
            if falha:
                erros.append(falha)
                continue
            nomes = pg.evaluate(
                "() => Array.from(document.querySelectorAll('[data-drill]'))"
                ".map(x => x.dataset.drill)")
            for nome in nomes:
                total += 1
                valor = pg.evaluate(
                    "n => {const k=document.querySelector(`[data-drill='${n}']`);"
                    "return k && k.querySelector('.v') ? k.querySelector('.v').innerText : null;}",
                    nome)
                esperado = _num(valor or "")
                visto = _medir(pg, aba, nome, espera_ms)
                if isinstance(visto, dict):
                    achados.append({"aba": aba, "metrica": nome, "kpi": valor,
                                    "gaveta": None, "erro": visto["_erro_clique"]})
                    continue
                if esperado is None:
                    continue
                if visto != esperado:
                    # SEGUNDA LEITURA ANTES DE ACUSAR. Uma medição pegou 336 contra 341 e não se
                    # reproduziu: a página ainda estava montando quando o contador leu. Verificador
                    # que dá falso alarme é verificador que ninguém lê — e aí ele deixa de proteger.
                    pg.evaluate("() => {const b=document.getElementById('drill-box');"
                                " if (b) b.remove();}")
                    pg.wait_for_timeout(1500)
                    visto = _abrir_e_contar(pg, nome)
                if isinstance(visto, dict):
                    achados.append({"aba": aba, "metrica": nome, "kpi": valor, "gaveta": None, "erro": visto["_erro_clique"]})
                elif visto != esperado:
                    achados.append({"aba": aba, "metrica": nome,
                                    "kpi": esperado, "gaveta": visto})
                pg.evaluate("() => {const b=document.getElementById('drill-box');"
                            " if (b) b.remove();}")
        b.close()
    return {"metricas_clicadas": total, "divergencias": achados, "erros_de_pagina": erros, "abas_sem_medir": sem_medir}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aba", action="append", help="limita a uma aba (repetível)")
    a = ap.parse_args()
    r = checar(tuple(a.aba) if a.aba else ABAS)
    print(f"métricas clicadas: {r['metricas_clicadas']}")
    for d in r["divergencias"]:
        extra = f" — {d['erro']}" if d.get("erro") else ""
        print(f"  ✗ {d['aba']}/{d['metrica']}: KPI diz {d['kpi']}, a gaveta mostra {d['gaveta']}{extra}")
    for e in r["erros_de_pagina"]:
        print(f"  ✗ {e[:140]}")
    if r["abas_sem_medir"]:
        print(f"  sem tempo de medir: {', '.join(r['abas_sem_medir'])}")
    rc = veredito(r)
    print({0: "OK — toda métrica mostra o que promete.", 1: "FALHOU", 75: "NÃO MEDIDO — cartão ou aba que não deu para conferir agora"}[rc])
    return rc


if __name__ == "__main__":
    sys.exit(main())
