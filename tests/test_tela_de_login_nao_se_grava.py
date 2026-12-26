# -*- coding: utf-8 -*-
"""A tela de login do SEI não vira documento em quem GRAVA (26/12/2026).

Os caches lidos até 12/07/2026, antes do conserto da leitura pela árvore, guardaram a tela de login (893 letras) no lugar de
cada documento; o arquivador do cache a levou ao acervo com `captura_completa: true` (54 processos, 1.306 documentos)."""
import asyncio
import json

import tools.sei_arquivar_do_cache as M
import tools.sei_reader as SR
from compliance_agent.sei import acervo_texto

LOGIN = ("GOVERNO DO ESTADO DO RIO DE JANEIRO\nSistema Eletrônico de Informações\n\n" + "AGENERSA\nAGERIO\nALERJ\n" * 30
         + "\nACESSAR\n\n\nAutenticação em dois fatores")
TEOR = "Despacho de encaminhamento de processo ao setor de contratos. " * 12


def test_arquivador_recusa_o_cache_que_so_tem_a_tela(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(M, "CACHE", cache)
    monkeypatch.setattr(M, "ARQUIVO", tmp_path / "arq")
    monkeypatch.setattr(M, "_VEREDITOS", tmp_path / "v.json")
    for num, textos in (("030001/000001/2024", [LOGIN, LOGIN]), ("030001/000002/2024", [LOGIN, TEOR])):
        (cache / f"cdp_SEI_{num.replace('/', '_')}.json").write_text(json.dumps({
            "numero": f"SEI-{num}", "documentos": [{}, {}],
            "conteudo_documentos": [{"doc": f"Doc {i}", "conteudo": t} for i, t in enumerate(textos)]}), encoding="utf-8")
    fila = M.candidatos()
    assert [c["numero"] for c in fila] == ["SEI-030001/000002/2024"]
    assert [d["doc"] for d in fila[0]["dados"]["conteudo_documentos"]] == ["Doc 1"]
    assert fila[0]["na_arvore"] == 2, "o documento que veio como tela de login conta como falta"


def test_fusao_do_cache_nao_resgata_a_tela(tmp_path):
    f = tmp_path / "cdp_SEI_x.json"
    f.write_text(json.dumps({"conteudo_documentos": [{"doc": "A", "conteudo": LOGIN}, {"doc": "B", "conteudo": TEOR}]}),
                 encoding="utf-8")
    SR._grava_cache_atomico(f, {"conteudo_documentos": [{"doc": "C", "conteudo": TEOR}]})
    assert [d["doc"] for d in json.loads(f.read_text(encoding="utf-8"))["conteudo_documentos"]] == ["C", "B"]


class _Quadro:
    def __init__(self, texto):
        self.texto = texto

    name = url = ""

    async def evaluate(self, js, *a):
        return 0 if "querySelectorAll" in js else self.texto


class _Pagina:
    def __init__(self, texto):
        self.frames = [_Quadro(texto)]
        self.context = self
        self.request = self

    async def get(self, *a, **k):
        raise RuntimeError("sem rede")

    async def goto(self, *a, **k):
        return None

    async def wait_for_timeout(self, ms):
        return None


def test_leitor_nao_devolve_a_tela_de_login_como_documento():
    doc = {"texto": "Despacho 1", "url": "https://sei.rj.gov.br/sei/controlador.php?acao=x&id_documento=1"}
    assert asyncio.run(SR._conteudo_doc(_Pagina(LOGIN), doc)) is None
    assert "login" in SR.ULTIMA_FALHA_CONTEUDO
    assert asyncio.run(SR._conteudo_doc(_Pagina(TEOR), doc))["conteudo"] == TEOR


def test_documento_que_cita_o_login_nao_e_a_tela():
    assert acervo_texto.tela_de_login(LOGIN)
    assert not acervo_texto.tela_de_login("Ofício. " + LOGIN)
    assert not acervo_texto.tela_de_login(TEOR)
