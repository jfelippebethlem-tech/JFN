# -*- coding: utf-8 -*-
"""Pré-leitura do E5 no Kaggle (18/12/2026): a importação só enche o cache de imagem; raster divergente recusa o lote."""
import json

from compliance_agent.aplicacao.estagios import ocr as O
from tools import ocr_kaggle as K

MOTOR = "ppocrv6@teste"
TEXTO = "CONTRATO Nº 12/2025 — valor R$ 1.234,56 pago em 10/03/2025"


def _arqs(tmp_path, img_sha_controle):
    man = {"lote": "L1", "dpi": 200, "itens": [{"arquivo": "a.pdf", "paginas": [1, 2],
                                  "controle": {"pagina": 1, "img_sha": img_sha_controle}}]}
    regs = [{"lote": "L1", "arquivo": "a.pdf", "pagina": 1, "img_sha": "a" * 64, "texto": TEXTO, "linhas": [], "largura": 10,
             "altura": 20, "motor_kaggle": "kaggle-x"},
            {"lote": "L1", "arquivo": "a.pdf", "pagina": 2, "img_sha": "b" * 64, "texto": "", "linhas": [], "largura": 10,
             "altura": 20}]
    (tmp_path / "m.json").write_text(json.dumps(man))
    (tmp_path / "r.jsonl").write_text("\n".join(json.dumps(r) for r in regs))
    return tmp_path / "r.jsonl", tmp_path / "m.json"


def test_importa_no_cache_com_procedencia_e_pula_vazia(tmp_path):
    r, m = _arqs(tmp_path, "a" * 64)
    assert K.importar(r, m, MOTOR, tmp_path) == {"gravadas": 1, "inuteis": 1, "ja_havia": 0}
    le, origem = O.CacheImagem(tmp_path / O.PASTA_DEDUP).obter("a" * 64, MOTOR)
    assert le.texto == TEXTO and origem.startswith("kaggle T4")
    assert K.importar(r, m, MOTOR, tmp_path)["ja_havia"] == 1           # idempotente


def test_raster_divergente_recusa_o_lote_inteiro(tmp_path):
    r, m = _arqs(tmp_path, "c" * 64)
    assert "recusado" in K.importar(r, m, MOTOR, tmp_path)
    assert O.CacheImagem(tmp_path / O.PASTA_DEDUP).obter("a" * 64, MOTOR) is None


def test_resultado_de_outro_lote_e_recusado(tmp_path):
    r, m = _arqs(tmp_path, "a" * 64)
    man = json.loads(m.read_text()); man["lote"] = "L2"; m.write_text(json.dumps(man))
    assert "recusado" in K.importar(r, m, MOTOR, tmp_path)


def test_em_voo_pula_o_que_outro_lote_em_curso_levou(tmp_path):
    """18/12/2026: várias contas do Kaggle — o PDF que outro lote ainda em curso levou não é exportado de novo; o lote
    já importado (sem `pdfs/`) não segura nada."""
    import json as _j
    from tools import ocr_kaggle as K
    for nome, com_pdfs, arq in (("a", True, "s1.pdf"), ("b", False, "s2.pdf")):
        d = tmp_path / nome
        d.mkdir()
        (d / "manifesto.json").write_text(_j.dumps({"lote": nome, "itens": [{"arquivo": arq}]}))
        if com_pdfs:
            (d / "pdfs").mkdir()
    eu = tmp_path / "c"
    eu.mkdir()
    assert K.em_voo(eu) == {"s1"}
