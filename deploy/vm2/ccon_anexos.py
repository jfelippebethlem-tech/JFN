# -*- coding: utf-8 -*-
"""Baixa os ANEXOS (inteiro teor) dos contratos da Prefeitura do Rio pelo CCON (VM-2).

Porta: ContasRio → coluna "Anexos (Inteiro Teor)" → ``siafic-apps-externas.rio.rj.gov.br/ccon-web/?contrato=N``.
A página tem um desafio aritmético client-side e a API (``/ccon-api``) só responde ao próprio
navegador (F5 reseta HTTP puro) — por isso tudo acontece dentro do Playwright, por cliques.
Anexos típicos: contrato assinado, projeto básico/TR, ofício "autorizo", despachos do SEI.

Entrada: os CSVs ``data/contasrio/contratos_<ano>.csv`` (contasrio_export.py).
Saída: ``data/ccon.db::ccon_anexo`` (texto extraído; PDF escaneado → OCR das 6 primeiras páginas)
+ cópia em ``~/shared-brain/ccon.db`` (Syncthing → VM-1 ``tools/contasrio_ingest.py``).

    .venv/bin/python ccon_anexos.py --max 40 --segundos 1500
    .venv/bin/python ccon_anexos.py --contrato 2611958        # um só, verboso
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from ocr_integral import INCOMPLETO, PRAZO_S, faltou_tempo, ocr_pdf

RAIZ = Path(__file__).resolve().parent
DB = RAIZ / "data" / "ccon.db"
CSV_DIR = RAIZ / "data" / "contasrio"
SHARED = Path.home() / "shared-brain" / "ccon.db"
CCON = "https://siafic-apps-externas.rio.rj.gov.br/ccon-web/?contrato={c}"
_RX_CONTRATO = re.compile(r"ccon-web/\?contrato=(\d+)")
_RX_DESAFIO = re.compile(r"(\d+)\s*([+\-×x*])\s*(\d+)")

DDL = """
CREATE TABLE IF NOT EXISTS ccon_anexo (
    contrato TEXT NOT NULL, anexo_id INTEGER NOT NULL, tipo TEXT, descricao TEXT, arquivo TEXT,
    media_type TEXT, n_bytes INTEGER, texto TEXT, erro TEXT, capturado_em TEXT, PRIMARY KEY (contrato, anexo_id));
CREATE TABLE IF NOT EXISTS ccon_contrato (
    contrato TEXT PRIMARY KEY, n_anexos INTEGER, erro TEXT, capturado_em TEXT);
