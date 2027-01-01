"""27/11/2026 — pesquisa PÚBLICA do SEI-RJ para os RESTRITO da unidade: a árvore e os links dos documentos."""
from compliance_agent.sei import pesquisa_publica as PP

_LINHA = ('<tr class="infraTr{c}"><td class="no-print">&nbsp;</td><td data-label="Processo / Documento">{doc}</td>'
          '<td data-label="Tipo">{tipo}</td><td data-label="Data">01/02/2025</td><td>02/02/2025</td>'
          '<td data-label="Unidade">SEDEC/X</td></tr>')
_LINK = ("<a href=\"javascript:void(0);\" onclick=\"window.open('md_pesq_documento_consulta_externa.php?d-abc&amp;"
         "x=1');\">{n}</a>")


def _pagina(*linhas):
    return ('<p>Restrito - Para visualizar o conteúdo deste processo, entre em contato com a unidade.</p>'
            '<table id="tblDocumentos"><tr><th>Processo / Documento</th></tr>' + "".join(linhas) + "</table>")


def test_documento_com_link_e_sem_link_e_o_aviso_nao_e_veredito():
    p = _pagina(_LINHA.format(c="Clara", doc=_LINK.format(n="111"), tipo="Ofício 6"),
                _LINHA.format(c="Escura", doc="222", tipo="Nota fiscal"))
    a = PP.ler_arvore(p)
    assert [(d.numero, d.tipo, d.unidade) for d in a.documentos] == [("111", "Ofício 6", "SEDEC/X"),
                                                                     ("222", "Nota fiscal", "SEDEC/X")]
    assert a.documentos[0].url == PP.BASE + "md_pesq_documento_consulta_externa.php?d-abc&x=1" and a.documentos[1].url is None
    assert PP.classificar(a) == PP.PUBLICO_COM_DOCS                 # o aviso «Restrito» aparece e os docs abrem


def test_so_arvore_e_nao_achado():
    assert PP.classificar(PP.ler_arvore(_pagina(_LINHA.format(c="Clara", doc="222", tipo="X")))) == PP.SO_ARVORE
    assert PP.classificar(PP.ler_arvore("<html>nada</html>")) == PP.NAO_ACHADO and PP.classificar(None) == PP.NAO_ACHADO


def test_resposta_do_ajax_em_iso_8859_1():
    assert PP.resposta_ajax('{"html": "Pregão"}'.encode("iso-8859-1")) == {"html": "Pregão"}


DESAFIO = (b"<html>\n<head></head>\n<body>\n<script type=\"text/javascript\">\neval(function(p,a,c,k,e,d){return p}('1B 13',57,95,"
           b"'cookiesession8341'.split('|'),0,{}))</script>\n</body>\n</html>")


def test_pagina_do_firewall_nao_e_documento_nem_processo_nao_encontrado(monkeypatch, tmp_path):
    """23/12/2026: 85 páginas do firewall guardadas como peça «em branco»."""
    import json

    import pytest
    monkeypatch.setattr(PP.time, "sleep", lambda s: None)
    assert PP.eh_desafio(DESAFIO)
    assert not any(PP.eh_desafio(x) for x in (b"", b"%PDF-1.4", b"<html><script>x</script><p>Despacho</p></html>",
                                              DESAFIO.replace(b"</body>", b"<p>Despacho</p></body>")))
    vez = iter([DESAFIO, b"%PDF-1.4 a"])
    assert PP.pegar(lambda u: next(vez), "u") == b"%PDF-1.4 a"
    with pytest.raises(RuntimeError, match="firewall"):
        PP.pegar(lambda u: DESAFIO, "u")

    arv = PP.ler_arvore(_pagina(_LINHA.format(c="Clara", doc=_LINK.format(n="111"), tipo="Ofício 6")))
    nav = PP.NavegadorPublico(sessao=object(), baixar=lambda u: DESAFIO, consultar_fn=lambda s, p: (PP.PUBLICO_COM_DOCS, arv))
    m = json.loads((nav.capturar("080002/000001/2026", {}, tmp_path) / "manifest.json").read_text())
    assert m["completo"] is False and m["docs"][0]["ok"] is False and not m["docs"][0]["arquivo"]

    class S:
        class c:
            @staticmethod
            def get(u):
                return type("R", (), {"text": DESAFIO.decode()})
    monkeypatch.setattr(PP, "buscar", lambda s, p: "u")
    with pytest.raises(RuntimeError, match="firewall"):
        PP.consultar(S, "080002/000001/2026")


