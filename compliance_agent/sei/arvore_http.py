# -*- coding: utf-8 -*-
"""Árvore e "Gerar PDF" do SEI por requisição direta, na sessão que o navegador da casa já abriu (25/12/2026).

Medido no it-campo: a pesquisa avançada do SEI leva 14,9 s no SERVIDOR (busca em texto) para abrir um processo cujo número
já se sabe; a pesquisa rápida do topo da página abre o mesmo processo sem essa busca. E a página completa pede ~480 arquivos
estáticos por processo para mostrar uma lista que vem inteira em 1 a 3 respostas.

  1. GET  /sei/                     → formulário `frmProtocoloPesquisaRapida` (endereço assinado pelo SEI)
  2. POST pesquisa rápida           → página do processo, com o endereço do quadro `ifrArvore`
  3. GET  procedimento_visualizar   → `Nos[]` (documentos) e `Pastas[]` (pastas fechadas, com a lista de protocolos)
  4. POST procedimento_paginar      → os documentos de cada pasta fechada

Só endereços que o próprio SEI escreveu na página: nenhum `infra_hash` é montado aqui (endereço adulterado derruba o contexto
da sessão no servidor; ver `_conteudo_doc`). Só leitura. Qualquer resposta fora do esperado vira `RespostaInesperada`, e quem
chama segue pelo caminho do navegador. HTTP 200 não prova nada: a árvore só vale se o processo é o pedido e se TODOS os
protocolos que as pastas declaram apareceram.

DESLIGADO por padrão: `JFN_SEI_ARVORE_HTTP=1` liga (interruptor `sei_arvore_http`)."""
from __future__ import annotations

import html as H
import os
import re
import time
import urllib.parse as U
from dataclasses import dataclass
from pathlib import Path

ENV = "JFN_SEI_ARVORE_HTTP"
RAIZ_SEI = "https://sei.rj.gov.br/sei/"
VIA = "http"
TIMEOUT_MS = 60_000
TIMEOUT_GERAR_MS = 360_000                    # o SEI monta o PDF do lote antes de responder (medido: 1 a 14 s)
TETO_DOWNLOAD_MS = 360_000

_RX_FORM_RAPIDA = re.compile(r'<form\b[^>]*\bid="frmProtocoloPesquisaRapida"[^>]*>', re.I)
_RX_ACTION = re.compile(r'\baction="([^"]+)"', re.I)
_RX_ARVORE = re.compile(r"controlador\.php\?acao=procedimento_visualizar&[^\"'\s<>]*")
_RX_PASTA = re.compile(r"Pastas\[(\d+)\]\['(link|protocolos)'\]\s*=\s*'([^']*)'")
_RX_GERAR = re.compile(r"controlador\.php\?acao=procedimento_gerar_pdf[^\"'\\\s<>]*")
_RX_BAIXAR = re.compile(r"controlador\.php\?acao=exibir_arquivo[^\"'\\\s<>]*")
_RX_ERRO_DOC = re.compile(r'Erro na manipula\w+ do documento "([^"]+)"')
_RX_RELACIONADO = re.compile(r'<a\b[^>]*href="[^"]*acao=procedimento_(?:trabalhar|visualizar)&[^"]*"[^>]*>(.*?)</a>', re.S | re.I)


class RespostaInesperada(RuntimeError):
    """O SEI não devolveu o que este caminho sabe ler: o chamador usa o navegador."""


@dataclass
class Resposta:
    status: int
    url: str
    tipo: str
    corpo: bytes

    @property
    def texto(self) -> str:
        return self.corpo.decode("cp1252", "replace")       # o SEI declara iso-8859-1; o navegador lê como cp1252


def ligado() -> bool:
    return os.environ.get(ENV, "0") == "1"


