"""Texto de anexos Office (Excel/Word) do SEI — os que o caminho PDF/imagem descartava.

Anexo em formato Office caía em `tipo=None` no `_conteudo_via_arvore` e sumia. Planilha
de medição/faturamento e minuta Word são audit-críticas. Aqui extraímos o texto com as
libs já presentes:
  .xlsx  → openpyxl        .xls  → xlrd        .docx → python-docx        .xlsb → pyxlsb
  .ods/.odt → content.xml   planilha «Estrita» (ISO) → reescrita no formato comum antes de abrir
  .doc antigo → antiword (nos 4 nós desde 23/12/2026) e, se ele não ler, LibreOffice (só na VM-1)
Sem leitor ou ilegível devolve '' honesto, nunca explode. Detecção por magic bytes + content-type.
"""
from __future__ import annotations

import io
import logging
import os
import re
import shutil
import zipfile

logger = logging.getLogger(__name__)

_ZIP = b"PK\x03\x04"          # xlsx / docx (Office Open XML = zip)
_OLE2 = b"\xd0\xcf\x11\xe0"   # xls / doc  (formato binário antigo)
# teto de chars — segue o SEI_MAX_CHARS_DOC do reader (20k cortava conclusão de parecer longo)
_MAX = int(os.environ.get("SEI_MAX_CHARS_DOC", "60000"))


def _erros_parse():
    """Exceções concretas dos parsers Office (import lazy — libs pesadas)."""
    from zipfile import BadZipFile
    from openpyxl.utils.exceptions import InvalidFileException
    from xlrd.biffh import XLRDError
    from xlrd.compdoc import CompDocError
    from docx.opc.exceptions import PackageNotFoundError
    # XML interno quebrado (docx/xlsx gerado por sistema terceiro): o lxml levanta XMLSyntaxError, que NÃO é
    # ValueError — saía daqui e derrubava a captura inteira do processo (21/11/2026: 37 capturas rc=1 em 3 dias).
    from lxml.etree import XMLSyntaxError
    return (BadZipFile, InvalidFileException, XLRDError, CompDocError,
            PackageNotFoundError, XMLSyntaxError, ValueError, KeyError, OSError, TypeError, IndexError)


_ERROS_PARSE = _erros_parse()


def _do_xlsx(body: bytes) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True, keep_links=False)   # vínculo externo ausente não derruba
    linhas = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cels = [str(c) for c in row if c is not None and str(c).strip()]
            if cels:
                linhas.append(" | ".join(cels))
    wb.close()
    return "\n".join(linhas)


def _zip_abre(body: bytes) -> bool:
    try:
        zipfile.ZipFile(io.BytesIO(body)).close()
        return True
    except zipfile.BadZipFile:
        return False


