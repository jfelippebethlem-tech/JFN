# -*- coding: utf-8 -*-
"""Duas capturas do mesmo processo: o texto casa pelo nº SEI, nunca pela posição (210108/000169/2023, 01/01/2027)."""
import json

from compliance_agent.padroes import _pagamento_comum as P


def _monta(tmp_path, monkeypatch, total):
    monkeypatch.setattr(P, "ACERVO", tmp_path / "a")
    monkeypatch.setattr(P, "CACHE", tmp_path / "c")
    P._textos_do_cache.cache_clear()
    a, c = tmp_path / "a" / "210108_000169_2023", tmp_path / "c" / "integra_210108_000169_2023"
    (a / "texto").mkdir(parents=True), c.mkdir(parents=True)
    (a / "texto" / "000.txt").write_text("despacho do arquivo")
    (a / "manifest.json").write_text(json.dumps({"total_arvore": total, "docs": [
        {"i": 0, "titulo": "Despacho (111111)", "texto": "texto/000.txt"}, {"i": 1, "titulo": "Nota (222222)"}]}))
    (c / "manifest.json").write_text(json.dumps({"docs": [
        {"i": 0, "titulo": "Comprovante de refeições (333333)", "arquivo": "000.pdf"},
        {"i": 1, "titulo": "Despacho (111111)", "arquivo": "001.pdf"}, {"i": 2, "titulo": "Nota (222222)", "arquivo": "002.pdf"}]}))
    for n, x in (("000", "refeições"), ("001", "despacho da íntegra"), ("002", "nota da íntegra")):
        (c / f"{n}.ocr.txt").write_text(x)
    return a


def test_processo_grande_le_o_texto_do_proprio_documento(tmp_path, monkeypatch):
    a = _monta(tmp_path, monkeypatch, 2770)
    m = P.manifesto(a)
    assert [P.ler(a, m, d) for d in P.docs(m)] == ["despacho da íntegra", "nota da íntegra", "refeições"]


def test_processo_pequeno_soma_o_que_so_a_captura_anterior_tem(tmp_path, monkeypatch):
    a = _monta(tmp_path, monkeypatch, 3)
    m = P.manifesto(a)
    assert [P.ler(a, m, d) for d in P.docs(m)] == ["despacho do arquivo", "nota da íntegra", "refeições"]
    assert [P.numero_doc(d) for d in P.docs(m)] == ["doc 0 (111111)", "doc 1 (222222)", "doc SEI 333333"]


def test_stem_no_cache_casa_pelo_numero(tmp_path):
    from compliance_agent.sei.acervo_texto import stem_no_cache
    assert stem_no_cache(tmp_path / "sem", {"i": 7, "titulo": "Nota (222222)"}) == "007"
    (tmp_path / "manifest.json").write_text(json.dumps({"docs": [{"titulo": "Nota (222222)", "arquivo": "031.pdf"}]}))
    assert stem_no_cache(tmp_path, {"i": 7, "titulo": "Nota (222222)"}) == "031"
    assert stem_no_cache(tmp_path, {"i": 31, "titulo": "Outra (999999)"}) is None
