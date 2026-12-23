# -*- coding: utf-8 -*-
"""23/12/2026: Casos › Trabalho oferecia .docx/.md que já não existiam (404)."""
from rotas.lai import _links


def test_so_oferece_link_de_arquivo_que_existe(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "a.md").write_text("x", encoding="utf-8")
    r = _links({"path_docx": "/velho/reports/a.docx", "path_md": "/velho/reports/a.md"})
    assert r["url_md"] == "/reports/a.md" and "url_docx" not in r
