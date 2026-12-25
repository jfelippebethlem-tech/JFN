# -*- coding: utf-8 -*-
"""Árvore do SEI por requisição direta: só vale inteira e do processo certo; o resto volta ao navegador."""
import asyncio

import pytest

from compliance_agent.sei import arvore_http as AH

PROC = "330001/000707/2025"
H = "&infra_hash=abc"


def no(tipo, i, pai, titulo):
    url = f"controlador.php?acao=arvore_visualizar&id_procedimento=1{'&id_documento=' + i if tipo == 'DOCUMENTO' else ''}{H}"
    return f'Nos[0] = new infraArvoreNo("{tipo}","{i}",{pai},"{url}","ifr","{titulo}","{titulo}","a.svg",null,true);\n'


INICIO = f'<form id="frmProtocoloPesquisaRapida" method="post" action="controlador.php?acao=protocolo_pesquisa_rapida{H}">'
TRAB = f'<iframe id="ifrArvore" src="controlador.php?acao=procedimento_visualizar&amp;id_procedimento=1{H}"></iframe>'
ARV = (no("PROCESSO", "1", "null", f"SEI-{PROC}") + no("PASTA", "PASTA1", '"1"', "I")
       + no("DOCUMENTO", "30", '"1"', 'Of\u00edcio \\"A\\" (3000)')
       + f"Pastas[1]['link'] = 'controlador.php?acao=procedimento_paginar&no_pai=PASTA1{H}';\n"
       + "Pastas[1]['protocolos'] = '10,20';\n"
       + f'<a href="controlador.php?acao=procedimento_gerar_pdf&id_procedimento=1{H}">'
       + f'<a target="_blank" href="controlador.php?acao=procedimento_trabalhar&acao_origem=x{H}" class="c">460001/001241/2023</a>')
PASTA = "OK " + no("DOCUMENTO", "10", '"PASTA1"', "Edital (1000)") + no("DOCUMENTO", "20", '"PASTA1"', "Ata &amp; anexo (2000)")


def sei(**troca):
    paginas = {"inicio": INICIO, "protocolo_pesquisa_rapida": TRAB, "procedimento_visualizar": ARV,
               "procedimento_paginar": PASTA, **troca}
    feitas = []

    async def pedir(url, form=None):
        acao = url.split("acao=")[1].split("&")[0] if "acao=" in url else "inicio"
        feitas.append((acao, form))
        r = paginas[acao]
        return r if isinstance(r, AH.Resposta) else AH.Resposta(200, url, "text/html; charset=iso-8859-1",
                                                                r.encode("cp1252"))
    pedir.feitas = feitas
    return pedir


def ler(pedir):
    return asyncio.run(AH.ler(pedir, PROC))


def test_arvore_inteira_com_pasta_fechada_e_relacionado():
    p = sei()
    r = ler(p)
    assert [(d["titulo"], d["url"].count("id_documento=")) for d in r["documentos"]] == [
        ('Of\u00edcio "A" (3000)', 1), ("Edital (1000)", 1), ("Ata & anexo (2000)", 1)]
    assert r["relacionados"] == [{"texto": "460001/001241/2023"}]
    assert r["url_pdf"].startswith(AH.RAIZ_SEI + "controlador.php?acao=procedimento_gerar_pdf")
    assert p.feitas[1] == ("protocolo_pesquisa_rapida", {"txtPesquisaRapida": f"SEI-{PROC}"})
    assert p.feitas[3][1]["hdnProtocolos"] == "10,20"


@pytest.mark.parametrize("troca,motivo", [
    ({"inicio": "<html>login</html>"}, "sem o campo"),
    ({"inicio": AH.Resposta(200, "https://sei.rj.gov.br/sip/login.php?x", "text/html", b"")}, "login"),
    ({"inicio": AH.Resposta(503, AH.RAIZ_SEI, "text/html", b"")}, "HTTP 503"),
    ({"inicio": "Web Page Blocked! Attack ID: 1"}, "firewall"),
    ({"protocolo_pesquisa_rapida": "Nenhum resultado encontrado."}, "endereço não está"),
    ({"procedimento_visualizar": ARV.replace(PROC, "330001/000708/2025")}, "não é a do processo"),
    ({"procedimento_paginar": "OK " + no("DOCUMENTO", "10", '"PASTA1"', "Edital (1000)")}, "1 de 2"),
    ({"procedimento_paginar": ""}, "0 de 2"),
    ({"procedimento_visualizar": no("PROCESSO", "1", "null", f"SEI-{PROC}")}, "sem documento"),
])
def test_resposta_200_errada_nao_vira_arvore(troca, motivo):
    with pytest.raises(AH.RespostaInesperada, match=motivo):
        ler(sei(**troca))