def transporte(ctx):
    """`pedir(url, form=None)` sobre o cliente HTTP do contexto do navegador (mesmos cookies, já usado nos anexos)."""
    async def pedir(url: str, form: dict | None = None) -> Resposta:
        if form is None:
            r = await ctx.request.get(url, timeout=TIMEOUT_MS)
        else:
            r = await ctx.request.post(url, timeout=TIMEOUT_GERAR_MS if "gerar_pdf" in url else TIMEOUT_MS, data=codificar(form),
                                       headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            return Resposta(r.status, r.url, (r.headers.get("content-type") or "").lower(), await r.body())
        finally:
            await r.dispose()
    return pedir


def codificar(form: dict) -> bytes:
    return U.urlencode(form, encoding="cp1252", errors="replace").encode("ascii")


def _pagina(r: Resposta, passo: str) -> str:
    """O HTML da resposta, ou RespostaInesperada: outro status, tela de login, firewall ou corpo que não é página."""
    if r.status != 200:
        raise RespostaInesperada(f"{passo}: HTTP {r.status}")
    if not r.url.startswith(RAIZ_SEI) or "login.php" in r.url:
        raise RespostaInesperada(f"{passo}: sessão caiu no login")
    if "html" not in r.tipo:
        raise RespostaInesperada(f"{passo}: veio {r.tipo[:40] or 'sem tipo'}, não página")
    t = r.texto
    if "Web Page Blocked" in t or "Attack ID" in t:
        raise RespostaInesperada(f"{passo}: página do firewall")
    return t


def _abs(url: str) -> str:
    u = U.urljoin(RAIZ_SEI, H.unescape(url))
    if not u.startswith(RAIZ_SEI):
        raise RespostaInesperada("endereço fora do SEI")
    return u


def _achar(rx: re.Pattern, pagina: str, passo: str) -> str:
    m = rx.search(pagina)
    if not m:
        raise RespostaInesperada(f"{passo}: endereço não está na página")
    return _abs(m.group(m.lastindex or 0))


def nos(pagina: str) -> list[list[str | None]]:
    """Argumentos de cada `new infraArvoreNo(...)` (`None` = null). Puro."""
    fora = []
    for m in re.finditer(r"new\s+infraArvoreNo\(", pagina):
        args, i = [], m.end()
        while i < len(pagina):
            c = pagina[i]
            if c == '"':
                j, s = i + 1, []
                while j < len(pagina) and pagina[j] != '"':
                    j += pagina[j] == "\\"
                    s.append(pagina[j:j + 1])
                    j += 1
                args.append("".join(s))
                i = j + 1
            elif c == ")":
                break
            elif c in ", \n\r\t":
                i += 1
            else:
                j = i
                while j < len(pagina) and pagina[j] not in ",)":
                    j += 1
                args.append(None)
                i = j
        fora.append(args)
    return fora


def _documentos(lista: list[list[str | None]]) -> list[dict]:
    out = []
    for a in lista:
        if len(a) < 7 or a[0] != "DOCUMENTO" or "id_documento=" not in (a[3] or ""):
            continue
        t = H.unescape(a[6] or a[5] or "").strip()
        out.append({"texto": t[:120], "titulo": t[:160], "url": _abs(a[3]), "restrito": False})
    return out


def _so_digitos(t: str) -> str:
    return re.sub(r"\D", "", t or "")


async def ler(pedir, processo: str) -> dict:
    """{documentos, relacionados, via, tempos, url_pdf} com a árvore INTEIRA, ou {documentos: [], restrito: frase} quando o SEI
    responde que o processo é restrito à unidade. O resto é RespostaInesperada."""
    from tools.sei_reader import aviso_restrito
    alvo = _so_digitos(processo)
    if len(alvo) != 16:
        raise RespostaInesperada(f"número fora do padrão: {processo!r}")
    tempos, t0 = {}, time.monotonic()

    def marco(k):
        tempos[k] = round(time.monotonic() - t0 - sum(tempos.values()), 2)
    pg = _pagina(await pedir(RAIZ_SEI), "início")
    form = _RX_FORM_RAPIDA.search(pg)
    if not form:
        raise RespostaInesperada("início: sem o campo de pesquisa rápida (sessão caiu?)")
    acao = _achar(_RX_ACTION, form.group(0), "pesquisa rápida")
    marco("inicio_s")
    numero = f"SEI-{alvo[:6]}/{alvo[6:12]}/{alvo[12:]}"
    pg = _pagina(await pedir(acao, {"txtPesquisaRapida": numero}), "pesquisa rápida")
    marco("submeter_s")
    aviso = aviso_restrito(H.unescape(pg))
    if aviso:
        if alvo not in _so_digitos(aviso):
            raise RespostaInesperada("aviso de restrito de outro processo")
        return {"documentos": [], "relacionados": [], "via": VIA, "restrito": aviso, "tempos": tempos}
    pg = _pagina(await pedir(_achar(_RX_ARVORE, pg, "página do processo")), "árvore")
    lista = nos(pg)
    if not lista or lista[0][0] != "PROCESSO" or alvo not in {_so_digitos(x) for x in lista[0][5:7] if x}:
        raise RespostaInesperada("a árvore não é a do processo pedido")
    marco("arvore_s")
    pastas: dict[str, dict] = {}
    for n, k, v in _RX_PASTA.findall(pg):
        pastas.setdefault(n, {})[k] = v
    todos, vistos = list(lista), {a[1] for a in lista if len(a) > 1}
    abertos = "\u00a5".join(a[1] for a in lista if len(a) > 1 and a[1])
    for n in sorted(pastas, key=int):
        ids = [x for x in pastas[n].get("protocolos", "").split(",") if x]
        filhos = {a[1] for a in lista if len(a) > 2 and a[2] == f"PASTA{n}"} - {"AGUARDE" + n}
        if filhos and len(filhos) >= len(ids):
            continue                                         # pasta que o SEI já mandou aberta
        r = _pagina(await pedir(_abs(pastas[n].get("link") or ""), {
            "hdnArvore": abertos, "hdnPastaAtual": f"PASTA{n}", "hdnProtocolos": pastas[n].get("protocolos", "")}),
            f"pasta {n}")
        novos = nos(r)
        if not r.lstrip().startswith("OK") or len(novos) < len(ids):
            raise RespostaInesperada(f"pasta {n}: {len(novos)} de {len(ids)} protocolos")
        todos += [a for a in novos if a[1] not in vistos]
        vistos |= {a[1] for a in novos}
    marco("pastas_s")
    docs, ja = [], set()
    for d in _documentos(todos):
        i = re.search(r"id_documento=(\d+)", d["url"]).group(1)
        if i not in ja:
            ja.add(i)
            docs.append(d)
    if not docs:
        raise RespostaInesperada("árvore sem documento")
    rel = [{"texto": " ".join(H.unescape(re.sub(r"<[^>]+>", " ", t)).split())} for t in _RX_RELACIONADO.findall(pg)]
    pdf = _RX_GERAR.search(pg)
    return {"documentos": docs, "relacionados": [r for r in rel if r["texto"]], "via": VIA, "tempos": tempos,
            "url_pdf": _abs(pdf.group(0)) if pdf else None, "n_pastas": len(pastas)}


def pela_aba(pg):
    """`baixar(url, destino)` pelo próprio navegador. Medido em 25/12/2026: o PDF de um lote (92 MB) levou 218 s pelo
    cliente HTTP do Playwright (0,4 MB/s, 3 medidas iguais); o navegador baixa o mesmo lote inteiro em menos de 30 s."""
    from playwright.async_api import Error as PWError

    async def baixar(url: str, destino: Path) -> None:
        async with pg.expect_download(timeout=TETO_DOWNLOAD_MS) as espera:
            try:
                await pg.goto(url, timeout=TETO_DOWNLOAD_MS)
            except PWError as e:                 # navegação que vira download termina em erro: é o esperado
                if "ERR_ABORTED" not in str(e) and "Download is starting" not in str(e):
                    raise
        await (await espera.value).save_as(str(destino))
    return baixar


async def pedir_lote(pedir, baixar, url_pdf: str, valor: str, destino: Path) -> tuple[str, str]:
    """O "Gerar PDF" de um lote; mesma resposta de `sei_integra_completa._pedir_lote_sei`: ("ok", "") com o PDF em
    `destino`, ("erro_doc", título) ou ("erro_500", texto). `baixar` = `pela_aba(pg)`."""
    try:
        pg = _pagina(await pedir(url_pdf), "formulário do PDF")
        form = re.search(r'<form\b[^>]*\bid="frmProcedimentoPdf"[^>]*>', pg)
        if not form:
            raise RespostaInesperada("formulário do PDF não veio")
        pg = _pagina(await pedir(_achar(_RX_ACTION, form.group(0), "formulário do PDF"), {
            "hdnInfraTipoPagina": "2", "hdnDocumentosExceto": "", "rdoTipo": "A", "hdnDocumentosApenas": valor,
            "hdnFlagGerar": "1"}), "geração do PDF")
        erro = _RX_ERRO_DOC.search(H.unescape(pg))
        if erro:
            return "erro_doc", erro.group(1)
        await baixar(_achar(_RX_BAIXAR, pg, "PDF gerado"), destino)
    except RespostaInesperada as e:
        return "erro_500", str(e)
    with open(destino, "rb") as f:
        if f.read(5) != b"%PDF-":
            return "erro_500", "o arquivo baixado não é PDF"
    return "ok", ""


async def tentar(ctx, processo: str) -> dict | None:
    """`ler` na sessão do contexto; None = desligado ou resposta fora do esperado (o chamador segue pelo navegador)."""
    if not ligado():
        return None
    import asyncio

    from playwright.async_api import Error as PWError
    try:
        return await ler(transporte(ctx), processo)
    except (RespostaInesperada, PWError, asyncio.TimeoutError) as e:
        motivo = re.sub(r"infra_hash=\w+", "infra_hash=…", str(e))[:160]
        print(f"árvore por HTTP não serviu ({type(e).__name__}: {motivo}) — sigo pelo navegador", flush=True)
        return None
