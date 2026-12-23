"""Anexo ZIP do SEI (9/12/2026): os membros são lidos pelos extratores que já existem; limites contra ZIP hostil."""
import io
import zipfile

from compliance_agent.sei import zip_texto as Z


def _zip(membros: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome, dados in membros.items():
            zf.writestr(nome, dados)
    return buf.getvalue()


def _pdf(texto: str) -> bytes:
    import pymupdf as fitz
    d = fitz.open()
    d.new_page().insert_text((72, 72), texto)
    out = d.tobytes()
    d.close()
    return out


def test_le_pdf_e_texto_de_dentro_do_zip_com_o_nome_do_membro():
    corpo = _zip({"garantia/apolice.pdf": _pdf("APOLICE DE SEGURO GARANTIA 123"), "leia.txt": "Ordem bancaria 2026OB0001".encode()})
    txt = Z.texto_de_zip(corpo)
    assert "=== garantia/apolice.pdf ===" in txt and "APOLICE DE SEGURO GARANTIA 123" in txt
    assert "=== leia.txt ===\nOrdem bancaria 2026OB0001" in txt


def test_nao_zip_ou_zip_sem_teor_devolve_vazio():
    assert Z.texto_de_zip(b"%PDF-1.4 qualquer") == ""
    assert Z.texto_de_zip(b"PK\x03\x04 quebrado") == ""
    assert Z.texto_de_zip(_zip({"planta.dwg": b"\x00\x01binario"})) == ""
    assert Z.texto_de_zip(_zip({"dentro.zip": _zip({"a.txt": b"segredo"})})) == "", "ZIP aninhado não é aberto"


def test_membro_acima_do_teto_e_nomeado_e_nao_lido(monkeypatch):
    monkeypatch.setattr(Z, "_MAX_MEMBRO", 10)
    txt = Z.texto_de_zip(_zip({"grande.txt": b"x" * 50, "pequeno.txt": b"teor curto"}))
    assert "grande.txt === [não lido" in txt and "=== pequeno.txt ===\nteor curto" in txt
    assert "xxxxxxxxxx" not in txt
