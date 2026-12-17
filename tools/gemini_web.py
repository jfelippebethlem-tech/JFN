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
import os
import shutil
import sys
import tempfile

CDP = "http://localhost:9333"
LIMITE_CAIXA = 8000
MSG_ANEXO = ("O arquivo entrada.txt contém, na íntegra, as instruções e os dados desta tarefa. Siga as instruções do "
             "arquivo exatamente e responda só o que elas pedem.")
# 16/12/2026: o site renderiza «R$ … R$» como fórmula (LaTeX) e o texto copiado da resposta sai picado (JSON inválido,
# citação deformada). Dentro de bloco de código nada é renderizado — a resposta é pedida num bloco só.
MSG_BLOCO = "\n\nEntregue a resposta inteira dentro de UM único bloco de código (```), sem nada fora dele."
URL = "https://gemini.google.com/app"


async def perguntar(texto: str, raciocinio: str | None, prazo_s: int, modo: str | None = None) -> str:
    from patchright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.connect_over_cdp(CDP)
        pg = await b.contexts[0].new_page()
        await pg.set_viewport_size({"width": 1400, "height": 900})
        pasta = None
        try:
            await pg.goto(URL, wait_until="domcontentloaded", timeout=60000)
            await pg.wait_for_timeout(4000)
            temp = pg.locator('[aria-label*="momentâneo"], [aria-label*="temporary" i]').first
            if await temp.count():
                await temp.click()
                await pg.wait_for_timeout(1500)
            menu = pg.locator('[data-test-id="bard-mode-menu-button"]')
            if modo:
                # 16/12/2026 22h: o menu virou «Auto / Ajuda no dia a dia (4 Hydrogen) / Neon / Carbon» — o modo é
                # escolhido pelo nome; sem ele a rodada parava esperando o submenu antigo
                await menu.click()
                await pg.wait_for_timeout(800)
                await pg.get_by_text(modo, exact=True).first.click()
                await pg.wait_for_timeout(800)
            if raciocinio:
                await menu.click()
                await pg.wait_for_timeout(800)
                sub = pg.get_by_text("Nível de raciocínio")
                if await sub.count():
                    await sub.first.click()
                    await pg.wait_for_timeout(800)
                    await pg.get_by_text(raciocinio, exact=True).first.click()
                    await pg.wait_for_timeout(800)
                else:
                    print(f"gemini_web: sem «Nível de raciocínio» no menu; segue sem {raciocinio!r}", file=sys.stderr)
                await pg.keyboard.press("Escape")
            ed = pg.locator("rich-textarea .ql-editor").first
            if len(texto) > LIMITE_CAIXA:
                # 16/12/2026: a caixa de texto não aceita uma fatia inteira (~100 mil caracteres) e nada era enviado;
                # o texto vai INTEIRO como anexo .txt e a mensagem só manda seguir o anexo
                pasta = tempfile.mkdtemp(prefix="jfn_gemini_")
                arq = os.path.join(pasta, "entrada.txt")
                with open(arq, "w", encoding="utf-8") as fh:
                    fh.write(texto)
                await pg.locator("input[type=file]").first.set_input_files(arq)
                await pg.wait_for_timeout(6000)
                await ed.click()
                await pg.keyboard.type(MSG_ANEXO + MSG_BLOCO.replace("\n", " "))
            else:
                await ed.click()
                await ed.evaluate("(el, t) => { el.innerText = t; el.dispatchEvent(new Event('input', {bubbles: true})); }",
                                  texto + MSG_BLOCO)
            await pg.wait_for_timeout(1500)
            n0 = await pg.locator("model-response").count()
            await pg.locator('button[aria-label="Enviar mensagem"], button[aria-label*="Send message" i]').first.click()
            # pronto = nova resposta presente, botão de parar ausente E o texto parado de crescer por 8 s seguidos
            # (16/12/2026: só o botão cortava a resposta no meio — 11 de 24 JSON inválidos na bancada)
            limite, quieto, tam = prazo_s, 0, -1
            while limite > 0 and quieto < 8:
                await pg.wait_for_timeout(1000)
                limite -= 1
                gerando = await pg.locator('button[aria-label*="Parar"], button[aria-label*="Stop" i]').count()
                tem = await pg.locator("model-response").count() > n0
                agora = len(await pg.locator("model-response").last.inner_text()) if tem else -1
                quieto = quieto + 1 if (tem and not gerando and agora == tam) else 0
                tam = agora
            if quieto < 8:
                return ""
            ult = pg.locator("model-response").last
            cod = ult.locator("code")
            if await cod.count():
                # 16/12/2026: o DOM do site repete o mesmo bloco (cópia de realce) — sem tirar a repetição o JSON vinha dobrado
                return "\n".join(dict.fromkeys([await cod.nth(i).inner_text() for i in range(await cod.count())]))
            return await ult.locator("message-content").first.inner_text()
        finally:
            await pg.close()
            if pasta:
                shutil.rmtree(pasta, ignore_errors=True)          # o anexo não fica no disco


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raciocinio", default=None, help="opção do submenu «Nível de raciocínio», texto exato")
    ap.add_argument("--modo", default=None, help="opção do menu de modos, texto exato (ex.: «Ajuda no dia a dia»)")
    ap.add_argument("--prazo", type=int, default=900)
    a = ap.parse_args(argv)
    sys.stdout.write(asyncio.run(perguntar(sys.stdin.read(), a.raciocinio, a.prazo, a.modo)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
