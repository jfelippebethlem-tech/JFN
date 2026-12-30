# -*- coding: utf-8 -*-
"""Causas da quarentena de 29/12/2026 no leitor: cada uma com controle positivo e negativo."""
import pymupdf as fitz
import pytest

from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.aplicacao.estagios import ErroPermanente
from compliance_agent.fluxo.supervisor import causa_primeiro
from compliance_agent.sei import ocr_docs, office_texto
from compliance_agent.sei import pacote as PC


def _pdf_com_ciclo(tmp_path):
    """Um PDF bom seguido de uma gravação incremental que aponta o índice de páginas para si mesmo."""
    bom = tmp_path / "bom.pdf"
    d = fitz.open()
    for i in range(3):
        d.new_page().insert_text((72, 72), f"Folha {i} do contrato de prestação de serviços de limpeza. " * 2)
    d.save(bom)
    raiz = int(d.xref_get_key(d.pdf_catalog(), "Pages")[1].split()[0])
    d = fitz.open(bom)
    kids = d.xref_get_key(raiz, "Kids")[1].strip("[]").split(" R")[:-1]
    d.xref_set_key(raiz, "Kids", f"[{kids[0]} R {raiz} 0 R {kids[2]} R]")   # só a folha do meio: primeira e última abrem
    d.saveIncr()
    return bom


def test_pdf_com_indice_de_paginas_quebrado_pela_ultima_gravacao_abre_na_anterior(tmp_path, monkeypatch):
    from compliance_agent.aplicacao.estagios import arvore as A
    monkeypatch.setattr(A, "RAIZ", tmp_path)
    pdf = _pdf_com_ciclo(tmp_path)
    r = T.extrair(pdf)
    assert r["revisao_anterior"] and len(r["paginas"]) == 3 and "Folha 2" in r["paginas"][2]["texto"]
    assert PC.REVISAO in PC.documento(pdf).name                        # o OCR e a conferência abrem o mesmo derivado


def test_pdf_cortado_na_transferencia_e_invalido_e_o_resto_ilegivel_segue_erro(tmp_path):
    cortado = tmp_path / "c.pdf"
    cortado.write_bytes(b"%PDF-1.7\n" + b"\x00" * 4000)
    r = T.extrair(cortado)
    assert r["perfil"] == T.INVALIDA and "cortado" in r["invalido"]
    inteiro = tmp_path / "i.pdf"
    inteiro.write_bytes(b"%PDF-1.7\n" + b"\x00" * 4000 + b"\n%%EOF\n")
    with pytest.raises(ErroPermanente, match="não abre como documento"):
        T.extrair(inteiro)


def test_rtf_vai_ao_extrator_de_office(tmp_path, monkeypatch):
    monkeypatch.setattr(office_texto, "_do_doc", lambda b: "Nota de empenho do exercício" if b.startswith(b"{\\rtf") else "")
    rtf = tmp_path / "630.html"
    rtf.write_bytes(b"{\\rtf1\\ansi Nota de empenho}")
    assert "Nota de empenho" in T.extrair(rtf)["paginas"][0]["texto"]


def test_moldura_do_sei_continua_saindo_e_linha_longa_nao_e_quadratica():
    t = "Ofício 3\nTermo (123) SEI SEI-270060/000212/2023 / pg. 4\ncorpo SEI não é rodapé\n"
    assert ocr_docs.texto_proprio(t) == "Ofício 3\n\ncorpo SEI não é rodapé"
    assert ocr_docs._RX_MOLDURA.pattern.startswith(r"^[^\n]*\bSEI")


def test_correcao_repetida_na_folha_usa_a_linha_da_prova():
    linhas = [{"texto": "item 5,80", "bbox": [0, 0, 1, 1]}, {"texto": "total 5,80", "bbox": [0, 2, 1, 3]}]
    pg = {"texto": "item 5,80\ntotal 5,80", "linhas": linhas}
    e5 = {"nativo": {"1": ""}, "paginas": {"1": {**pg, "estado": O.TEXTO}}, "texto_sha": "s"}
    x = {"pagina": 1, "de": "5,80", "para": "6,80", "bbox": [0.0, 2.0, 1.0, 3.0]}
    assert O.corrigir(e5, [x])["paginas"]["1"]["texto"] == "item 5,80\ntotal 6,80"
    sem_lugar = {**x, "bbox": [9.0, 9.0, 9.0, 9.0]}
    assert O.corrigir(e5, [sem_lugar]) is e5                    # não se acha qual é: o documento segue, o número fica a conferir
    assert O.corrigir(e5, [sem_lugar, x])["correcoes"] == [x]   # e não leva junto a que se acha


def test_causa_de_mensagem_com_varias_linhas_e_a_excecao_e_nao_o_resto_dela():
    erro = ('Traceback (most recent call last):\n  File "a.py", line 1, in f\n    raise RuntimeError(x)\n'
            "RuntimeError: binário abc não está no disco; rsync falhou: rc=23\nrsync: [Receiver] write error: Broken pipe\n")
    assert causa_primeiro(erro).splitlines()[0].startswith("RuntimeError: binário abc")


def test_word_so_com_papel_timbrado_le_o_cabecalho_pelo_pdf(monkeypatch):
    """29/12/2026: o corpo vazio saía «sem texto legível», com o cabeçalho e o rodapé escritos."""
    import shutil
    import subprocess
    from pathlib import Path

    import pymupdf

    from compliance_agent.sei import office_texto as O
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/soffice" if n == "soffice" else None)
    pedidos = []

    def soffice(cmd, **_):
        para, pasta = cmd[cmd.index("--convert-to") + 1], Path(cmd[cmd.index("--outdir") + 1])
        pedidos.append(para)
        if para == "pdf":
            d = pymupdf.open()
            d.new_page().insert_text((72, 40), "Universidade do Estado")
            d.save(pasta / "in.pdf")
        else:
            (pasta / "in.txt").write_text(corpo, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(subprocess, "run", soffice)
    corpo = "\ufeff\n"
    assert "Universidade do Estado" in O._do_doc(b"x") and pedidos == ["txt:Text", "pdf"]
    corpo = "Despacho"
    pedidos.clear()
    assert O._do_doc(b"x") == "Despacho" and pedidos == ["txt:Text"]
