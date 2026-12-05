"""5/12/2026: HTML do SEI de 4,6 MB aberto pelo PyMuPDF (diagramação do HTML inteiro) passava de 31 min e ia à
quarentena (rc=124) — 3 jobs do E4. HTML acima de 1 MB é lido pelo lxml; o menor segue no PyMuPDF (texto já
extraído não muda de sha, nada reabre a cadeia)."""
import time

from compliance_agent.aplicacao.estagios import texto as T


def test_html_grande_sai_rapido_com_o_texto_e_sem_script(tmp_path):
    f = tmp_path / "170.html"
    linhas = "".join(f"<tr><td>item {i}</td><td>R$ {i},00</td></tr>" for i in range(60000))
    f.write_text(f"<html><head><style>p{{}}</style><script>var x=1;</script></head><body><table>{linhas}</table>"
                 "<p>CONTRATO 12/2026</p></body></html>", encoding="utf-8")
    assert f.stat().st_size > T.HTML_GRANDE_BYTES
    t0 = time.time()
    r = T.extrair(f)
    assert time.time() - t0 < 30
    assert len(r["paginas"]) == 1 and r["paginas"][0]["perfil"] == T.NATIVA
    assert "CONTRATO 12/2026" in r["paginas"][0]["texto"] and "item 59999" in r["paginas"][0]["texto"]
    assert "var x" not in r["paginas"][0]["texto"]


def test_html_pequeno_segue_no_pymupdf(tmp_path, monkeypatch):
    f = tmp_path / "1.html"
    f.write_text("<html><body><p>OFÍCIO 1</p></body></html>", encoding="utf-8")
    monkeypatch.setattr(T, "_paginas_html", lambda p: (_ for _ in ()).throw(AssertionError("não devia usar lxml")))
    assert "OFÍCIO 1" in T.extrair(f)["paginas"][0]["texto"]


def test_office_com_extensao_html_vai_ao_extrator_de_office(tmp_path):
    """O «HTML» de 4,6 MB do SEI era uma planilha .xlsx (zip `PK`): lido como HTML daria lixo binário."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    for i in range(70000):
        ws.append([f"medição {i}", i * 1.5])
    ws.append(["TOTAL GERAL", 99])
    f = tmp_path / "170.html"
    wb.save(f)
    assert f.read_bytes()[:4] == b"PK\x03\x04" and f.stat().st_size > T.HTML_GRANDE_BYTES
    r = T.extrair(f)
    t = r["paginas"][0]["texto"]
    assert "medição 0" in t and "PK" not in t[:4] and "[Content_Types]" not in t
