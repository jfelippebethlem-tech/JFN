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
    t = ocr_integral.ocr_pdf("a.pdf", prazo_s=-1)
    assert t.startswith("[OCR PARCIAL: lidas 0 de 9 páginas")
    assert ocr_integral.faltou_tempo(t, 10, 3000) and not ocr_integral.faltou_tempo(t, 2000, 3000)      # já teve meia rodada: não volta
    assert not ocr_integral.faltou_tempo("[OCR 9 pág.] texto", 10, 3000)


def test_anexo_sem_tempo_nao_leva_o_texto_dos_outros_e_volta_a_fila(vm2, tmp_path, monkeypatch):
    import ccon_anexos as A
    arqs = [tmp_path / "1.pdf", tmp_path / "2.pdf"]
    for a in arqs:
        a.write_bytes(b"%PDF-1.4")
    relogio = iter([0.0, 5000.0])                      # o 1º tem a rodada toda; no 2º o tempo acabou
    monkeypatch.setattr(A.time, "time", lambda: next(relogio))
    r = A.ler_textos("c", {"anexos": [], "baixados": [({"id": 1}, arqs[0]), ({"id": 2}, arqs[1])]}, 3000.0, 3000.0)
    assert r["anexos"][0]["texto"].startswith("[OCR 9 pág.]") and r["anexos"][0]["erro"] is None
    assert r["anexos"][1]["erro"] == A.INCOMPLETO and r["erro"] == "1 anexo(s) com erro"


def test_par_da_conferencia_sem_tempo_volta_depois_dos_nunca_tentados(vm2, tmp_path):
    import sqlite3
    import sei_pcrj_conferir as C
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE sei_pcrj_documento (verificador, crc, erro)")
    con.executemany("INSERT INTO sei_pcrj_documento VALUES (?,?,?)", [("1", "A", C.INCOMPLETO), ("3", "C", None)])
    arq = tmp_path / "p.tsv"
    arq.write_text("1\tA\n2\tB\n3\tC\n", encoding="utf-8")
    assert [p[0] for p in C._pares_pendentes(con, arq)] == ["2", "1"]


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