def test_pagina_do_firewall_ja_guardada_e_leitura_invalida(tmp_path):
    from compliance_agent.aplicacao.estagios import texto as T
    f = tmp_path / "000.html"
    f.write_bytes(DESAFIO)
    ex = T.extrair(f)
    assert ex["perfil"] == T.INVALIDA and "firewall" in ex["invalido"]


def test_busca_repete_quando_o_firewall_responde_no_lugar_do_json(monkeypatch):
    """23/12/2026: 7 árvores em quarentena com «JSONDecodeError» — era a página do firewall."""
    from types import SimpleNamespace

    import pytest

    from compliance_agent.sei import pesquisa_publica as PP
    monkeypatch.setattr(PP.time, "sleep", lambda s: None)
    tela = b"<html><head><script>eval(function(p,a,c,k,e,d){return p}('x',1,1,''))</script></head><body></body></html>"
    fila = [tela, b'{"html": ""}']
    sessao = SimpleNamespace(c=SimpleNamespace(post=lambda *a, **k: SimpleNamespace(content=fila.pop(0), status_code=200)))
    assert PP.buscar(sessao, "080002/023814/2026") is None and fila == []
    with pytest.raises(RuntimeError, match="no lugar do JSON"):
        PP.resposta_ajax(b"<html>manutencao</html>")


def test_registro_orfao_do_indice_nao_e_publico_e_nao_vira_falha():
    """O índice cita o processo, o servidor não o abre: resposta definitiva (a árvore segue para «fora de alcance», rota
    ofício). Qualquer OUTRO erro do SEI continua sendo falha."""
    import pytest

    def sessao(descricao):
        xml = f'<?xml version="1.0" encoding="iso-8859-1"?>\n<erros><erro descricao="{descricao}"></erro></erros>'

        class C:
            @staticmethod
            def post(url, content=None, headers=None):
                return type("R", (), {"content": xml.encode("iso-8859-1"), "status_code": 200})()
        return type("S", (), {"c": C})()
    assert PP.consultar(sessao("Atributo [StaProtocolo] não recebeu valor."), "080002/006405/2026") == (PP.NAO_ACHADO, None)
    with pytest.raises(RuntimeError, match="no lugar do JSON"):
        PP.consultar(sessao("Erro conectando ao banco."), "080002/006405/2026")


def test_celula_do_numero_sem_fechar_nao_desloca_as_colunas():
    """26/12/2026, lido ao vivo (270004/003172/2024): o documento sem link e sem cadeado vem com o `<td>` do número aberto."""
    aberta = ('<tr class="infraTrClara"><td  class="no-print" data-label="Tipo">&nbsp;</td><td  align="center" style="padding-right:22px"  '
              'data-label="Data"><span class="retiraAncoraPadraoAzul">89875038</span><td  align="center" data-label="Unidade">Boletim '
              '</td><td align="center">18/12/2024</td><td align="center">19/12/2024</td><td align="center"><a alt="Seção" '
              'class="ancoraSigla">SEDEC/CBMERJ/CISJD</a></td><td  align="center" class="colunaAcoes"></td></tr>')
    a = PP.ler_arvore(_pagina(aberta, _LINHA.format(c="Clara", doc=_LINK.format(n="111"), tipo="Ofício 6")))
    assert [(d.numero, d.tipo, d.data, d.inclusao, d.unidade) for d in a.documentos] == [
        ("89875038", "Boletim", "18/12/2024", "19/12/2024", "SEDEC/CBMERJ/CISJD"),
        ("111", "Ofício 6", "01/02/2025", "02/02/2025", "SEDEC/X")]
    assert PP._doc_arvore(a.documentos[0], {"89875038": "ABCD1234"})["crc"] == "ABCD1234"      # volta a sair pela Conferência


def test_manifesto_publico_diz_o_que_nao_tem_link(tmp_path):
    import json
    arv = PP.ler_arvore(_pagina(_LINHA.format(c="Clara", doc="SEI-080007/001406/2024", tipo="Administrativo: Correspondência"),
                                _LINHA.format(c="Clara", doc=_LINK.format(n="111"), tipo="Ofício 6")))
    nav = PP.NavegadorPublico(sessao=object(), baixar=lambda u: b"%PDF-1.4 a", consultar_fn=lambda s, p: (PP.PUBLICO_COM_DOCS, arv))
    m = json.loads((nav.capturar("080002/000001/2026", {}, tmp_path) / "manifest.json").read_text())
    assert [d.get("restrito") for d in m["docs"]] == [True, None]


