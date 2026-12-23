"""Texto de anexos Office (Excel/Word) do SEI — os que o caminho PDF/imagem descartava.

Anexo em formato Office caía em `tipo=None` no `_conteudo_via_arvore` e sumia. Planilha
de medição/faturamento e minuta Word são audit-críticas. Aqui extraímos o texto com as
libs já presentes:
  .xlsx  → openpyxl        .xls  → xlrd        .docx → python-docx        .xlsb → pyxlsb
  .doc antigo → antiword (nos 4 nós desde 23/12/2026) e, se ele não ler, LibreOffice (só na VM-1)
Sem leitor ou ilegível devolve '' honesto, nunca explode. Detecção por magic bytes + content-type.
"""
from __future__ import annotations

import io
import logging
import os
import shutil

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
        try:
            subprocess.run(
                ["soffice", "--headless", "--norestore",
                 f"-env:UserInstallation=file://{td}/prof",
                 "--convert-to", "txt:Text", "--outdir", td, str(src)],
                capture_output=True, timeout=120, check=False)
        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.debug("office_texto: soffice falhou (%s)", str(exc)[:60])
            return ""
        out = Path(td) / "in.txt"
        return out.read_text(encoding="utf-8", errors="ignore") if out.exists() else ""


def texto_de_office(body: bytes, content_type: str = "", maximo: int | None = None) -> str:
    """Texto de um anexo Office; '' se não for Office suportado (nunca levanta). `maximo` = teto de caracteres."""
    if not body:
        return ""
    ct = (content_type or "").lower()
    tentativas = []
    if body[:4] == _ZIP and b"xl/workbook.bin" in body:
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
    else:
        return ""
    for fn in tentativas:
        try:
            txt = fn(body).strip()
            if txt:
                return txt[:maximo or _MAX]
        except _ERROS_PARSE as exc:   # formato errado/corrompido/vazio → tenta o próximo
            logger.debug("office_texto: %s falhou (%s)", fn.__name__, str(exc)[:60])
    return ""
