#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""painel_boot_check — o boot do painel morreu? A resposta é `pageerror`, não a aparência da tela.

POR QUE ESTE SCRIPT EXISTE. O boot do painel já morreu calado duas vezes por motivos diferentes
(TDZ numa `const` referenciada antes da declaração; corrida com View Transitions) e o cockpit ficou
inerte por treze versões, porque o sintoma visível — "o card não apareceu", "não pintou o glifo" —
parecia problema de CSS. O detector correto é o evento `pageerror`: uma exceção no boot aborta o
resto do script e nada mais é montado.

O walker completo (`_SANDBOX/walker_humano.py`) tira screenshot de 57 abas e leva minutos numa VM de
2 vCPU. Este é o check rápido, para rodar depois de cada mexida em `TABS` ou nos renders: sobe,
percorre as abas pedidas, e falha se houver `pageerror` ou erro de console.

Uso:
  PYTHONPATH=. .venv/bin/python -m tools.painel_boot_check                  # abas novas
  PYTHONPATH=. .venv/bin/python -m tools.painel_boot_check --todas          # todas as do menu (sem as arquivadas)
  PYTHONPATH=. .venv/bin/python -m tools.painel_boot_check --aba g_vinculos
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_BASE = os.environ.get("JFN_BASE", "http://127.0.0.1:8000")

# Ruído conhecido que não indica boot morto: recurso externo bloqueado, favicon, aviso de rede.
_RUIDO = ("favicon", "net::ERR_", "Failed to load resource", "AbortError",
          "ResizeObserver loop", "Download the React DevTools")


def _senha() -> str:
    for chave in ("JFN_DASH_SENHA", "DASH_SENHA", "PAINEL_SENHA"):
        if os.environ.get(chave):
            return os.environ[chave]
    env = _REPO / ".env"
    if env.exists():
        for ln in env.read_text(errors="ignore").splitlines():
            if ln.split("=", 1)[0].strip() in ("JFN_DASH_SENHA", "DASH_SENHA", "PAINEL_SENHA"):
                return ln.split("=", 1)[1].strip().strip("'\"")
    return ""


def _relevante(msg: str) -> bool:
    return not any(r in msg for r in _RUIDO)


def _nomes_da_ponte() -> dict | None:
    """Nomes que os handlers inline exigem, extraídos do próprio fonte por `painel_ponte_check`.

    Lista escrita à mão envelhece calada; esta é derivada dos atributos `on*` de verdade. Se o
    extrator não estiver disponível, o check segue sem esta prova em vez de morrer — mas dizendo.
    """
    try:
        from tools.painel_ponte_check import coletar
    except ImportError as exc:
        print(f"[boot] ponte não verificada ({exc}); rode com PYTHONPATH=.", flush=True)
        return None
    d = coletar()
    return {"todos": sorted(d["exigidos"]), "escritos": d["escritos"]}


# Abas que o check percorre sem `--aba`/`--todas` (as que nasceram sem tela em 29/07). Têm de existir no menu:
# `reconciliar` acusa a que tiver sido arquivada ou renomeada, em vez de a percorrer calada contra o cockpit.
NOVAS = ["g_vinculos", "g_pecas", "g_fontes", "g_hub", "g_acuracia"]


def reconciliar(vivo: list[str] | None, arquivadas_vivo: list[str] | None, percorrer: list[str]) -> list[str]:
    """O7.6 — o catálogo que a página montou bate com o inventário do fonte (`tools/painel_abas`)?

    Nenhuma aba esperada que não existe, nenhuma existente fora do inventário, nenhuma arquivada de volta no menu,
    e nada a percorrer que não esteja no menu. `vivo`/`arquivadas_vivo` = None quando a página não os expôs."""
    from tools.painel_abas import abas, arquivadas
    esperado, arq = abas(), set(arquivadas())
    probs = []
    if vivo is None:
        probs.append("CATÁLOGO: a página não expôs `TABS` — não dá para reconciliar com o inventário")
    else:
        faltam = [a for a in esperado if a not in vivo]
        sobram = [a for a in vivo if a not in esperado]
        if faltam:
            probs.append(f"CATÁLOGO: {len(faltam)} aba(s) do inventário fora do menu montado — {faltam[:8]} "
                         "(bundle defasado? rode `npm run build:painel`)")
        if sobram:
            probs.append(f"CATÁLOGO: {len(sobram)} aba(s) no menu fora do inventário — {sobram[:8]}"
                         + (" (estão marcadas `arq:` no fonte)" if set(sobram) & arq else ""))
        if len(set(vivo)) != len(vivo):
            probs.append("CATÁLOGO: id de aba repetido no menu montado")
    if arquivadas_vivo is not None and set(arquivadas_vivo) != arq:
        probs.append(f"CATÁLOGO: arquivadas na página {sorted(arquivadas_vivo)} ≠ no fonte {sorted(arq)}")
    fora = [a for a in percorrer if a not in esperado]
    if fora:
        probs.append(f"CATÁLOGO: pedido para percorrer aba que não está no menu — {fora}")
    return probs


