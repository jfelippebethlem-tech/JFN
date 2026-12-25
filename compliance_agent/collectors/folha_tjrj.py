# -*- coding: utf-8 -*-
"""folha_tjrj — coletor da FOLHA do Tribunal de Justiça do RJ (Anexo VIII CNJ).

Fluxo (ASP.NET WebForms, reverse-engineering 2026-07-17):
  1. GET  https://www3.tjrj.jus.br/portalservidor/PortalCorpDetalheFolha.aspx  → __VIEWSTATE etc.
  2. POST (grConsulta=rbDetalhada + ddlMes + ddlAno + btnPesqGeral) → resposta traz
     <a id="ctl00_ConteudoPrincipal_lnkFile" href="…/GEDCacheWeb/…?GEDID=…"> (o ZIP do mês).
  3. GET do GEDID → ZIP com 1 HTML (Excel export) — tabela Anexo VIII: Nome | Lotação | Cargo | valores.

Sem CPF (o TJ não publica no Anexo VIII) — o cruzamento nomeados×candidatos é por NOME.
Grava direto em `registros_folha` (mesmo DB), órgão TJRJ. Certificado TLS incompleto → verify=False
(dado público, só-leitura; nenhuma credencial trafega).
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import warnings
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date

import httpx

from compliance_agent.collectors.arquivos import abrir_banco
from compliance_agent.collectors.formato import valor_br

warnings.filterwarnings("ignore")
_URL = "https://www3.tjrj.jus.br/portalservidor/PortalCorpDetalheFolha.aspx"
_H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
_FONTE = "tjrj_anexo8"
_ORGAO = ("TJRJ", "Tribunal de Justiça do Estado do RJ")
# 9/12/2026: o export do Excel preenche cada linha até a coluna 16.384 — 2024-07 tem 10,4 GB de HTML (5,5 MB em ZIP
# Deflate64) com ~460 KB por linha e os dados nas ~18 primeiras células. A leitura é em fluxo e cada linha é cortada
# depois desta célula; o texto inteiro na memória derrubaria a VM.
_MAX_CELULAS = 40
_PEDACO = 1 << 20


def _field(html: str, nome: str) -> str:
    m = re.search(rf'name="{re.escape(nome)}"[^>]*value="([^"]*)"', html)
    return m.group(1) if m else ""


def _cells(row: str) -> list[str]:
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", x)).strip()
            for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]


def baixar_mes(ano: int, mes: int, cli: httpx.Client) -> list[dict]:
    """Baixa e parseia a folha (Anexo VIII) de um mês. [] se o mês não tem arquivo."""
    h = cli.get(_URL).text
    data = {
        "__EVENTTARGET": "", "__EVENTARGUMENT": "", "__LASTFOCUS": "",
        "__VIEWSTATE": _field(h, "__VIEWSTATE"), "__VIEWSTATEGENERATOR": _field(h, "__VIEWSTATEGENERATOR"),
        "__EVENTVALIDATION": _field(h, "__EVENTVALIDATION"),
        "ctl00$ConteudoPrincipal$grConsulta": "rbDetalhada",
        "ctl00$ConteudoPrincipal$ddlMes": str(mes), "ctl00$ConteudoPrincipal$ddlAno": str(ano),
        "ctl00$ConteudoPrincipal$btnPesqGeral": "Pesquisar",
    }
    h2 = cli.post(_URL, data=data).text
    m = re.search(r'id="ctl00_ConteudoPrincipal_lnkFile"[^>]*href="([^"]+)"', h2) \
        or re.search(r'href="([^"]+GEDID=[^"]+)"', h2)
    if not m:
        return []
    return parsear(_pedacos_do_arquivo(cli.get(m.group(1)).content), f"{ano}-{mes:02d}")


def _pedacos_do_arquivo(blob: bytes) -> Iterator[str]:
    """O texto do arquivo do mês, em pedaços. O GED entregava um ZIP com 1 HTML; desde 2026 entrega o HTML direto
    (37 MB). 27/11/2026: o coletor só aceitava ZIP, descartava o HTML e concluía «sem publicação» — 06 e 08/2026
    existiam e nunca entraram. Outro formato: nada. 9/12/2026: ZIP Deflate64 (método 9, que o `zipfile` não lê —
    2024-07 parava a coleta TODA, e os meses de 2024-06 para trás nunca entravam) sai pelo `7z`."""
    if blob[:2] == b"PK":
        zf = zipfile.ZipFile(io.BytesIO(blob))
        info = zf.infolist()[0]
        if info.compress_type == 9:
            yield from _pedacos_7z(blob)
            return
        with zf.open(info) as f:
            while pedaco := f.read(_PEDACO):
                yield pedaco.decode("latin-1", errors="replace")
    elif blob.lstrip()[:1] == b"<":
        yield blob.decode("latin-1", errors="replace")


def _pedacos_7z(blob: bytes) -> Iterator[str]:
    sete = shutil.which("7z") or shutil.which("7za")
    if not sete:
        raise RuntimeError("ZIP Deflate64 e sem 7z/7za na máquina")
    with tempfile.NamedTemporaryFile(suffix=".zip") as tmp:
        tmp.write(blob)
        tmp.flush()
        proc = subprocess.Popen([sete, "x", "-so", tmp.name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while pedaco := proc.stdout.read(_PEDACO):
                yield pedaco.decode("latin-1", errors="replace")
        finally:
            proc.stdout.close()
            if proc.wait(timeout=60) != 0:
                raise RuntimeError(f"7z saiu com {proc.returncode} no ZIP Deflate64")


def _aparar(linha: str) -> str:
    """A linha até o fim da célula _MAX_CELULAS (o resto é preenchimento vazio do Excel)."""
    pos = 0
    for _ in range(_MAX_CELULAS):
        pos = linha.find("</td>", pos)
        if pos < 0:
            return linha
        pos += 5
    return linha[:pos]


def _linhas(pedacos: Iterable[str]) -> Iterator[str]:
    """As linhas `<tr>` do texto, aparadas, sem juntar o arquivo na memória."""
    buf = ""
    for pedaco in pedacos:
        buf += pedaco
        while True:
            i = buf.find("<tr")
            if i < 0:
                buf = buf[-3:]
                break
            j = buf.find("</tr>", i)
            if j < 0:
                buf = _aparar(buf[i:])
                break
            yield _aparar(buf[i:j])
            buf = buf[j + 5:]


def parsear(txt: str | Iterable[str], comp: str) -> list[dict]:
    """Linhas de servidor da tabela Anexo VIII (puro, sem rede). Aceita o texto ou os pedaços dele."""
    out: list[dict] = []
    col_total = None
    for row in _linhas([txt] if isinstance(txt, str) else txt):
        cs = _cells(row)
        # 9/12/2026: o bruto é a coluna «Total de Créditos (5)». O sub-cabeçalho dos RENDIMENTOS começa na 1ª coluna de
        # valor (a 4ª da linha do servidor). O «maior valor da linha» errava 788 de 21.692 linhas em 2024-07 (pegava a
        # Remuneração Paradigma, que é referência, não pagamento); fica só quando o cabeçalho não aparece.
        k = next((i for i, x in enumerate(cs) if x.lower().startswith("total de créditos")), None)
        if k is not None:
            col_total = k + 3
            continue
        # linha de servidor: nome (letras maiúsculas) + lotação + cargo + valores
        if len(cs) < 4 or not re.search(r"[A-ZÀ-Ú]{3,}", cs[0]) or "nome" in cs[0].lower():
            continue
        # o anexo gruda o número da nota de rodapé no nome («FRAGOSO1»): 7.030 nomes não casavam com nada (25/12/2026)
        nome, lotacao, cargo = re.sub(r"[\s\d.]+$", "", cs[0]), cs[1], cs[2]
        if not nome or len(nome) < 4 or re.match(r"(?i)(total|totais)\b", nome):
            continue                                     # «TOTAL GERAL:» entrava como servidor (R$ 85–147 mi/mês)
        bruto = valor_br(cs[col_total]) if col_total is not None and col_total < len(cs) else None
        if bruto is None:
            bruto = max(((valor_br(x) or 0.0) for x in cs[3:] if "," in x), default=0.0)
        if not cargo and not lotacao and not bruto:      # título de seção da planilha («ANEXO VIII», «MAGISTRADOS»…)
            continue
        out.append({"nome": nome, "lotacao": lotacao, "cargo": cargo, "competencia": comp,
                    "bruto": bruto})
    return out


def ingerir(regs: list[dict]) -> int:
    """Dedup em memória (1 leitura) + INSERT em lote (executemany) — evita 21k queries sob lock."""
    if not regs:
        return 0
    con = abrir_banco()
    con.execute("PRAGMA busy_timeout=60000")
    try:
        # 27/11/2026: a chave NÃO tinha o mês — quem já aparecera nunca era gravado nos meses seguintes (só os novos
        # entravam, com o mês da 1ª aparição). Agora é foto por competência.
        existentes = {(n, c, k) for n, c, k in con.execute(
            "SELECT nome, cargo, competencia FROM registros_folha WHERE fonte=?", (_FONTE,))}
        novos = [r for r in regs if (r["nome"], r["cargo"], r["competencia"]) not in existentes]
        # dedup interno do lote (o Anexo VIII repete nome em várias faixas)
        vistos: set = set()
        linhas = []
        for r in novos:
            k = (r["nome"], r["cargo"], r["competencia"])
            if k in vistos:
                continue
            vistos.add(k)
            linhas.append(("", r["nome"], _ORGAO[0], _ORGAO[1], r["cargo"], r["lotacao"],
                           r["competencia"], r["bruto"], _FONTE))
        con.executemany(
            "INSERT INTO registros_folha (cpf,nome,orgao_codigo,orgao_nome,cargo,vinculo,competencia,"
            "remuneracao_bruta,remuneracao_liquida,abonos,descontos,fonte,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,0,0,0,?,datetime('now'))", linhas)
        con.commit()
        return len(linhas)
    finally:
        con.close()


ANO_INICIAL = 2023          # o seletor do portal começa em 2023: antes disso a fonte não publica (INDISPONÍVEL)


def coletar(max_meses: int = 6) -> dict:
    """Folha por competência desde 2023-01 até o mês corrente (dono 27/11/2026: «desde 2020» — o TJRJ só publica a
    partir de 2023). Coleta os meses que FALTAM no banco, do mais recente para trás, no máximo `max_meses` com
    arquivo por execução (cada um ~37 MB). Mês sem publicação («Não existem dados») é declarado, nunca zero."""
    hoje = date.today()
    con = abrir_banco()
    try:
        tem = {c for (c,) in con.execute("SELECT DISTINCT competencia FROM registros_folha WHERE fonte=?", (_FONTE,))}
    finally:
        con.close()
    alvo, y, m = [], hoje.year, hoje.month
    while (y, m) >= (ANO_INICIAL, 1):
        if f"{y}-{m:02d}" not in tem:
            alvo.append((y, m))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    res = {"ok": True, "coletadas": [], "sem_publicacao": [], "falhas": [], "faltam": 0}
    with httpx.Client(verify=False, timeout=180, headers=_H, follow_redirects=True) as cli:
        for (y, m) in alvo:
            if len(res["coletadas"]) >= max_meses:
                break
            try:
                regs = baixar_mes(y, m, cli)
            except (httpx.HTTPError, zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError) as e:
                # 9/12/2026: um mês com defeito parava a coleta inteira (2024-07 travou 18 meses por semanas)
                res["falhas"].append(f"{y}-{m:02d}: {type(e).__name__}: {str(e)[:120]}")
                continue
            if regs:
                res["coletadas"].append(f"{y}-{m:02d}:{ingerir(regs)}")
            else:
                res["sem_publicacao"].append(f"{y}-{m:02d}")
    res["faltam"] = len(alvo) - len(res["coletadas"]) - len(res["sem_publicacao"])
    res["ok"] = not res["falhas"]
    return res


def reconferir_bruto(competencias: list[str], baixar=None) -> dict:
    """Recalcula o bruto dos meses JÁ gravados pela coluna «Total de Créditos (5)» (9/12/2026: antes era o maior valor
    da linha) — só UPDATE do valor das linhas que casam (nome, cargo, mês); nada é apagado e mês que falha fica como
    está. Homônimo com o mesmo cargo no mês (a ingestão guarda um só) fica com o 1º valor do arquivo, como na ingestão."""
    baixar = baixar or baixar_mes
    res: dict = {"meses": {}, "falhas": []}
    with httpx.Client(verify=False, timeout=180, headers=_H, follow_redirects=True) as cli:
        for comp in competencias:
            y, m = int(comp[:4]), int(comp[5:7])
            try:
                regs = baixar(y, m, cli)
            except (httpx.HTTPError, zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError) as e:
                res["falhas"].append(f"{comp}: {type(e).__name__}: {str(e)[:120]}")
                continue
            if not regs:
                res["falhas"].append(f"{comp}: arquivo sem linhas")
                continue
            novo: dict = {}
            for r in regs:
                novo.setdefault((r["nome"], r["cargo"]), r["bruto"])
            con = abrir_banco()
            con.execute("PRAGMA busy_timeout=60000")
            try:
                atual = con.execute("SELECT id, nome, cargo, remuneracao_bruta FROM registros_folha WHERE fonte=? "
                                    "AND competencia=?", (_FONTE, comp)).fetchall()
                mudar = [(novo[(n, c)], i) for i, n, c, v in atual
                         if (n, c) in novo and round(novo[(n, c)] or 0, 2) != round(v or 0, 2)]
                con.executemany("UPDATE registros_folha SET remuneracao_bruta=? WHERE id=?", mudar)
                con.commit()
            finally:
                con.close()
            res["meses"][comp] = {"linhas": len(atual), "corrigidas": len(mudar),
                                  "sem_par_no_arquivo": sum(1 for _, n, c, _ in atual if (n, c) not in novo)}
    return res


if __name__ == "__main__":
    import json
    import sys
    if sys.argv[1:2] == ["--reconferir-bruto"]:
        print(json.dumps(reconferir_bruto(sys.argv[2:]), ensure_ascii=False))
    else:
        print(json.dumps(coletar(), ensure_ascii=False))