def _remontar(body: bytes) -> bytes:
    """ZIP com o índice estragado: relê cada parte pelo cabeçalho local e guarda SÓ as de CRC certo num ZIP novo. 24/12/2026:
    330001/000681/2025, 98456694 — o SEI entrega assim, com as 3 abas íntegras. Sem os textos das células não vale: a aba
    aponta para eles, e o número sairia sem rótulo."""
    import struct
    import zlib
    partes, vistas, i = {}, set(), body.find(_ZIP)
    while i >= 0:
        prox = i + 4
        if i + 30 <= len(body):
            _, bits, metodo, _, _, crc, tam, _, n_nome, n_extra = struct.unpack("<HHHHHIIIHH", body[i + 4:i + 30])
            nome = body[i + 30:i + 30 + n_nome].decode("utf-8", "replace")
            ini = i + 30 + n_nome + n_extra
            vistas.add(nome)
            dados, fim = None, ini
            if metodo == 8:
                d = zlib.decompressobj(-15)
                try:
                    dados = d.decompress(body[ini:], _MAX_XML)
                    fim = len(body) - len(d.unused_data)
                    dados = dados if d.eof else None
                except zlib.error:
                    dados = None
            elif metodo == 0 and not bits & 8:
                dados, fim = body[ini:ini + tam], ini + tam
            if dados is not None and bits & 8:                    # o CRC vem depois dos dados, com ou sem assinatura
                p = fim + 4 if body[fim:fim + 4] == b"PK\x07\x08" else fim
                crc = int.from_bytes(body[p:p + 4], "little")
            if dados is not None and zlib.crc32(dados) == crc:
                partes[nome] = dados
                prox = max(prox, fim)
        i = body.find(_ZIP, prox)
    if ("xl/workbook.xml" not in partes or not any(n.startswith("xl/worksheets/") for n in partes)
            or "xl/sharedStrings.xml" in vistas - set(partes)
            or b"sharedStrings" in partes.get("xl/_rels/workbook.xml.rels", b"") and "xl/sharedStrings.xml" not in partes):
        raise zipfile.BadZipFile("sem aba íntegra")
    novo = io.BytesIO()
    with zipfile.ZipFile(novo, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dados in partes.items():
            z.writestr(nome, dados)
    return novo.getvalue()


def _do_xlsx_recuperada(body: bytes) -> str:
    inteiro = _transicional(_remontar(body))
    with zipfile.ZipFile(io.BytesIO(inteiro)) as z:
        total = len(re.findall(rb"<(?:\w+:)?sheet ", z.read("xl/workbook.xml")))
        lidas = sum(n.startswith("xl/worksheets/") and n.endswith(".xml") for n in z.namelist())
    txt = _do_xlsx(inteiro)
    return txt and (f"[planilha recuperada: o arquivo veio do SEI com o índice estragado; lidas {lidas} de {total} abas, só "
                    f"partes com a conferência (CRC) certa]\n{txt}")


def _do_xls(body: bytes) -> str:
    import xlrd
    wb = xlrd.open_workbook(file_contents=body)
    linhas = []
    for ws in wb.sheets():
        for r in range(ws.nrows):
            cels = [str(c.value) for c in ws.row(r) if str(c.value).strip()]
            if cels:
                linhas.append(" | ".join(cels))
    return "\n".join(linhas)


def _do_xlsb(body: bytes) -> str:
    from pyxlsb import open_workbook
    linhas = []
    with open_workbook(io.BytesIO(body)) as wb:
        for nome in wb.sheets:
            with wb.get_sheet(nome) as ws:
                for row in ws.rows(sparse=True):
                    cels = [str(c.v) for c in row if c.v is not None and str(c.v).strip()]
                    if cels:
                        linhas.append(" | ".join(cels))
    return "\n".join(linhas)


def _do_docx(body: bytes) -> str:
    import docx
    d = docx.Document(io.BytesIO(body))
    partes = [p.text for p in d.paragraphs if p.text and p.text.strip()]
    for tb in d.tables:
        for row in tb.rows:
            cels = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
            if cels:
                partes.append(" | ".join(cels))
    return "\n".join(partes)


_ODF = b"application/vnd.oasis.opendocument"
_MAX_XML = 200 * 1024 * 1024
_RX_ESTRITO = re.compile(rb"http://purl\.oclc\.org/ooxml/(\w+)/")


def _transicional(body: bytes) -> bytes:
    """Excel/Word salvo como «Open XML Estrito» usa outros endereços no XML: o openpyxl abre e não vê NENHUMA aba, calado
    (23/12/2026: 2 planilhas gravadas como página em branco). Troca os endereços pelos comuns; o resto é igual."""
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        nomes = set(zf.namelist())
        if not any(b"purl.oclc.org/ooxml" in zf.read(n)[:4000] for n in ("xl/workbook.xml", "word/document.xml") if n in nomes):
            return body
        novo = io.BytesIO()
        with zipfile.ZipFile(novo, "w", zipfile.ZIP_DEFLATED) as z:
            for m in zf.infolist():
                if m.file_size > _MAX_XML:
                    raise ValueError(f"{m.filename}: {m.file_size} bytes")
                d = zf.read(m)
                if m.filename.endswith((".xml", ".rels")):
                    d = _RX_ESTRITO.sub(rb"http://schemas.openxmlformats.org/\1/2006/", d)
                z.writestr(m.filename, d)
    return novo.getvalue()


def _eh_odf(body: bytes) -> bool:
    if body[:4] != _ZIP or b"mimetype" not in body[:200]:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            return zf.read("mimetype").startswith(_ODF)
    except _ERROS_PARSE:
        return False


def _do_odf(body: bytes) -> str:
    """.ods/.odt (LibreOffice): cada linha de tabela vira uma linha; parágrafo fora de tabela, outra."""
    from lxml import etree
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        if zf.getinfo("content.xml").file_size > _MAX_XML:
            raise ValueError("content.xml acima do teto")
        raiz = etree.fromstring(zf.read("content.xml"), etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    tab, txt = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}", "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    linhas = []
    for el in raiz.iter(tab + "table-row", txt + "p", txt + "h"):
        if el.tag == tab + "table-row":
            cels = [" ".join("".join(p.itertext()).strip() for p in c.iter(txt + "p", txt + "h")).strip() for c in el]
            linhas.append(" | ".join(c for c in cels if c))
        elif next(el.iterancestors(tab + "table-row"), None) is None:
            linhas.append("".join(el.itertext()).strip())
    return "\n".join(ln for ln in linhas if ln)


def _do_doc(body: bytes) -> str:
    """.doc binário antigo (Word 97-2003): antiword e, se ele não ler, LibreOffice headless → txt.

    python-docx/xlrd não leem .doc antigo; o soffice converte. Perfil de usuário
    ÚNICO por chamada (permite runs concorrentes na recaptura); timeout próprio.
    """
    import subprocess
    import tempfile
    from pathlib import Path
    if shutil.which("antiword"):
        with tempfile.NamedTemporaryFile(suffix=".doc") as f:
            f.write(body)
            f.flush()
            try:       # -w 0: um parágrafo por linha
                r = subprocess.run(["antiword", "-m", "UTF-8.txt", "-w", "0", f.name], capture_output=True, timeout=60, check=False)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout.decode("utf-8", "replace")
            except (subprocess.TimeoutExpired, OSError) as exc:
                logger.debug("office_texto: antiword falhou (%s)", str(exc)[:60])
    if not shutil.which("soffice"):
        return ""
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.doc"
        src.write_bytes(body)
        def converte(para: str) -> Path | None:
            try:
                subprocess.run(["soffice", "--headless", "--norestore", f"-env:UserInstallation=file://{td}/prof",
                                "--convert-to", para, "--outdir", td, str(src)], capture_output=True, timeout=120, check=False)
            except (subprocess.TimeoutExpired, OSError) as exc:
                logger.debug("office_texto: soffice falhou (%s)", str(exc)[:60])
                return None
            out = Path(td) / f"in.{para.split(':')[0]}"
            return out if out.exists() else None
        out = converte("txt:Text")
        t = out.read_text(encoding="utf-8", errors="ignore") if out else ""
        if t.strip("\ufeff \n\r\t\f"):
            return t
        # a conversão para texto deixa de fora cabeçalho e rodapé: papel timbrado sem corpo saía «sem texto» e ia à quarentena
        # (29/12/2026, 260006/017063/2026); no PDF os dois aparecem
        if not (out := converte("pdf")):
            return ""
        import pymupdf
        with pymupdf.open(out) as d:
            return "\n".join(pg.get_text() for pg in d)


def com_senha(body: bytes) -> bool:
    """Office cifrado: um OLE com o fluxo «EncryptedPackage» (nome em UTF-16). Sem a senha de quem emitiu, ninguém lê."""
    return body[:4] == _OLE2 and "EncryptedPackage".encode("utf-16-le") in body


def texto_de_office(body: bytes, content_type: str = "", maximo: int | None = None) -> str:
    """Texto de um anexo Office; '' se não for Office suportado (nunca levanta). `maximo` = teto de caracteres."""
    if not body:
        return ""
    ct = (content_type or "").lower()
    tentativas = []
    if _eh_odf(body):
        tentativas = [_do_odf]
    elif body[:4] == _ZIP and b"xl/workbook.bin" in body:
        tentativas = [_do_xlsb]
    elif body[:4] == _ZIP:
        # zip = xlsx OU docx. content-type desempata; senão tenta os dois.
        if "sheet" in ct or "excel" in ct:
            tentativas = [_do_xlsx, _do_docx]
        elif "word" in ct or "document" in ct:
            tentativas = [_do_docx, _do_xlsx]
        else:
            tentativas = [_do_xlsx, _do_docx]
    elif body[:4] == _OLE2:
        # ole2 = xls OU doc antigo. content-type desempata; senão tenta os dois.
        # xlrd lê .xls; .doc antigo vai pro LibreOffice (_do_doc).
        if "word" in ct or "msword" in ct:
            tentativas = [_do_doc, _do_xls]
        else:
            tentativas = [_do_xls, _do_doc]
    elif body.startswith(b"{\\rtf"):       # RTF salvo como .html/.pdf (29/12/2026): só o LibreOffice (_do_doc) lê
        tentativas = [_do_doc]
    else:
        return ""
    if body[:4] == _ZIP and tentativas[0] is not _do_xlsb and not _zip_abre(body):
        tentativas = [_do_xlsx_recuperada]
    elif tentativas[0] in (_do_xlsx, _do_docx):
        try:
            body = _transicional(body)
        except _ERROS_PARSE as exc:
            logger.debug("office_texto: formato estrito não convertido (%s)", str(exc)[:60])
    for fn in tentativas:
        try:
            txt = fn(body).strip()
            if txt:
                return txt[:maximo or _MAX]
        except _ERROS_PARSE as exc:   # formato errado/corrompido/vazio → tenta o próximo
            logger.debug("office_texto: %s falhou (%s)", fn.__name__, str(exc)[:60])
    return ""
