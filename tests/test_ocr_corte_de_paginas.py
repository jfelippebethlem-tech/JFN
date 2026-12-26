"""26/12/2026: leitor que parava na página N sem dizer (6 nos anexos da Prefeitura, 60 nas atas, 80 na PPP, 120 na conferência)."""
import re
import subprocess
import sys
import types
from pathlib import Path

import pymupdf
import pytest

VM2 = Path(__file__).resolve().parent.parent / "deploy" / "vm2"


@pytest.fixture()
def vm2(monkeypatch):
    """Coletores da VM-2 sem navegador e com pdftotext/pdfinfo/pdftoppm/tesseract de mentira: a página N «diz» o próprio número."""
    monkeypatch.syspath_prepend(str(VM2))
    api = types.ModuleType("playwright.async_api")
    api.Error, api.async_playwright = RuntimeError, None
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.async_api", api)
    sweep = types.ModuleType("sei_pcrj_sweep")
    sweep.BASE = "https://exemplo/"
    monkeypatch.setitem(sys.modules, "sei_pcrj_sweep", sweep)
    for m in ("ccon_anexos", "sei_pcrj_conferir", "ocr_integral"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    estado = {"total": 9, "ilegivel": set()}

    def run(cmd, **k):
        out = b""
        if cmd[0] == "pdfinfo":
            out = f"Pages:          {estado['total']}\n".encode()
        elif cmd[0] == "pdftoppm":
            de = int(cmd[cmd.index("-f") + 1]) if "-f" in cmd else 1
            for n in range(de, min(int(cmd[cmd.index("-l") + 1]), estado["total"]) + 1):
                if n not in estado["ilegivel"]:
                    Path(f"{cmd[-1]}-{n:03d}.png").write_bytes(b"x")
        elif cmd[0] == "tesseract":
            out = f"conteudo da pagina {int(re.search(r'-(\d+)\.png', cmd[1])[1])} do contrato".encode()
        return subprocess.CompletedProcess(cmd, 0, out, b"")
    monkeypatch.setattr(subprocess, "run", run)
    return estado


def _textos(tmp_path):
    import ccon_anexos
    import sei_pcrj_conferir
    p = tmp_path / "a.pdf"
    p.write_bytes(b"%PDF-1.4")
    return [ccon_anexos.extrair_texto(p), sei_pcrj_conferir._pdf_para_texto(b"%PDF-1.4")]


def test_anexo_escaneado_e_lido_ate_a_ultima_pagina(vm2, tmp_path):
    for t in _textos(tmp_path):
        assert t.startswith("[OCR 9 pág.]") and "pagina 7 " in t and "pagina 9 " in t


def test_pagina_que_falha_sai_declarada_e_nao_leva_as_outras(vm2, tmp_path):
    vm2["ilegivel"] = {4}
    for t in _textos(tmp_path):
        assert t.startswith("[OCR PARCIAL: lidas 8 de 9 páginas; faltam 4]") and "pagina 9 " in t


def test_prazo_esgotado_nao_vira_leitura_completa(vm2):
    import ocr_integral
    assert ocr_integral.ocr_pdf("a.pdf", prazo_s=-1) == ""


def _pdf(n: int) -> bytes:
    with pymupdf.open() as d:
        for k in range(1, n + 1):
            d.new_page(width=120, height=60).insert_text((10, 30), f"pagina {k}.")
        return d.tobytes()


def test_ata_escaneada_alem_da_pagina_60_e_limite_declarado(monkeypatch):
    pytesseract = pytest.importorskip("pytesseract")
    from compliance_agent.collectors.atas_julgamento import _ocr_pdf
    monkeypatch.setattr(pytesseract, "image_to_string", lambda img, lang: "folha lida")
    assert _ocr_pdf(_pdf(62), dpi=20).count("folha lida") == 62
    assert "OCR PARCIAL: transcritas 2 de 3 páginas" in _ocr_pdf(_pdf(3), max_paginas=2, dpi=20)


def test_edital_da_ppp_e_lido_inteiro():
    from compliance_agent.pcrj.ppp_ccpar import _texto_pdf
    assert "pagina 83." in _texto_pdf(_pdf(83))


def test_conferencia_ve_pagina_alem_do_lote_do_ocr(tmp_path, monkeypatch):
    from compliance_agent.aplicacao.estagios import confirmar_ocr as E6
    monkeypatch.setattr(E6.O, "raster_atual", lambda: None)
    p = tmp_path / "longo.pdf"
    p.write_bytes(_pdf(122))
    assert [n for n, _ in E6._paginas_cinza(p, [3, 121, 122])] == [3, 121, 122]
