# -*- coding: utf-8 -*-
"""01/01/2027: a posição do documento muda entre capturas. Quem casava o acervo com `integra_<tag>/NNN.pdf` pela posição dava a um
documento o arquivo de outro (4.562 em 5 processos). As quatro ferramentas perguntam o nome a `acervo_texto.stem_no_cache`."""
import json

import pytest

from compliance_agent.aplicacao.estagios import texto_ocr_legado as L
from compliance_agent.sei import acervo_texto, ocr_docs
from tools import sei_ocr_gpu_fila as F
from tools import sei_reparar_vazios as V
from tools import sei_resgatar_escaneados as E

pytestmark = pytest.mark.skipif(not hasattr(acervo_texto, "stem_no_cache"), reason="depende de acervo_texto.stem_no_cache")
TAG = "080001_000001_2026"
NOTA, OFICIO = "Nota Fiscal 7 (90000001)", "Ofício 9 (90000002)"


@pytest.fixture
def acervo(tmp_path, monkeypatch):
    """O arquivo ganhou um documento no começo: a nota é a nº 1 dele e a 000.pdf do cache."""
    arq, cache = tmp_path / "sei_arquivo", tmp_path / "sei_cache"
    integra = cache / f"integra_{TAG}"
    (arq / TAG / "texto").mkdir(parents=True)
    integra.mkdir(parents=True)
    docs = [{"i": 0, "titulo": OFICIO, "texto": "texto/000.txt", "chars": 0}, {"i": 1, "titulo": NOTA, "texto": "texto/001.txt", "chars": 0}]
    for d in docs:
        (arq / TAG / d["texto"]).write_text(f"[{d['titulo']}]")
    (arq / TAG / "manifest.json").write_text(json.dumps({"docs": docs}))
    (integra / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "titulo": NOTA, "arquivo": "000.pdf"},
                                                               {"i": 1, "titulo": "Anexo (90000003)", "arquivo": "001.pdf"}]}))
    for n in ("000", "001"):
        (integra / f"{n}.pdf").write_bytes(n.encode() * 10_000)
    for m in (V, E, F):
        monkeypatch.setattr(m, "ARQUIVO", arq)
        monkeypatch.setattr(m, "CACHE", cache, raising=False)
    return arq


def test_reparar_vazios(acervo):
    assert [(a["titulo"], a["pdf"].name) for a in V.candidatos()] == [(NOTA, "000.pdf")]
    assert len(V.candidatos(por_identificador=True)) == 2        # ali quem acha o dono é o cabeçalho do PDF


def test_resgatar_escaneados(acervo, monkeypatch):
    monkeypatch.setattr(E, "_so_imagem", lambda p: True)
    monkeypatch.setattr(ocr_docs, "ocr_documento", lambda b, tipo: f"lido de {b[:3].decode()} " * 20)
    assert [(g["titulo"], g["i"]) for g in E.resgatar(TAG, True)] == [(NOTA, 1)]
    assert "lido de 000" in (acervo / TAG / "texto/001.txt").read_text()


def test_fila_da_gpu_nao_pede_arquivo_de_outro_documento(acervo):
    """O resultado volta pela posição (`tag`, `i`): documento que mudou de lugar fica fora, em vez de receber o texto de outro."""
    frio = {f"integra_{TAG}/{n}.pdf" for n in ("000", "001")}
    assert F.montar(frio, set()) == []


def test_migracao_da_fila_antiga(acervo):
    docs = L.pela_captura({("080001/000001/2026", 0): "sei:90000002", ("080001/000001/2026", 1): "sei:90000001"},
                          {TAG: "080001/000001/2026"}, acervo.parent / "sei_cache")
    assert docs == {("080001/000001/2026", 0): "sei:90000001"}
