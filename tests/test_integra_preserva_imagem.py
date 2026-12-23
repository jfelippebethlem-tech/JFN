"""Documento escaneado preserva o PDF ORIGINAL (imagens = fotos de prova).

Ao remover o GET-direto envenenador (c3c6831), o fluxo passou a gravar SÓ texto —
o que perderia as imagens de documentos de medição/relatório fotográfico/fiscalização
(_TIPOS_FOTO em sei_arquivar), que o arquivador salva como fotos de prova de execução.

_gravar_doc preserva o PDF original quando há bytes de anexo escaneado (imagens
intactas → arquivador salva as fotos), e usa texto só para documento nativo (editor,
sem imagens a preservar). Assim o fix do envenenamento não regride a captura de fotos.
"""
import pymupdf as fitz

from compliance_agent.sei.pdf_texto import gravar_doc as _gravar_doc


def _pdf_com_imagem_bytes() -> bytes:
    d = fitz.open()
    pg = d.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 80))
    pix.clear_with(180)
    pg.insert_image(fitz.Rect(20, 20, 300, 300), pixmap=pix)
    b = d.tobytes()
    d.close()
    return b


def test_escaneado_preserva_pdf_original_com_imagem(tmp_path):
    fp = tmp_path / "005.pdf"
    anexo = _pdf_com_imagem_bytes()

    ok = _gravar_doc(fp, "Relatório Fotográfico de Medição", "texto ocr do laudo", anexo)

    assert ok
    d = fitz.open(str(fp))
    tem_imagem = any(pg.get_images() for pg in d)
    d.close()
    assert tem_imagem, "o PDF original com imagem tem de ser preservado (fotos de prova)"


def test_nativo_grava_texto(tmp_path):
    fp = tmp_path / "000.pdf"
    ok = _gravar_doc(fp, "Despacho", "Encaminho os autos para parecer.\n" * 5, None)
    assert ok
    d = fitz.open(str(fp))
    assert "Encaminho os autos" in "\n".join(p.get_text() for p in d)
    d.close()


def test_anexo_nao_pdf_cai_para_texto(tmp_path):
    """Bytes que não são PDF (ex.: imagem solta) não viram um .pdf quebrado — usa o texto."""
    fp = tmp_path / "007.pdf"
    ok = _gravar_doc(fp, "Anexo", "teor extraido por ocr do documento", b"\x89PNG\r\n")
    assert ok
    d = fitz.open(str(fp))
    assert "teor extraido" in "\n".join(p.get_text() for p in d)
    d.close()


def test_texto_vazio_nao_grava(tmp_path):
    fp = tmp_path / "009.pdf"
    assert _gravar_doc(fp, "Vazio", "", None) is False
    assert not fp.exists()


def test_pacote_e_imagem_inteiros_sao_guardados_e_o_cortado_nao(tmp_path):
    """23/12/2026: o ZIP/7z «COMPROVANTES DE PAGAMENTO» era baixado e jogado fora por não ter texto (330003/001478/2026)."""
    import io
    import zipfile

    from compliance_agent.aplicacao.estagios import texto as T
    from compliance_agent.sei import pacote as PC
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("comprovante.pdf", _pdf_com_imagem_bytes())
    fp = tmp_path / "016.pdf"
    assert _gravar_doc(fp, "Comprovante", "", b.getvalue()) and fp.read_bytes() == b.getvalue() and PC.eh_pacote(fp)
    assert not _gravar_doc(tmp_path / "x.pdf", "Comprovante", "", b.getvalue()[:-30])
    d = fitz.open(stream=_pdf_com_imagem_bytes())
    png = d[0].get_pixmap().tobytes("png")
    fp = tmp_path / "017.pdf"
    assert _gravar_doc(fp, "Foto", "", png) and T.extrair(fp)["perfil"] == T.ESCANEADA
    assert not _gravar_doc(tmp_path / "y.pdf", "Video", "", b"\x00\x00\x00\x18ftypmp42" + b"0" * 99)