def test_documento_que_nao_veio_leva_o_motivo(tmp_path):
    """26/12/2026: 288 documentos de 165 processos dados por perdidos sem motivo; a pública abria o link e devolvia 0 byte."""
    import json
    arv = PP.ler_arvore(_pagina(*[_LINHA.format(c="Clara", doc=_LINK.format(n=n), tipo="Ordem") for n in ("111", "222", "333")],
                                _LINHA.format(c="Clara", doc="SEI-080007/001406/2024", tipo="Administrativo")))
    corpos = iter([b"%PDF-1.4 a", b"", OSError("rede caiu")])

    def baixar(_u):
        c = next(corpos)
        if isinstance(c, Exception):
            raise c
        return c
    nav = PP.NavegadorPublico(sessao=object(), baixar=baixar, consultar_fn=lambda s, p: (PP.PUBLICO_COM_DOCS, arv))
    docs = json.loads((nav.capturar("080002/000001/2026", {}, tmp_path) / "manifest.json").read_text())["docs"]
    assert [d.get("motivo") for d in docs[:3]] == [None, PP.VAZIO, "OSError: rede caiu"]
    assert docs[3]["motivo"].startswith("não tentado")           # não conta como tentativa em `irrecuperaveis`


_CHAVE = ('<img src="imagens/sei_chave_restrito.svg" style="vertical-align: middle;" '
          'title="Acesso Restrito. &#13Informação Pessoal (Art. 31 da Lei nº 12.527/2011)">')


def _tabela(*celulas):
    return ('<table id="tblDocumentos">' + "".join(
        f'<tr class="infraTrClara"><td class="no-print">&nbsp;</td><td align="center">{c}</td><td align="center">{t}</td>'
        f'<td align="center">19/12/2024</td><td align="center">19/12/2024</td><td align="center"><a>FAPERJ/DEPFINANC</a></td>'
        f'<td class="colunaAcoes"></td></tr>' for c, t in celulas) + "</table>")


def test_a_marca_de_restrito_guarda_a_hipotese_legal_e_separa_o_que_so_nao_tem_link():
    """26/12/2026: 31.965 peças marcadas restritas sem dizer quem marcou. A página traz a chave com a hipótese."""
    a = PP.ler_arvore(_tabela((f"<span>89866282</span>{_CHAVE}", "Nota de Empenho Original - NE"), ("<span>149696548</span>", "Despacho")))
    chave, nascendo = (PP._doc_arvore(d) for d in a.documentos)
    assert chave["restrito"] and chave["hipotese"] == "Acesso Restrito. Informação Pessoal (Art. 31 da Lei nº 12.527/2011)"
    assert nascendo["restrito"] and "hipotese" not in nascendo and nascendo["sem_chave"]


def test_processo_anexado_vira_relacionado_e_guarda_o_lugar():
    """080002/003353/2024: a linha do anexado tem link de processo; ia como «restrito» e ninguém lia o anexado.
    Fica na posição dele: sem isso a árvore gravada pareceria mudada e o arquivo NNN mudaria de dono."""
    from compliance_agent.aplicacao.estagios import arvore as E2
    linha = ("""<a onclick="window.open('md_pesq_processo_exibir.php?32Rs,,');" title="Administrativo">SEI-080002/003919/2025</a>""",
             "Administrativo: Elaboração de Correspondência Interna")
    a = PP.ler_arvore(_tabela(linha, (f"<span>77359829</span>{_CHAVE}", "Despacho")))
    pg = PP.NavegadorPublico(sessao=object(), consultar_fn=lambda s, p: (PP.SO_ARVORE, a)).arvore("080002/003353/2024", 0)
    assert pg.relacionados == ["080002/003919/2025"]
    assert pg.docs[0]["anexado"] == "080002/003919/2025" and "sem_chave" not in pg.docs[0] and pg.docs[1]["hipotese"]
    antes = [{"t": "Administrativo: Elaboração de Correspondência Interna (SEI-080002/003919/2025)", "id_documento": "pSEI-080002/003919/2025"},
             {"t": "Despacho (77359829)", "id_documento": "p77359829"}]
    assert E2.identidade(pg.docs) == E2.identidade(antes)


def test_zip_sem_nada_dentro_conta_como_vazio():
    """150016/004910/2024: a pública entregou 22 bytes, só o rodapé do .zip; o que tem conteúdo passa."""
    assert PP.pegar(lambda u: b"PK\x05\x06" + b"\0" * 18, "u") == b""
    assert PP.pegar(lambda u: b"PK\x03\x04resto", "u") == b"PK\x03\x04resto"
