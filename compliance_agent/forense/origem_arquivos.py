# -*- coding: utf-8 -*-
"""Quem fez cada arquivo dos autos: autor, quem salvou, pasta do usuário e impressora de rede, gravados dentro do original (31/12/2026).

O original sai do disco poucos dias depois de lido (HD2 ou nuvem): em 31/12/2026, 156 mil dos 194 mil já não estavam no it-campo, e 4 em cada 5 dos
lidos nas últimas 48 h também não. Por isso quem colhe é o E4 (`aplicacao/estagios/texto.py`), que já está com o arquivo aberto: grava `origem` no
próprio lateral do texto, e o lateral já chega à varredura de padrões. Consumidor: `padroes/concorrentes_mesma_autoria`.

Nome de pessoa NUNCA é gravado: só o `codigo` dele, que serve para comparar. `pdf_metadados.py` (PDF solto, por caminho) não abre planilha nem
pacote ZIP, onde está boa parte das propostas; continua valendo para agrupar à mão uma pasta de PDFs.
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import zipfile
import zlib
from pathlib import Path

log = logging.getLogger(__name__)

GRANDE = 60_000_000
MAX_SINAIS = 200
# nome que não identifica ninguém: máquina de fábrica, programa, função, órgão
_VAGO = re.compile(r"^(?:|.{1,2}|user|usu[aá]rios?|admin\w*|windows( user)?|microsoft.*|office.*|dell|hp|acer|lenovo|positivo|pc|cliente|home|owner|autor|"
                   r"unknown|root|apache poi|openpyxl|python.*|desktop.*|scanner|digitaliza.*|\(?anonymous\)?|sei|canon.*|epson.*|brother.*|ricoh.*|kyocera.*|"
                   r".*mfp.*|adobe.*|excel|word|servidor|comercial|financeiro|recep.*|compras|licita\w*|vendas?\d*|p[uú]blico?|samsung.*|\d+|crystal.*|totvs.*|"
                   r"sap|sap .*|.*jasper.*|creator|author|default|.*\bpdf\b.*|notebook|estoque|suporte|escrit[oó]rio|administrativo|ger[eê]ncia|diretoria|fpdf.*|"
                   r"canva|nota fiscal.*|.*rel[aá]t[oó]rio.*)$", re.I)
_ORGAO = re.compile(r"secretaria|governo|\brj\b|funda[cç]|hospital|universid|minist|tribunal|sebrae|receita|caixa|serpro", re.I)
# digitalização e portal de assinatura gravam o nome de quem operou o aparelho ou o portal, não o de quem escreveu a peça
_NAO_ESCREVEU = re.compile(r"d4sign|clicksign|docusign|scan|mfp|canon|epson|ricoh|xerox|kyocera|brother|lexmark|konica|samsung", re.I)

# página da internet impressa em PDF: o autor é quem imprimiu, quase sempre o servidor que recebeu a proposta por e-mail (SEI-080001/001322/2024)
_IMPRESSO = re.compile(r"about.?blank|gmail|webmail|outlook|expresso|e-?mail|https?:|\bsei\b", re.I)


def codigo(valor: str) -> str:
    return hashlib.sha256(" ".join(valor.split()).lower().encode()).hexdigest()[:12]


def palavras(valor: str) -> int:
    """Quanto o nome identifica: «maria» serve a muita gente; nome completo e e-mail, não (SEI-260006/003239/2026: o e-mail de uma empresa é o autor
    das propostas das duas)."""
    return 2 if "@" in valor else len(valor.split())


def _campo(xml: str, nome: str) -> str:
    m = re.search(rf"<(?:\w+:)?{nome}[^>]*>([^<]*)<", xml)
    return m[1].strip() if m else ""


def _office(z: zipfile.ZipFile) -> dict:
    nomes = set(z.namelist())

    def le(n):
        return z.read(n)[:400_000].decode("utf-8", "replace") if n in nomes else ""
    core, app, livro = le("docProps/core.xml"), le("docProps/app.xml"), le("xl/workbook.xml")
    pasta = re.search(r'absPath[^>]*url="([^"]+)"', livro)
    imp = {z.read(n)[:64].decode("utf-16-le", "replace").split("\0")[0].strip() for n in sorted(x for x in nomes if "printerSettings" in x)[:6]}
    return {"autor": _campo(core, "creator"), "salvou": _campo(core, "lastModifiedBy"), "criado": _campo(core, "created"),
            "programa": _campo(app, "Application") or "Office", "pasta": pasta[1] if pasta else "", "impressoras": sorted(imp),
            "planilha": "xl/workbook.xml" in nomes}


def _pdf(b: bytes) -> dict | None:
    import pymupdf
    try:
        with pymupdf.open(stream=b, filetype="pdf") as m:
            md = {} if m.needs_pass else m.metadata or {}
    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as e:
        log.debug("PDF sem origem legível: %s", str(e)[:80])
        return None
    prog = md.get("creator") or ""
    return {"autor": md.get("author") or "", "criado": md.get("creationDate") or "", "programa": prog, "produtor": md.get("producer") or "",
            "titulo": md.get("title") or "",
            "planilha": bool(re.search(r"excel|calc", prog, re.I))}


def pecas(b: bytes, fundo: int = 0) -> list[tuple[str, dict]]:
    """[(nome dentro do pacote, dados)]; arquivo solto tem nome vazio."""
    if b[:4] != b"PK\x03\x04":
        d = _pdf(b) if b"%PDF-" in b[:1024] else None
        return [("", d)] if d else []
    out: list[tuple[str, dict]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            if "[Content_Types].xml" in z.namelist():
                return [("", _office(z))]
            for i in z.infolist()[:400] if fundo < 2 else ():
                if not i.is_dir() and i.file_size <= GRANDE and not i.flag_bits & 1:
                    out += [(f"{i.filename}/{n}" if n else i.filename, d) for n, d in pecas(z.read(i), fundo + 1)]
    except (zipfile.BadZipFile, zlib.error, OSError, NotImplementedError, RuntimeError, ValueError) as e:
        log.debug("pacote sem origem legível: %s", str(e)[:80])
    return out


def sinais(d: dict) -> list[tuple[str, str]]:
    """[(tipo, valor)] do que aponta quem fez o arquivo. O `autor` de planilha é o de quem criou o MODELO, muitas vezes o do edital
    (SEI-360018/000573/2024): não sai. Vale quem a salvou por último, a pasta do usuário e a impressora de rede."""
    out = []
    if d.get("programa") and not _NAO_ESCREVEU.search(f"{d['programa']} {d.get('produtor') or ''}") and not _IMPRESSO.search(d.get("titulo") or ""):
        out = [("autor", "" if d.get("planilha") else d.get("autor") or ""), ("salvou", d.get("salvou") or "")]
    if m := re.match(r"(?i)(?:file:///)?[a-z]:[\\/]users[\\/]([^\\/]+)", d.get("pasta") or ""):
        out.append(("pasta", m[1]))
    out = [(t, " ".join(v.split())) for t, v in out]
    return ([(t, v) for t, v in out if not _VAGO.match(v) and not _ORGAO.search(v)]
            + [("impressora", i) for i in d.get("impressoras") or [] if i.startswith("\\\\")])


def origem(caminho: Path | str) -> list[list]:
    """[[peça, tipo, código, nº de palavras do nome (e-mail = 2), data gravada no arquivo]] para o lateral do texto; [] quando o arquivo nada diz.
    Peça sem autor mas com data vira a linha [peça, "data", "", 0, data]: serve para montagem retroativa e peças feitas na mesma hora.
    Falha de leitura não derruba a extração do texto: quem não tem origem só não entra na comparação."""
    p = Path(caminho)
    try:
        if p.stat().st_size > GRANDE:
            return []
        b = p.read_bytes()
    except OSError as e:
        log.debug("origem não lida: %s", type(e).__name__)
        return []
    return [[n, t, codigo(v) if v else "", palavras(v), str(d.get("criado") or "")[:24]]
            for n, d in pecas(b) for t, v in sinais(d) or ([("data", "")] if d.get("criado") else [])][:MAX_SINAIS]
