"""Texto de anexo ZIP do SEI — pacote de PDFs/planilhas que o leitor descartava.

9/12/2026: o motivo gravado pela captura (8a223e91) mostrou que anexos como «Contrato e garantia» e «Anexo Ordens
Bancária» chegam como application/zip de 13–19 MB. O leitor só sabia PDF, imagem e Office, então o documento ficava
sem teor. Aqui cada membro é lido pelo extrator que já existe para o tipo dele (ocr_documento para PDF/imagem,
texto_de_office para Office, decodificação para texto puro), com o nome do membro como cabeçalho.

Limites (ZIP é entrada não confiável): no máximo `_MAX_MEMBROS` membros, nenhum acima de `_MAX_MEMBRO` bytes
descompactados, soma até `_MAX_TOTAL`; ZIP dentro de ZIP e caminho com diretório são só nomeados, nunca abertos.
Devolve '' quando não é ZIP ou nada rende texto (nunca levanta, nunca inventa).
"""
from __future__ import annotations

import io
import logging
import os
import zipfile

logger = logging.getLogger(__name__)

_MAX = int(os.environ.get("SEI_MAX_CHARS_DOC", "60000"))
_MAX_MEMBROS = 40
_MAX_MEMBRO = 60 * 1024 * 1024
_MAX_TOTAL = 200 * 1024 * 1024
_PDF = (".pdf",)
_IMAGEM = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif")
_OFFICE = (".xlsx", ".xls", ".docx", ".doc")
_TEXTO = (".txt", ".csv", ".xml", ".html", ".htm", ".json")


def _texto_do_membro(nome: str, dados: bytes) -> str:
    ext = os.path.splitext(nome.lower())[1]
    if ext in _PDF or dados[:5] == b"%PDF-":
        from compliance_agent.sei.ocr_docs import liberar_memoria_pdf, ocr_documento
        try:
            return ocr_documento(dados, tipo="pdf")
        finally:
            liberar_memoria_pdf()
    if ext in _IMAGEM:
        from compliance_agent.sei.ocr_docs import ocr_documento
        return ocr_documento(dados, tipo="imagem")
    if ext in _OFFICE:
        from compliance_agent.sei.office_texto import texto_de_office
        return texto_de_office(dados)
    if ext in _TEXTO:
        for cod in ("utf-8", "latin-1"):
            try:
                return dados.decode(cod)
            except UnicodeDecodeError:
                continue
    return ""


def texto_de_zip(body: bytes) -> str:
    """Texto dos membros de um ZIP, cada um sob «=== nome ===»; '' se não for ZIP ou nada render texto."""
    if not body or body[:4] != b"PK\x03\x04":
        return ""
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
        membros = [m for m in zf.infolist() if not m.is_dir()]
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        logger.debug("zip_texto: ZIP ilegível (%s)", str(exc)[:60])
        return ""
    partes: list[str] = []
    total, tamanho = 0, 0
    for m in membros[:_MAX_MEMBROS]:
        nome = m.filename
        if m.file_size > _MAX_MEMBRO or total + m.file_size > _MAX_TOTAL:
            partes.append(f"=== {nome} === [não lido: {m.file_size} bytes descompactados, acima do teto]")
            continue
        if nome.lower().endswith(".zip"):
            partes.append(f"=== {nome} === [ZIP dentro de ZIP: não aberto]")
            continue
        try:
            dados = zf.read(m)
        except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError, RuntimeError) as exc:
            partes.append(f"=== {nome} === [não lido: {type(exc).__name__}]")
            continue
        total += len(dados)
        try:
            txt = (_texto_do_membro(nome, dados) or "").strip()
        except Exception as exc:          # extrator de terceiro em arquivo hostil: um membro não derruba o pacote
            logger.warning("zip_texto: membro %r falhou: %s", nome[:60], str(exc)[:80])
            txt = ""
        if txt:
            partes.append(f"=== {nome} ===\n{txt}")
            tamanho += len(txt)
            if tamanho >= _MAX:
                break
    if len(membros) > _MAX_MEMBROS:
        partes.append(f"[+{len(membros) - _MAX_MEMBROS} membros não lidos: teto de {_MAX_MEMBROS}]")
    if not any("\n" in p for p in partes):      # só cabeçalhos de pulados: nenhum teor
        return ""
    return "\n\n".join(partes)[:_MAX]