def checar(abas: list[str], *, todas: bool = False) -> dict:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright

    erros: list[str] = []
    laudo: dict = {"boot": {"pageerror": [], "console": []}, "abas": {}}

    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        pg = b.new_page()
        pg.on("pageerror", lambda e: erros.append(f"PAGEERROR: {e}"))
        pg.on("console", lambda m: erros.append(f"CONSOLE[{m.type}]: {m.text}")
              if m.type == "error" else None)
        try:
            senha = _senha()
            if senha:
                pg.goto(f"{_BASE}/login_jfn", wait_until="load")
                try:
                    pg.fill("input[name=senha]", senha)
                    pg.press("input[name=senha]", "Enter")
                    pg.wait_for_timeout(1200)
                except (PlaywrightError, PlaywrightTimeout) as e:
                    # painel sem tela de senha (ou seletor mudou): segue para /painel. Silenciar
                    # aqui esconderia uma mudança de login que faria o check medir a tela errada.
                    print(f"[boot] login não aplicado ({str(e)[:70]}); seguindo sem sessão", flush=True)
            pg.goto(f"{_BASE}/operacional", wait_until="load")   # 9/12: /painel virou a capa v2 (~/jfn-site); as abas moram em /operacional
            pg.wait_for_timeout(3000)
            laudo["boot"]["pageerror"] = [e for e in erros if e.startswith("PAGEERROR") and _relevante(e)]
            laudo["boot"]["console"] = [e for e in erros if e.startswith("CONSOLE") and _relevante(e)]

            # o sinal DEFINITIVO de boot vivo: o roteador e o catálogo de abas existem
            vivo = pg.evaluate("() => typeof ir === 'function' && typeof TABS === 'object'")
            laudo["boot"]["roteador_vivo"] = bool(vivo)

            # v58 — o painel.js é carregado sem `type=module` e sem `defer` DE PROPÓSITO: precisa
            # bloquear o parser e rodar antes do DOMContentLoaded. Trocar isso já matou o boot três
            # vezes, e até agora a única defesa era um comentário no HTML. A primeira instrução do
            # painel.js grava `document.readyState`; com script clássico bloqueante ele é 'loading'.
            # Com defer ou module vira 'interactive'. Aqui isso deixa de ser comentário e vira falha.
            laudo["boot"]["ready_state_no_boot"] = pg.evaluate(
                "() => window.__jfnBootReadyState ?? null")

            # v58 — A PONTE, medida na página viva. `painel_ponte_check` prova estaticamente que
            # os nomes estão declarados; aqui se prova que estão de fato no `window` E que os
            # estados escritos de dentro do HTML respondem à ESCRITA. Só `typeof` não basta:
            # `Object.assign(window,{_compView})` faz o typeof passar e a escrita virar no-op —
            # que é exatamente a falha muda que a migração para módulos introduz (o filtro para
            # de responder, sem um erro sequer no console).
            nomes = _nomes_da_ponte()
            if nomes:
                laudo["boot"]["ponte_ausentes"] = pg.evaluate(
                    "ns => ns.filter(n => typeof window[n] === 'undefined')", nomes["todos"])
                laudo["boot"]["ponte_sem_escrita"] = pg.evaluate(
                    """ns => ns.filter(n => {
                         const antes = window[n];
                         const sonda = '__sonda_' + n;
                         try { window[n] = sonda; } catch (e) { return true; }
                         const pegou = window[n] === sonda;
                         try { window[n] = antes; } catch (e) {}
                         return !pegou;
                       })""", nomes["escritos"])
            if todas:
                abas = pg.evaluate("Object.values(TABS).flat().map(t=>t.id)")
            laudo["boot"]["n_abas"] = pg.evaluate("Object.values(TABS).flat().length")
            laudo["boot"]["catalogo"] = pg.evaluate(
                "typeof TABS==='object' ? Object.values(TABS).flat().map(t=>t.id) : null")
            laudo["boot"]["arquivadas"] = pg.evaluate(
                "Array.isArray(window.TABS_ARQUIVADAS) ? TABS_ARQUIVADAS.map(t=>t.id) : null")

            for aba in abas:
                del erros[:]
                info: dict = {}
                try:
                    pg.evaluate("id => ir(id)", aba)
                    pg.wait_for_timeout(1500)
                except (PlaywrightError, PlaywrightTimeout) as e:
                    info["falha_ir"] = str(e)[:200]
                info.update(pg.evaluate(
                    """(()=>{const v=document.getElementById('view');
                       if(!v)return {sem_view:true};
                       return {texto: v.innerText.trim().length,
                               cards: v.querySelectorAll('.card,table,li').length,
                               clicaveis: v.querySelectorAll('[onclick],button').length};})()"""))
                info["erros"] = [e for e in erros if _relevante(e)]
                laudo["abas"][aba] = info
        finally:
            b.close()
    return laudo


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aba", action="append", default=[], help="aba a percorrer (repetível)")
    ap.add_argument("--todas", action="store_true", help="percorre todas as abas do painel")
    a = ap.parse_args(argv)
    laudo = checar(a.aba or NOVAS, todas=a.todas)

    boot = laudo["boot"]
    print(json.dumps(laudo, ensure_ascii=False, indent=1)[:4000])
    problemas = []
    if boot["pageerror"]:
        problemas.append(f"BOOT MORTO: {len(boot['pageerror'])} pageerror — {boot['pageerror'][:2]}")
    if not boot.get("roteador_vivo"):
        problemas.append("BOOT MORTO: `ir()` ou `TABS` não existem no escopo global")
    rs = boot.get("ready_state_no_boot")
    if rs is None:
        problemas.append("TIMING: `window.__jfnBootReadyState` não existe — a primeira instrução "
                         "do painel.js sumiu, ou o script não rodou antes do DOM ficar pronto")
    elif rs != "loading":
        problemas.append(f"TIMING MUDOU: readyState no boot = {rs!r}, esperado 'loading'. "
                         "Alguém pôs `defer`/`async`/`type=module` na tag do painel — é o vetor "
                         "que já matou este boot três vezes.")
    problemas += reconciliar(boot.get("catalogo"), boot.get("arquivadas"), list(laudo["abas"]))
    if boot.get("ponte_ausentes"):
        problemas.append(f"PONTE INCOMPLETA: {len(boot['ponte_ausentes'])} nome(s) que handler "
                         f"inline usa não existem no window — {boot['ponte_ausentes'][:6]}. "
                         "Cada um é um ReferenceError no clique, calado até lá.")
    if boot.get("ponte_sem_escrita"):
        problemas.append(f"PONTE SÓ DE LEITURA: {boot['ponte_sem_escrita']} aceitam leitura mas "
                         "não gravam. O HTML ESCREVE nestes estados; sem setter a tela para de "
                         "responder ao filtro sem nenhum erro no console.")
    for aba, i in laudo["abas"].items():
        if i.get("falha_ir"):
            problemas.append(f"{aba}: ir() falhou — {i['falha_ir'][:120]}")
        if i.get("erros"):
            problemas.append(f"{aba}: {len(i['erros'])} erro(s) — {i['erros'][0][:140]}")
        elif (i.get("texto") or 0) < 40:
            problemas.append(f"{aba}: conteúdo praticamente vazio ({i.get('texto')} chars)")
    if problemas:
        print("\n=== PROBLEMAS ===")
        for p in problemas:
            print(" •", p)
        return 1
    print(f"\nOK — boot vivo, {boot['n_abas']} abas no catálogo, "
          f"{len(laudo['abas'])} percorrida(s) sem erro.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
