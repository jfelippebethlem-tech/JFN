# -*- coding: utf-8 -*-
"""Gemini pela assinatura Google do dono, no Chromium logado da VM-1 (CDP 9333) — dono 16/12/2026: «da um jeito de
resolver o gemini com o que tiver logado» (o Gemini CLI está barrado pelo Google desde 29/11).

Prompt pelo stdin, resposta (só o texto do modelo) no stdout. Chat MOMENTÂNEO (não entra no histórico da conta),
uma página nova por chamada, fechada no fim. Quem chama já mandou o texto mascarado (CPF) — aqui nada é mascarado.
Só bancada: nada de produção passa por aqui.

    echo "pergunta" | /opt/stealth/venv/bin/python tools/gemini_web.py [--raciocinio "Estendido"]
"""
from __future__ import annotations

import argparse
import asyncio
import sys

CDP = "http://localhost:9333"
URL = "https://gemini.google.com/app"


async def perguntar(texto: str, raciocinio: str | None, prazo_s: int) -> str:
    from patchright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.connect_over_cdp(CDP)
        pg = await b.contexts[0].new_page()
        try:
            await pg.goto(URL, wait_until="domcontentloaded", timeout=60000)
            await pg.wait_for_timeout(4000)
            temp = pg.locator('[aria-label*="momentâneo"], [aria-label*="temporary" i]').first
            if await temp.count():
                await temp.click()
                await pg.wait_for_timeout(1500)
            if raciocinio:
                await pg.locator('[data-test-id="bard-mode-menu-button"]').click()
                await pg.wait_for_timeout(800)
                await pg.get_by_text("Nível de raciocínio").click()
                await pg.wait_for_timeout(800)
                await pg.get_by_text(raciocinio, exact=True).click()
                await pg.wait_for_timeout(800)
                await pg.keyboard.press("Escape")
            ed = pg.locator("rich-textarea .ql-editor").first
            await ed.click()
            await ed.evaluate("(el, t) => { el.innerText = t; el.dispatchEvent(new Event('input', {bubbles: true})); }",
                              texto)
            await pg.wait_for_timeout(1500)
            n0 = await pg.locator("model-response").count()
            await pg.locator('button[aria-label*="Enviar"], button[aria-label*="Send" i]').first.click()
            # pronto = nova resposta presente e o botão de parar sumiu por 5 s seguidos
            limite, quieto = prazo_s, 0
            while limite > 0 and quieto < 5:
                await pg.wait_for_timeout(1000)
                limite -= 1
                gerando = await pg.locator('button[aria-label*="Parar"], button[aria-label*="Stop" i]').count()
                tem = await pg.locator("model-response").count() > n0
                quieto = quieto + 1 if (tem and not gerando) else 0
            if quieto < 5:
                return ""
            ult = pg.locator("model-response").last
            cod = ult.locator("code")
            if await cod.count():
                return "\n".join([await cod.nth(i).inner_text() for i in range(await cod.count())])
            return await ult.locator("message-content").first.inner_text()
        finally:
            await pg.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raciocinio", default=None, help="opção do submenu «Nível de raciocínio», texto exato")
    ap.add_argument("--prazo", type=int, default=900)
    a = ap.parse_args(argv)
    sys.stdout.write(asyncio.run(perguntar(sys.stdin.read(), a.raciocinio, a.prazo)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
