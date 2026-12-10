"""Auditoria do painel ABA A ABA: o que aparece e o que leva a algum lugar (9/12/2026, pedido do dono:
«tudo clicável para sabermos as informações todas de cada caso, aba, etc, no detalhe»).

Só LÊ: abre /painel#<aba> num Chromium sem janela (localhost é isento de login), espera a aba assentar e mede
  · erros de JS (pageerror) e respostas /api com status ≥ 400;
  · KPIs (`.kpi`) com e sem caminho (drill/onclick/href);
  · cartões/linhas de dados (`.card`, `tr`) com e sem caminho;
  · entidades citadas SOLTAS no texto (CNPJ, processo SEI, caso) — fora de qualquer elemento clicável;
  · estado vazio/erro declarado na tela.
Saída: JSON por aba em data/painel_auditoria/<data>.json + resumo na tela (pior primeiro).

Uso: PYTHONPATH=. .venv/bin/python -m tools.painel_auditoria_cliques [--abas e_panorama,g_casos] [--espera 6]
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

BASE = "http://127.0.0.1:8000/operacional"   # as abas moram aqui; /painel é a capa cinematográfica v2 (~/jfn-site)
SAIDA = Path(__file__).resolve().parents[1] / "data" / "painel_auditoria"

# roda NO navegador: classifica cada elemento pelo caminho que o clique abre
_JS = r"""
() => {
  const clicavel = el => {
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      if (e.tagName === 'A' && e.getAttribute('href')) return true;
      if (e.tagName === 'BUTTON') return true;
      if (e.hasAttribute('onclick') || e.dataset.drill || e.dataset.ir || e.dataset.abrir) return true;
      if (getComputedStyle(e).cursor === 'pointer') return true;
    }
    return false;
  };
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const raiz = document.querySelector('#view, main, #conteudo') || document.body;
  // 10/12/2026: cartão/linha com um link DENTRO (nome → ficha de pessoa, UG, OB, CNPJ) tem caminho; antes só contava
  // o elemento inteiro clicável e chamava de «sem caminho» o cartão cujo nome abre a ficha.
  const temCaminho = e => clicavel(e) || !!e.querySelector('a[href],button,[data-drill],[data-pessoa],[data-ug],[data-ob],[data-acervo]');
  const conta = sel => { let c = 0, s = 0; raiz.querySelectorAll(sel).forEach(e => { if (!vis(e)) return;
      temCaminho(e) ? c++ : s++; }); return {clicaveis: c, sem_caminho: s}; };
  const RX = {
    cnpj: /\b\d{2}\.\d{3}\.\d{3}\/\d{4}-\d{2}\b/g,
    sei: /\bSEI[- ]?\d{6}\/\d{6}\/\d{4}\b|\b\d{6}\/\d{6}\/\d{4}\b/g,
    caso: /\bcasos\/[a-z0-9-]{6,}\b/g,
  };
  const soltas = {cnpj: 0, sei: 0, caso: 0}, exemplos = {cnpj: [], sei: [], caso: []};
  const w = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const p = n.parentElement; if (!p || !vis(p) || clicavel(p)) continue;
    for (const [k, rx] of Object.entries(RX)) {
      const m = n.textContent.match(rx); if (!m) continue;
      soltas[k] += m.length; if (exemplos[k].length < 3) exemplos[k].push(m[0]);
    }
  }
  const txt = raiz.innerText || '';
  return {
    kpi: conta('.kpi'), card: conta('.card'), linha: conta('tbody tr'),
    soltas, exemplos,
    vazio: /sem dados|nenhum (?:resultado|registro|item)|ainda não (?:há|rodou)|indispon/i.test(txt),
    erro_na_tela: /\berro\b|falhou|failed|exception/i.test(txt.slice(0, 4000)),
    chars: txt.length,
  };
}
"""


def abas(page) -> list[tuple[str, str, str]]:
    return page.evaluate("() => Object.entries(window.TABS).flatMap(([esf, l]) => l.map(t => [esf, t.id, t.tl]))")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--abas", default="")
    ap.add_argument("--espera", type=float, default=6.0)
    a = ap.parse_args()
    from playwright.sync_api import TimeoutError as PwTimeout
    from playwright.sync_api import sync_playwright
    res = []
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = nav.new_page(viewport={"width": 1440, "height": 900})
        erros, http = [], []
        page.on("pageerror", lambda e: erros.append(str(e)[:200]))
        page.on("response", lambda r: http.append(f"{r.status} {r.url.split('8000')[-1][:90]}")
                if "/api/" in r.url and r.status >= 400 else None)
        page.goto(BASE, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_function("typeof window.TABS === 'object'", timeout=60000)
        lista = abas(page)
        so = {x for x in a.abas.split(",") if x}
        for esf, aid, tl in lista:
            if so and aid not in so:
                continue
            erros.clear(); http.clear()
            t0 = time.monotonic()
            page.goto(f"{BASE}#{aid}", wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_load_state("networkidle", timeout=int(a.espera * 1000) * 3)
            except PwTimeout:      # aba com polling nunca fica ociosa: mede assim mesmo, depois da espera fixa
                print(f"  ({aid}: rede não assentou em {a.espera * 3:.0f} s; medindo assim mesmo)", flush=True)
            page.wait_for_timeout(int(a.espera * 1000 / 3))
            m = page.evaluate(_JS)
            m.update({"esfera": esf, "aba": aid, "titulo": tl, "s": round(time.monotonic() - t0, 1),
                      "pageerror": list(erros), "http_erro": sorted(set(http))})
            res.append(m)
            print(f"{aid:16} {m['s']:5.1f}s kpi {m['kpi']['clicaveis']}/{sum(m['kpi'].values())} "
                  f"card {m['card']['clicaveis']}/{sum(m['card'].values())} linha {m['linha']['clicaveis']}/"
                  f"{sum(m['linha'].values())} soltas {m['soltas']} js {len(erros)} http {len(set(http))}"
                  f"{' VAZIO' if m['vazio'] else ''}", flush=True)
        nav.close()
    SAIDA.mkdir(parents=True, exist_ok=True)
    arq = SAIDA / f"{datetime.now():%Y%m%d-%H%M}.json"
    arq.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {arq}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
