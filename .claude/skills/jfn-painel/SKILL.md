---
name: jfn-painel
description: "Use ao auditar ou consertar o painel do JFN (/painel do ~/jfn-site, /operacional, rotas /api do server.py): tela branca, card que não pinta, tela em «lendo…» ou INDISPONÍVEL, rota lenta, filtro que não pega."
---
# Painel: auditar e consertar

**Auditar como humano, só leitura:** Playwright de `/opt/stealth/venv` com o Chromium
`~/.cache/ms-playwright/chromium-1228/chrome-linux/chrome`, em `http://127.0.0.1:8000/painel/`, 1440×900 e 390×844.
Primeiro `page.on("pageerror")` — card invisível costuma ser boot abortado (TDZ), não CSS. Bloquear tudo que não é GET
(`page.route`) e listar as ações não clicadas. Medir rotas com `curl -w %{time_total}`, UMA por vez (VM de 2 vCPU).
Atenção: há GET que grava em disco (`/api/compliance/relatorio_30d`).

**Rota lenta (> 30 s = o cliente `api.js` desiste → INDISPONÍVEL):** `_cache_calc(chave, ttl, calcular)` de
`rotas/investigacao.py` — um cálculo por chave, valor em DISCO, último valor servido enquanto recalcula. Regras:
- mudou a FORMA do valor guardado → versionar a chave (`…:v2:…`) — senão o cache em disco serve o antigo e dá 500;
- falha NÃO vai ao cache: levantar exceção dentro de `calcular` e responder 503 fora;
- rota `async` → `await asyncio.to_thread(_cache_calc, …)` (a trava bloquearia o event loop);
- teste com `_CACHE_DIR` e `_cache` isolados (monkeypatch) provando «calcula uma vez»;
- depois do restart, medir a 1ª e a 2ª chamada.

**Front (~/jfn-site):** testes `node --test tools/teste_*.mjs`;
prévia `npm run previa` (sai em `/painel/previa/`), depois `npm run painel` (sai em `dist-painel-novo`, copiada para
`dist-painel` com o `index.html` por último) + `python3 tools/catraca_build.py`; conferir no
Chromium com pageerror; commit no master. Recorte global (governo/período): a escolha vai à URL antes dos ouvintes
(`src/painel/recorte.js`).