def test_restrito_e_a_frase_do_sei_sobre_este_processo():
    frase = f"Unidade atual não possui acesso ao processo restrito SEI-{PROC}"
    p = sei(protocolo_pesquisa_rapida=f"<script>alert('{frase}.');</script>")
    r = ler(p)
    assert r["documentos"] == [] and PROC in r["restrito"]
    assert len(p.feitas) == 2                                # restrito para aqui: nada mais é pedido
    with pytest.raises(AH.RespostaInesperada, match="outro processo"):
        ler(sei(protocolo_pesquisa_rapida=frase.replace("000707", "000999")))


def test_lote_so_grava_pdf_de_verdade(tmp_path):
    form = f'<form id="frmProcedimentoPdf" method="post" action="controlador.php?acao=procedimento_gerar_pdf&v=2{H}">'
    pronto = f"<script>ifr.src='controlador.php?acao=exibir_arquivo&nome=x{H}';</script>"

    def lote(resultado, arquivo):
        async def pedir(url, dados=None):
            return AH.Resposta(200, url, "text/html", (resultado if dados else form).encode("cp1252"))

        async def baixar(url, destino):
            assert "acao=exibir_arquivo" in url
            destino.write_bytes(arquivo)
        fp = tmp_path / "l.pdf"
        fp.unlink(missing_ok=True)
        return asyncio.run(AH.pedir_lote(pedir, baixar, AH.RAIZ_SEI + "controlador.php?acao=procedimento_gerar_pdf", "1±a",
                                         fp)), fp
    r, fp = lote(pronto, b"%PDF-1.4 x")
    assert r == ("ok", "") and fp.read_bytes() == b"%PDF-1.4 x"
    r, fp = lote('Erro na manipulação do documento "Ata (2000)".', b"")
    assert r == ("erro_doc", "Ata (2000)") and not fp.exists()
    assert lote(pronto, b"<html>login")[0][0] == "erro_500"
    r, fp = lote("Erro gerando PDF", b"%PDF-")
    assert r[0] == "erro_500" and not fp.exists()


def test_formulario_sai_na_codificacao_do_sei():
    assert AH.codificar({"a": "1±Ofício¥"}) == b"a=1%B1Of%EDcio%A5"


def test_desligado_por_padrao_nao_pede_nada(monkeypatch):
    monkeypatch.delenv(AH.ENV, raising=False)
    assert asyncio.run(AH.tentar(None, PROC)) is None        # ctx None: qualquer pedido quebraria


def test_ligado_e_sem_resposta_boa_volta_ao_navegador(monkeypatch, capsys):
    monkeypatch.setenv(AH.ENV, "1")
    monkeypatch.setattr(AH, "transporte", lambda ctx: sei(procedimento_paginar=""))
    assert asyncio.run(AH.tentar(None, PROC)) is None
    assert "sigo pelo navegador" in capsys.readouterr().out


def test_e2_recebe_a_pagina_da_arvore(monkeypatch):
    from compliance_agent.aplicacao.estagios import arvore as A
    monkeypatch.setenv(AH.ENV, "1")
    monkeypatch.setattr(AH, "transporte", lambda ctx: sei())
    pa = asyncio.run(A.NavegadorSEI._por_http(None, PROC))
    assert pa.via == "http" and [A.id_documento(d) for d in pa.docs] == ["30", "10", "20"]
    assert pa.relacionados == ["460001/001241/2023"] and pa.restrito is None
    monkeypatch.setenv(AH.ENV, "0")
    assert asyncio.run(A.NavegadorSEI._por_http(None, PROC)) is None