"""


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _brl(s: str) -> float:
    try:
        return float((s or "0").strip().replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


def contratos_dos_csv(csv_dir: Path = CSV_DIR) -> list[tuple[str, float, str]]:
    """(id CCON, total pago, ano) de todos os CSVs, sem repetição, maiores pagamentos primeiro
    dentro do ano mais recente primeiro."""
    vistos: dict[str, tuple[float, str]] = {}
    for arq in sorted(csv_dir.glob("contratos_*.csv"), reverse=True):
        with open(arq, encoding="latin-1", newline="") as f:
            rows = list(csv.reader(f, delimiter=";"))
        for r in rows[2:]:
            if len(r) < 19:
                continue
            m = _RX_CONTRATO.search(r[13])
            if m and m.group(1) not in vistos:
                vistos[m.group(1)] = (_brl(r[18]), r[4].strip())
    return sorted(((c, v, a) for c, (v, a) in vistos.items()), key=lambda x: (x[2], x[1]), reverse=True)


def extrair_texto(path: Path, prazo_s: float = PRAZO_S) -> str:
    """PDF → pdftotext; sem camada de texto → OCR de todas as páginas. Outros formatos → ''."""
    if path.suffix.lower() != ".pdf" and path.read_bytes()[:5] != b"%PDF-":
        return ""
    r = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=180)
    texto = r.stdout.decode("utf-8", "replace").strip()
    # camada de texto "de verdade" ou só um carimbo (extrato de 2 MB com 284 chars) → OCR
    if len(texto) >= 40 and (len(texto) >= 500 or path.stat().st_size < 300_000):
        return texto
    return ocr_pdf(path, prazo_s) or texto


async def _resolver_desafio(page) -> bool:
    try:
        await page.wait_for_selector("#captcha-challenge", state="visible", timeout=8000)
    except PlaywrightError:
        return True   # já validado na sessão
    m = _RX_DESAFIO.match((await page.inner_text("#captcha-challenge")).strip())
    if not m:
        return False
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    r = a + b if op == "+" else a - b if op == "-" else a * b
    await page.fill("#captcha-answer", str(r))
    await page.click("#captcha-submit")
    return True



_FETCH_JS = """async (u)=>{const r=await fetch(u,{credentials:'include'});
    const b=new Uint8Array(await r.arrayBuffer()); let s='';
    for(let i=0;i<b.length;i+=8192) s+=String.fromCharCode.apply(null,b.subarray(i,i+8192));
    return {status:r.status, ct:r.headers.get('content-type')||'', b64:btoa(s)};}"""
FETCH_MAX_BYTES = 40_000_000   # acima disso o base64 pesa demais no evaluate → aba nova


class HttpDefinitivo(PlaywrightError):
    """Resposta HTTP de erro do próprio CCON: registrar e seguir, sem fallback."""


async def _baixar(page, href: str, alvo: Path, tamanho: int | None) -> None:
    """1º fetch DENTRO da página (mesma pilha TLS/cookies do app; 5/5 no contrato 2518004, mesmo com o
    loop bloqueado entre anexos); 2º aba nova + evento de download (perdia 1 em 3 sem motivo visível)."""
    if not tamanho or tamanho <= FETCH_MAX_BYTES:
        try:
            out = await page.evaluate(_FETCH_JS, href)
            if out.get("status") == 200:
                import base64
                alvo.write_bytes(base64.b64decode(out["b64"]))
                return
            # 5xx do servidor é definitivo para ESTE anexo (medido 15/09: contrato 2601251) — não esperar 60 s numa aba
            raise HttpDefinitivo(f"fetch HTTP {out.get('status')}")
        except HttpDefinitivo:
            raise
        except PlaywrightError as e1:
            ultimo = e1
            print(f"  fetch falhou ({str(e1)[:200]}) → aba nova", flush=True)
    else:
        ultimo = PlaywrightError("arquivo grande: direto para aba nova")
    aba = await page.context.new_page()
    try:
        espera = asyncio.ensure_future(aba.wait_for_event("download", timeout=60000))
        try:
            resp = await aba.goto(href, timeout=60000)
        except PlaywrightError:
            resp = None   # "Download is starting" é o esperado
        if resp is not None:
            espera.cancel()
            corpo = " ".join((await aba.inner_text("body")).split())[:160]
            raise PlaywrightError(f"{ultimo}; sem download: HTTP {resp.status} {corpo}")
        d = await espera
        await d.save_as(str(alvo))
    finally:
        await aba.close()

async def capturar_contrato(page, contrato: str, pasta: Path, *, diag=None) -> dict:
    """Abre a página do contrato, lê a lista de anexos (JSON da API interceptado) e baixa cada um
    por clique em 'Download'. Retorna {anexos:[...], baixados:[(item, arquivo)]} ou {erro}; o texto é de `ler_textos`."""
    lista: list[dict] = []

    async def _resp(r):
        if "ccon-api/api/anexos?" in r.url and r.status == 200:
            try:
                lista.extend(await r.json())
            except (PlaywrightError, ValueError):
                pass
    page.on("response", _resp)
    try:
        await page.goto(CCON.format(c=contrato), wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(2)
        if not await _resolver_desafio(page):
            return {"erro": "desafio ilegível"}
        for _ in range(30):
            await asyncio.sleep(1)
            txt = await page.inner_text("body")
            if lista or "Nenhum anexo" in txt or "Erro" in txt[:400]:
                break
        if not lista:
            txt1 = " ".join((await page.inner_text("body")).split())
            return {"anexos": [], "erro": None if "Nenhum anexo" in txt1 else f"sem lista: {txt1[-160:]}"}
        await asyncio.sleep(6)   # a página ainda renderiza/instrumenta (Dynatrace) — o bisect só funcionou com esta folga
        pasta.mkdir(parents=True, exist_ok=True)
        saida = []
        # clique no <a download> cancelava 2 em 6 (Chromium); navegar uma aba nova até o link baixa
        # todos (medido no contrato 2512362, 13/09/2026).
        hrefs = await page.evaluate("()=>[...document.querySelectorAll('a.btn-download')].map(a=>a.href)")
        por_id = {m.group(1): h for h in hrefs for m in [re.search(r"anexos/(\d+)/download", h)] if m}
        # FASE 1 — baixar TUDO antes de extrair qualquer texto: um subprocesso (pdftotext) entre dois
        # fetches deixa a página sem rede ("Failed to fetch" em 4 de 5; medido 13/09, thread ou não).
        baixados: list[tuple[dict, Path]] = []
        for item in list(lista):   # snapshot: a recarga da página (após erro) dispara o listener e estenderia a lista em laço
            nome = re.sub(r"[^\w.\-]+", "_", item.get("nomeArquivo") or f"anexo_{item['id']}")[:150]
            alvo = pasta / f"{item['id']}_{nome}"
            href = por_id.get(str(item["id"]))
            if not href:
                saida.append({**item, "arquivo": None, "n_bytes": None, "texto": None, "erro": "sem link de download"})
                continue
            try:
                await _baixar(page, href, alvo, item.get("tamanho"))
                baixados.append((item, alvo))
            except (PlaywrightError, OSError) as e:  # um anexo não derruba o contrato
                saida.append({**item, "arquivo": None, "n_bytes": None, "texto": None, "erro": f"{type(e).__name__}: {str(e)[:120]}"})
                if diag:
                    diag(f"  {contrato} anexo {item['id']} ERRO {type(e).__name__}: {str(e)[:160]}")
                # depois de um erro a página fica surda ("Failed to fetch" nos seguintes): recarrega o contrato (token novo)
                try:
                    await page.goto(CCON.format(c=contrato), wait_until="domcontentloaded", timeout=60000)
                    await asyncio.sleep(2)
                    await _resolver_desafio(page)
                    await asyncio.sleep(4)
                    hrefs = await page.evaluate("()=>[...document.querySelectorAll('a.btn-download')].map(a=>a.href)")
                    por_id = {m.group(1): h for h in hrefs for m in [re.search(r"anexos/(\d+)/download", h)] if m}
                except PlaywrightError:
                    pass
            await asyncio.sleep(2)   # ritmo: um anexo por vez, sem rajada
        return {"anexos": saida, "baixados": baixados}
    finally:
        page.remove_listener("response", _resp)


def ler_textos(contrato: str, r: dict, fim: float, rodada_s: float, *, diag=None) -> dict:
    """FASE 2 — texto (pdftotext/OCR), fora do prazo de 600 s da captura e até `fim` (relógio `time.time()`). 26/12/2026: dentro dele, o
    OCR de um anexo longo estourava o prazo e levava junto o texto dos já lidos."""
    saida = r["anexos"]
    for item, alvo in r.pop("baixados", []):
        base = {**item, "arquivo": alvo.name, "n_bytes": alvo.stat().st_size}
        prazo = max(0.0, fim - time.time())
        try:
            texto = extrair_texto(alvo, prazo)
        except (OSError, subprocess.SubprocessError) as e:
            saida.append({**base, "texto": None, "erro": f"{type(e).__name__}: {str(e)[:120]}"})
            continue
        saida.append({**base, "texto": texto, "erro": INCOMPLETO if faltou_tempo(texto, prazo, rodada_s) else None})
        if diag:
            diag(f"  {contrato} anexo {item['id']} {item.get('tipoAnexoNome')} · {base['n_bytes']} B → {len(texto)} chars")
    # 5xx definitivo do servidor não devolve o contrato à fila (voltaria toda noite pelo mesmo erro)
    com_erro = sum(1 for a in saida if a.get("erro") and not str(a["erro"]).startswith("HttpDefinitivo"))
    return {"anexos": saida, "erro": r.get("erro") or (f"{com_erro} anexo(s) com erro" if com_erro else None)}


def gravar(con: sqlite3.Connection, contrato: str, r: dict) -> None:
    # 27/12/2026: 62 de 66 anexos deram HTTP 500 numa noite e nenhum voltaria. O 1º erro do servidor devolve o contrato à
    # fila; repetido em outra rodada, aí sim é definitivo.
    antes = {x[0] for x in con.execute("SELECT anexo_id FROM ccon_anexo WHERE contrato = ? AND erro LIKE 'HttpDefinitivo%'", (contrato,))}
    novos = sum(1 for a in r.get("anexos") or [] if str(a.get("erro") or "").startswith("HttpDefinitivo") and a["id"] not in antes)
    if novos and not r.get("erro"):
        r = {**r, "erro": f"{novos} anexo(s) com erro do servidor, 1a tentativa"}
    for a in r.get("anexos") or []:
        con.execute("INSERT OR REPLACE INTO ccon_anexo VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (contrato, a["id"], a.get("tipoAnexoNome"), a.get("descricao"), a.get("arquivo"),
                     a.get("mediaType"), a.get("n_bytes"), a.get("texto"), a.get("erro"), _now()))
    con.execute("INSERT OR REPLACE INTO ccon_contrato VALUES (?,?,?,?)",
                (contrato, len(r.get("anexos") or []), r.get("erro"), _now()))
    con.commit()


async def lote(maxn: int, segundos: int, so: str | None = None) -> dict:
    con = sqlite3.connect(DB, timeout=60)
    con.executescript(DDL)
    if so:
        fila = [(so, 0.0, "")]
    else:
        situacao = dict(con.execute("SELECT contrato, erro FROM ccon_contrato"))
        pend = [c for c in contratos_dos_csv() if situacao.get(c[0], "nunca") is not None]
        fila = sorted(pend, key=lambda c: c[0] in situacao)[:maxn]      # quem já falhou vai para depois dos nunca tentados
    print(f"{_now()} ccon: {len(fila)} contrato(s) na fila (teto {maxn}, {segundos}s)", flush=True)
    ini, ok, err, n_anexos = time.time(), 0, 0, 0
    def diag(m):
        print(m, flush=True)
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await b.new_context(accept_downloads=True)
        page = await ctx.new_page()
        try:
            for contrato, _, ano in fila:
                if time.time() - ini > segundos:
                    break
                try:
                    r = await asyncio.wait_for(capturar_contrato(page, contrato, RAIZ / "data" / "ccon" / contrato, diag=diag), 600)
                    if r.get("baixados") or r.get("anexos"):
                        r = await asyncio.to_thread(ler_textos, contrato, r, ini + segundos, segundos, diag=diag)
                except (PlaywrightError, OSError, asyncio.TimeoutError, sqlite3.Error) as e:
                    r = {"erro": f"{type(e).__name__}: {str(e)[:150]}"}
                gravar(con, contrato, r)
                ok += 0 if r.get("erro") else 1
                err += 1 if r.get("erro") else 0
                n_anexos += len(r.get("anexos") or [])
        finally:
            await b.close()
    con.close()
    try:
        SHARED.parent.mkdir(exist_ok=True)
        shutil.copy2(DB, SHARED)
    except OSError as e:
        print(f"cópia p/ shared-brain falhou: {e}", flush=True)
    res = {"contratos_ok": ok, "contratos_erro": err, "anexos": n_anexos}
    print(f"{_now()} ccon fim: {res}", flush=True)
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--segundos", type=int, default=1500)
    ap.add_argument("--contrato", default=None)
    a = ap.parse_args()
    asyncio.run(lote(a.max, a.segundos, a.contrato))


if __name__ == "__main__":
    main()
