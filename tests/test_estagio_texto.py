# -*- coding: utf-8 -*-
"""E4 `texto` (O3.4): perfil por página (nativa/escaneada/branca) e do documento (mista/invalida), transformacao +
versão de texto + lateral no PG (esquema temporário), efeito que relê o PDF e pega o lateral adulterado,
idempotência pela entrada e o binário achado pela aquisição do E3 (sha256 conferido). PDFs gerados aqui (PyMuPDF)."""
import json
import uuid
from pathlib import Path

import pytest
import yaml

from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente, estagio_de
from compliance_agent.aplicacao.estagios import texto as T
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture

PROC = "270006/000236/2026"
NATIVO = "Nota de liquidação 2026NL000123 — valor R$ 1.234,56 — credor 11.222.333/0001-81 conferido. "


def pdf_de(caminho, paginas):
    """`paginas`: lista de 'nativa' | 'escaneada' | 'branca' | 'vetorial' | ('escaneada', 'carimbo')."""
    import pymupdf as fitz
    doc = fitz.open()
    for k, p in enumerate(paginas):
        tipo, carimbo = (p, "") if isinstance(p, str) else p
        pg = doc.new_page()
        if tipo == "nativa":
            pg.insert_text((72, 72), NATIVO, fontsize=9)
        elif tipo == "vetorial":                     # texto impresso em CURVAS (sem fonte): ficha do SIGA, NE do SIAFE
            for j in range(40):
                pg.draw_line((72 + 3 * j, 100), (74 + 3 * j, 110))
        elif tipo in ("tiras", "foto_pequena"):      # digitalização em tiras / uma foto que ocupa 10% da folha
            for j in range(5 if tipo == "tiras" else 1):
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 20), 0)
                pix.set_rect(pix.irect, (90, 90, 90 + j))
                pg.insert_image(fitz.Rect(20, 20 + 90 * j, 580, 105 + 90 * j), pixmap=pix, keep_proportion=False)
        elif tipo == "escaneada":
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), 0)
            pix.set_rect(pix.irect, (200, 200, 200 - k))       # uma imagem por página (dedup por hash é O3.6)
            pg.insert_image(fitz.Rect(20, 20, 580, 800), pixmap=pix)
            if carimbo:
                pg.insert_text((30, 30), carimbo, fontsize=6)
    doc.save(caminho)
    doc.close()
    return caminho


def ctx(tipo: str, doc_id: str, sha: str, ficha: int = 1) -> Contexto:
    return Contexto(no="vm2", tipo=tipo, chave=T.chave_job(tipo, PROC, doc_id, sha), ficha=ficha, tentativa=1)


@pytest.fixture()
def pg():
    import psycopg
    nome = f"tmp_textoocr_{uuid.uuid4().hex[:10]}"
    T.aplicar_schema(DSN, nome)
    T.aplicar_schema(DSN, nome)                                       # idempotente
    con = T.conectar(DSN, nome)
    try:
        yield con, nome
    finally:
        con.close()
        with psycopg.connect(DSN, autocommit=True) as c:
            c.execute(f'DROP SCHEMA IF EXISTS "{nome}" CASCADE')


def rodar_e4(nome, tmp_path, pdf, doc_id="sei:111", ficha=1):
    sha = T.sha256_arquivo(pdf)
    c = ctx("texto", doc_id, sha, ficha)
    pl = {"processo": PROC, "doc_id": doc_id, "sha256": sha, "arquivo": str(pdf), "dsn": DSN, "esquema": nome,
          "raiz_texto": str(tmp_path / "texto")}
    r = T._handler(pl, c)
    return r, T._efeito(pl, c, r), pl, c


# ── puro ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_perfil_por_pagina_e_documento(tmp_path):
    ex = T.extrair(pdf_de(tmp_path / "a.pdf", ["nativa", "escaneada", "branca", ("escaneada", "Pag 4")]))
    assert [p["perfil"] for p in ex["paginas"]] == ["nativa", "escaneada", "branca", "escaneada"]
    assert ex["perfil"] == T.MISTA and ex["escaneadas"] == [2, 4]
    assert ex["paginas"][3]["texto"].strip() == "Pag 4"                 # o carimbo nativo é guardado
    assert T.extrair(pdf_de(tmp_path / "b.pdf", ["nativa", "nativa"]))["perfil"] == T.NATIVA
    assert T.extrair(pdf_de(tmp_path / "c.pdf", ["branca"]))["perfil"] == T.BRANCA
    assert T.texto_composto(ex).count(T.QUEBRA) == 3                    # \f separa as páginas (o E8 conta assim)


def test_texto_de_waf_ou_menu_do_sei_e_invalido(tmp_path):
    import pymupdf as fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Web Page Blocked - Attack ID: 2026 - the url you requested has been blocked")
    doc.save(tmp_path / "waf.pdf")
    ex = T.extrair(tmp_path / "waf.pdf")
    assert ex["perfil"] == T.INVALIDA and "WAF" in ex["invalido"]


def _pdf(arq, *paginas):
    import pymupdf
    doc = pymupdf.open()
    for t in paginas:
        doc.new_page().insert_text((72, 72), t)
    doc.save(arq)
    return arq


def test_documento_real_que_cita_a_tela_nao_e_invalido(tmp_path):
    """23/12/2026: 32 documentos reais descartados pela palavra (080004/000095/2026, 260006/050909/2025, 260007/009912/2024)."""
    for i, paginas in enumerate((
            ("Pesquisa de Precos LOTE 1", "Erro 404 - P\xe1gina n\xe3o encontrada - MJOUNIR02"),
            (":( Ops!\nP\xe1gina n\xe3o encontrada\nTente digitar outra url na barra de endere\xe7o",),
            ("Acompanhamento Especial\nBase de Conhecimento\nControle de Prazos\nControle de Processos",))):
        ex = T.extrair(_pdf(tmp_path / f"{i}.pdf", *paginas))
        assert not ex["invalido"] and ex["perfil"] == T.NATIVA


def test_tela_de_erro_curta_segue_invalida_e_texto_longo_nao():
    from compliance_agent import lex_sei_leitura as L
    assert T.invalido("Acesso negado") and T.invalido("Processos recebidos\nProcessos gerados\nControle de Prazos")
    assert T.invalido("Attack ID: 2026", eh_pdf=True)
    longo = "Clausula primeira do contrato. " * 200
    assert not T.invalido(longo + "chamado: acesso negado ao sistema")
    assert L._texto_integra({"texto": longo + "pagina nao encontrada"}).startswith("Clausula")


def test_pdf_que_nao_abre_e_permanente(tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"isto nao e pdf")
    with pytest.raises(ErroPermanente):
        T.extrair(tmp_path / "x.pdf")


def test_folha_funda_demais_para_o_mupdf_e_lida_pelo_poppler(tmp_path):
    """01/01/2027, 080001/022242/2025: 4 folhas de 55 (anúncio impresso da internet) passam do limite de recortes do MuPDF e
    derrubavam o documento inteiro, 5 vezes, até a quarentena."""
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Primeira folha: pesquisa de precos do item onze")
    doc.new_page().insert_text((72, 72), "Segunda folha: valor total de R$ 1.234,56 com frete")
    xref = doc[1].get_contents()[0]
    doc.update_stream(xref, b"q 0 0 600 850 re W n " * 1100 + doc.xref_stream(xref) + b" Q" * 1100)
    doc.save(tmp_path / "f.pdf")
    ex = T.extrair(tmp_path / "f.pdf")
    assert [p["pagina"] for p in ex["paginas"]] == [1, 2] and ex["perfil"] == T.NATIVA
    assert "Primeira folha" in ex["paginas"][0]["texto"] and "R$ 1.234,56" in ex["paginas"][1]["texto"]


def test_folha_que_ninguem_le_continua_erro(tmp_path, monkeypatch):
    """Sem texto também no poppler, a folha não vira «em branco»: o erro aparece."""
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Folha unica")
    xref = doc[0].get_contents()[0]
    doc.update_stream(xref, b"q 0 0 600 850 re W n " * 1100 + doc.xref_stream(xref) + b" Q" * 1100)
    doc.save(tmp_path / "f.pdf")
    monkeypatch.setattr(T, "_texto_poppler", lambda arq, n: "")
    with pytest.raises(ErroPermanente, match="folha 1"):
        T.extrair(tmp_path / "f.pdf")


def test_zip_sem_nada_dentro_e_invalido_e_pede_a_peca_de_novo(tmp_path):
    """01/01/2027, 150016/004910/2024: 22 bytes, um .zip vazio no lugar do anexo; ia à quarentena e ninguém pedia o certo."""
    (tmp_path / "v.pdf").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    ex = T.extrair(tmp_path / "v.pdf")
    assert ex["perfil"] == T.INVALIDA and "pedir a peça de novo" in ex["invalido"]


def test_pdf_com_senha_e_permanente_na_primeira_tentativa(tmp_path):
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Conta de energia")
    doc.save(tmp_path / "s.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(ErroPermanente, match="PDF com senha") as erro:
        T.extrair(tmp_path / "s.pdf")
    assert str(erro.value).startswith("[fora_de_alcance]")      # resultado do domínio, como o processo restrito


def test_registro_e_rotina_inativa():
    assert estagio_de("texto:x") is T.ESTAGIO
    rot = yaml.safe_load(open(T.A.RAIZ / "config" / "fluxo.yaml", encoding="utf-8"))["rotinas"]["texto_e4"]
    assert rot["estagio"] == "E4" and rot["ativa"] is False and "parada de obras" in rot["bloqueio"]


# ── PostgreSQL ───────────────────────────────────────────────────────────────────────────────────────────────
@precisa_pg
def test_e4_grava_transformacao_versao_e_lateral_e_e_idempotente(pg, tmp_path):
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada"])
    import pymupdf
    with pymupdf.open(pdf) as d:
        d.set_metadata({"author": "Fulano Inventado", "creator": "Microsoft Word"})
        d.saveIncr()
    r, ok, _, _ = rodar_e4(nome, tmp_path, pdf)
    assert ok, r.efeito["conferencia"]
    assert r.efeito["escaneadas"] == [2] and r.efeito["perfil"] == T.MISTA
    lat = json.loads(next((tmp_path / "texto" / "270006_000236_2026").glob("*.e4.json")).read_text(encoding="utf-8"))
    assert [o[1] for o in lat["origem"]] == ["autor"] and "Fulano" not in json.dumps(lat["origem"])      # quem fez o arquivo, só em código
    tipos = [e["tipo"] for e in r.eventos]
    assert tipos == ["texto_novo", "pagina_escaneada"]                   # E8 e E5; não vai ao E7 antes do OCR
    r2, ok2, _, _ = rodar_e4(nome, tmp_path, pdf, ficha=2)
    assert ok2
    assert con.execute("SELECT count(*) FROM transformacao WHERE tipo = 'texto_nativo'").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM versoes WHERE hash_de = 'texto' AND origem = 'sei:e4'").fetchone()[0] == 1


@precisa_pg
def test_leitura_antiga_com_simbolo_invisivel_e_refeita(pg, tmp_path, monkeypatch):
    """24/12/2026: a leitura anterior a 23/12 guardava o símbolo invisível; reaproveitada, reprovava na conferência."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    ex = T.extrair(pdf)
    velha = {**ex, "paginas": [{**p, "texto": "\x02 " + p["texto"]} for p in ex["paginas"]]}
    velha["texto_sha"] = T.sha256_texto(T.texto_composto(velha))
    assert not any(T.a_reler(p["texto"]) for p in velha["paginas"])
    monkeypatch.setattr(T, "extracao_feita", lambda *a, **k: velha)
    r, ok, _, _ = rodar_e4(nome, tmp_path, pdf)
    assert ok, r.efeito["conferencia"]
    assert r.efeito["texto_sha"] == ex["texto_sha"]


@precisa_pg
def test_texto_cortado_no_teto_antigo_e_refeito(pg, tmp_path):
    """26/12/2026: a planilha cortada em 60 mil letras era «já feita» nesta VERSAO, e reler devolvia o mesmo corte; a releitura
    tem de virar a transformação que a perícia usa (a mais recente)."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "002.pdf", ["nativa"])
    r, ok, pl, _ = rodar_e4(nome, tmp_path, pdf)
    certo = r.efeito["texto_sha"]
    lat = next((tmp_path / "texto" / "270006_000236_2026").glob("*.e4.json"))
    ex = T.extrair(pdf)
    curta = {**ex, "paginas": [{**ex["paginas"][0], "texto": "a" * 60_000}]}
    assert T.cortado_no_teto_antigo(curta) and not T.cortado_no_teto_antigo(ex)
    d = {**json.loads(lat.read_text(encoding="utf-8")), "paginas": curta["paginas"]}
    lat_sha = T.gravar_lateral(lat, d)
    con.execute("UPDATE transformacao SET saida_sha = 'cortado', parametros = parametros || jsonb_build_object('lateral_sha', %s::text)", (lat_sha,))
    r, ok, _, _ = rodar_e4(nome, tmp_path, pdf)
    assert ok and r.efeito["texto_sha"] == certo
    assert con.execute("SELECT saida_sha FROM transformacao WHERE tipo = %s ORDER BY id DESC LIMIT 1",
                       (T.TIPO_TRANSFORMACAO,)).fetchone()[0] == certo


@precisa_pg
def test_so_nativo_vai_direto_ao_e7(pg, tmp_path):
    _, nome = pg
    r, ok, _, _ = rodar_e4(nome, tmp_path, pdf_de(tmp_path / "002.pdf", ["nativa"]))
    assert ok and [e["tipo"] for e in r.eventos] == ["texto_novo", "sem_ocr"]


@precisa_pg
def test_so_escaneado_nao_grava_versao_de_texto_vazia(pg, tmp_path):
    con, nome = pg
    r, ok, _, _ = rodar_e4(nome, tmp_path, pdf_de(tmp_path / "003.pdf", ["escaneada"]))
    assert ok and not r.efeito["versao_texto"] and [e["tipo"] for e in r.eventos] == ["pagina_escaneada"]
    assert con.execute("SELECT count(*) FROM versoes").fetchone()[0] == 0


@precisa_pg
def test_efeito_pega_lateral_adulterado(pg, tmp_path):
    _, nome = pg
    r, ok, pl, c = rodar_e4(nome, tmp_path, pdf_de(tmp_path / "004.pdf", ["nativa"]))
    lat = tmp_path / "texto" / "270006_000236_2026"
    arq = next(lat.glob("*.e4.json"))
    d = json.loads(arq.read_text(encoding="utf-8"))
    d["paginas"][0]["texto"] = "outro texto"
    arq.write_text(json.dumps(d), encoding="utf-8")
    assert ok and not T._efeito(pl, c, r)


@precisa_pg
def test_binario_achado_pela_aquisicao_do_e3_e_sha_conferido(pg, tmp_path):
    con, nome = pg
    out = tmp_path / "integra_x"
    out.mkdir()
    pdf = pdf_de(out / "000.pdf", ["nativa"])
    (out / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "arquivo": "000.pdf",
                                                             "titulo": "Despacho 90000000"}]}))
    sha = T.sha256_arquivo(pdf)
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('e3:t', 'sei:e3', %s)",
                (json.dumps({"outdir": str(out)}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                "(%s, 'sei:90000000', %s, 0, 'sei:e3', 'x', 'binario', 'e3:t')", (PROC, sha))
    assert T.localizar_binario(con, PROC, "sei:90000000", sha) == pdf
    jobs = T.jobs_da_aquisicao(con, "e3:t")
    assert [j["chave"] for j in jobs] == [T.chave_job("texto", PROC, "sei:90000000", sha)]
    pdf.write_bytes(pdf.read_bytes() + b"%lixo")                        # outro arquivo no lugar
    with pytest.raises(ErroPermanente, match="não é a versão"):
        T.localizar_binario(con, PROC, "sei:90000000", sha)


@precisa_pg
def test_recaptura_sem_mudanca_cobre_o_texto_que_a_anterior_ficou_devendo(pg):
    """22/12/2026: a 1ª captura gravou as versões e morreu sem evento; a 2ª, «nada mudou», expandia para 0 job."""
    con, _ = pg
    for aq in ("e3:a", "e3:b"):
        con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES (%s, 'sei:e3', %s)", (aq, json.dumps({"processo": PROC})))
    for d, s in (("sei:1", "a1" * 32), ("sei:2", "b2" * 32)):
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                    "(%s, %s, %s, 0, 'sei:e3', 'x', 'binario', 'e3:a')", (PROC, d, s))
    assert [j["payload"]["doc_id"] for j in T.jobs_da_aquisicao(con, "e3:b")] == ["sei:1", "sei:2"]


@precisa_pg
def test_orfao_de_texto_e_recolhido_uma_vez_e_quem_esta_a_caminho_nao(pg, esquema_tmp):  # noqa: F811
    """23/12/2026: 135.209 documentos de 1.357 processos capturados e sem nenhum trabalho que os fosse ler."""
    from compliance_agent.fluxo import fila
    con, _ = pg
    outro = "270006/000999/2026"
    for p, aq in ((PROC, "e3:a"), (outro, "e3:o")):
        con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES (%s, 'sei:e3', %s)", (aq, json.dumps({"processo": p})))
        for d, s in (("sei:1", "a1" * 32), ("sei:2", "b2" * 32)):
            con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                        "(%s, %s, %s, 0, 'sei:e3', 'x', 'binario', %s)", (p, d, s, aq))
    assert T.deve_texto(con, PROC) and not T.deve_texto(con, "000000/000000/2000")
    cf = fila.conectar(DSN, esquema_tmp)
    assert {(p, n) for p, _, n in T.orfaos(con, cf)} == {(PROC, 2), (outro, 2)}
    fila.enfileirar(cf, "capturar", f"capturar:{outro}", {"processo": outro})              # captura aberta: ela mesma avisará
    fila.enfileirar(cf, "texto", T.chave_job("texto", PROC, "sei:1", "a1" * 32), {"processo": PROC})
    assert T.recolher_orfaos(con, cf) == {"processos": 1, "documentos": 1, "ocr": 0, "brancas_antigas": 0}
    assert cf.execute("SELECT fonte, tipo, chave, detalhe->>'aquisicao_id' FROM eventos").fetchall() == [
        ("capturar", "versao_nova", PROC, "e3:a")]
    cf.close()


@precisa_pg
def test_orfao_do_ocr_volta_a_conferencia_e_o_que_esta_em_dia_nao(pg, esquema_tmp):  # noqa: F811
    """23/12/2026: 626 leituras de OCR gravadas sem o aviso; cada uma barrava a perícia do processo inteiro."""
    from compliance_agent.fluxo import fila
    con, _ = pg

    def grava(doc, sha, tipo, saida, paginas=None):
        con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, parametros) VALUES "
                    "(%s, %s, %s, %s, %s, %s)", (PROC, doc, tipo, sha, saida,
                                                   json.dumps({"perfil": "mista", "paginas": paginas or []})))
    for n, doc in enumerate(("sei:1", "sei:2", "sei:3", "sei:4")):
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                    "(%s, %s, %s, 0, 'sei:e3', 'x', 'binario')", (PROC, doc, f"{n}a" * 32))
    grava("sei:1", "0a" * 32, "texto_nativo", "s1", [[1, "nativa"], [2, "escaneada"]])                  # falta o OCR
    grava("sei:2", "1a" * 32, "texto_nativo", "s2", [[1, "nativa"], [2, "branca"]])                     # não precisa de OCR
    grava("sei:3", "2a" * 32, "ocr", "s3")                                                               # falta a conferência
    grava("sei:4", "9f" * 32, "ocr", "s4")                                                               # versão superada
    cf = fila.conectar(DSN, esquema_tmp)
    assert {(f, t, k) for f, t, k, _ in T.orfaos_ocr(con, cf)} == {("texto", "pagina_escaneada", f"{PROC}|sei:1"),
                                                                 ("ocr", "numero_ia", f"{PROC}|sei:3")}
    fila.enfileirar(cf, "confirmar_ocr", T.chave_job("confirmar_ocr", PROC, "sei:3", "2a" * 32), {"processo": PROC})
    assert [k for _, _, k, _ in T.orfaos_ocr(con, cf)] == [f"{PROC}|sei:1"]
    cf.close()


@precisa_pg
def test_pagina_em_branco_de_versao_antiga_volta_ao_e4_e_a_nova_nao(pg, esquema_tmp):  # noqa: F811
    """24/12/2026: 3.437 «brancas» sem teste de tinta barravam ~1.100 processos e ninguém as relia."""
    from compliance_agent.fluxo import fila
    con, _ = pg
    cf = fila.conectar(DSN, esquema_tmp)
    for n, (doc, versoes) in enumerate({"sei:1": ["e4-2"], "sei:2": ["e4-3"], "sei:3": ["e4-1", "e4-3"]}.items()):
        sha = f"{n}b" * 32
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                    "(%s, %s, %s, 0, 'sei:e3', 'x', 'binario')", (PROC, doc, sha))
        for v in versoes:
            con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, parametros, versao_estagio) "
                        "VALUES (%s, %s, 'texto_nativo', %s, 'vazio', %s, %s)",
                        (PROC, doc, sha, json.dumps({"perfil": "branca", "versao": v}), v))
        fila.enfileirar(cf, "texto", T.chave_job("texto", PROC, doc, sha), {"processo": PROC})
    cf.execute("UPDATE jobs SET estado = 'feito', concluido_em = now()")
    assert T.brancas_antigas(con) == [T.chave_job("texto", PROC, "sei:1", "0b" * 32)]
    assert T.recolher_orfaos(con, cf)["brancas_antigas"] == 1
    assert cf.execute("SELECT count(*) FROM jobs WHERE estado = 'fila'").fetchone()[0] == 1
    cf.close()


@precisa_pg
def test_manifesto_antigo_no_no_nao_impede_trazer_a_captura_nova(pg, tmp_path, monkeypatch):
    """27/11/2026: 46 jobs do E4 em quarentena. A VM-1 tinha o manifesto de uma captura ANTERIOR (PDFs já no frio);
    como o manifesto existia, a captura nova da VM-2 nunca era trazida. O que decide é a versão estar no disco."""
    con, nome = pg
    out = tmp_path / "integra_y"
    out.mkdir()
    (out / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "arquivo": "000.pdf", "titulo": "Despacho 90000001"}]}))
    canonico = pdf_de(tmp_path / "canon.pdf", ["nativa"])
    sha = T.sha256_arquivo(canonico)
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('e3:y', 'sei:e3', %s)", (json.dumps({"outdir": str(out)}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                "(%s, 'sei:90000001', %s, 0, 'sei:e3', 'x', 'binario', 'e3:y')", (PROC, sha))
    (out / "000.pdf").write_bytes(b"%PDF outro documento, desta maquina")
    trazidas = []

    def trazer(d, *_):                                                  # a cópia canônica (VM-2) tem o PDF
        trazidas.append(d)
        d.mkdir()
        (d / "manifest.json").write_bytes((out / "manifest.json").read_bytes())
        (d / "000.pdf").write_bytes(canonico.read_bytes())
        return True
    monkeypatch.setattr(T, "trazer_captura", trazer)
    fora = tmp_path / f"integra_y{T.DE_OUTRO_NO}espelho"
    assert T.localizar_binario(con, PROC, "sei:90000001", sha) == fora / "000.pdf"
    assert trazidas == [fora]                                           # uma vez só
    assert T.localizar_binario(con, PROC, "sei:90000001", sha) == fora / "000.pdf" and len(trazidas) == 1
    assert b"desta maquina" in (out / "000.pdf").read_bytes(), "o 000.pdf daqui é outro documento e não é sobrescrito"


@precisa_pg
def test_pdf_no_pacote_conhecido_vem_sem_viagem_de_rede(pg, tmp_path, monkeypatch):
    """29/12/2026: com o manifesto já aqui, cada documento guardado ainda chamava o nó que capturou (17% do tempo do E4)."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    con, _ = pg
    out, fora = tmp_path / "integra_z", tmp_path / f"integra_z{T.DE_OUTRO_NO}espelho"
    fora.mkdir()
    (fora / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "arquivo": "000.pdf", "titulo": "Despacho 90000009"}]}))
    frio = pdf_de(tmp_path / "frio.pdf", ["nativa"])
    sha = T.sha256_arquivo(frio)
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('e3:z', 'sei:e3', %s)", (json.dumps({"outdir": str(out)}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                "(%s, 'sei:90000009', %s, 0, 'sei:e3', 'x', 'binario', 'e3:z')", (PROC, sha))
    monkeypatch.setattr(T, "trazer_captura", lambda *a, **k: pytest.fail("foi à rede"))
    monkeypatch.setattr(BO, "da_nuvem", lambda p, s, obter=None: frio if Path(p) == fora / "000.pdf" else None)
    assert T.localizar_binario(con, PROC, "sei:90000009", sha) == frio


@precisa_pg
def test_captura_feita_aqui_e_ja_guardada_tambem_vem_sem_viagem_de_rede(pg, tmp_path, monkeypatch):
    """01/01/2027: o atalho de 29/12 só olhava o manifesto trazido de outro nó. A captura DESTE nó, com o PDF já guardado, pedia
    cada documento à VM-2, que nunca o tem (23% do tempo do E4 no it-campo)."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    con, _ = pg
    out = tmp_path / "integra_w"
    out.mkdir()
    (out / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "arquivo": "000.pdf", "titulo": "Despacho 90000010"}]}))
    frio = pdf_de(tmp_path / "frio.pdf", ["nativa"])
    sha = T.sha256_arquivo(frio)
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('e3:w', 'sei:e3', %s)", (json.dumps({"outdir": str(out)}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                "(%s, 'sei:90000010', %s, 0, 'sei:e3', 'x', 'binario', 'e3:w')", (PROC, sha))
    monkeypatch.setattr(T, "trazer_captura", lambda *a, **k: pytest.fail("foi à rede"))
    monkeypatch.setattr(BO, "da_nuvem", lambda p, s, obter=None: frio if Path(p) == out / "000.pdf" else None)
    assert T.localizar_binario(con, PROC, "sei:90000010", sha) == frio


@precisa_pg
def test_arquivado_pelo_sha_vem_antes_do_nome_e_da_rede(pg, tmp_path, monkeypatch):
    """01/01/2027: o registro do arquivamento diz, pelo sha256, onde o PDF está guardado. Era a última pergunta: antes dela iam o nome
    (de outra captura) e duas máquinas pela rede, 4,6 s por documento e dois terços do tempo de achar o PDF."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    con, _ = pg
    out = tmp_path / "integra_v"
    out.mkdir()
    (out / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "arquivo": "000.pdf", "titulo": "Despacho 90000011"}]}))
    frio = pdf_de(tmp_path / "frio.pdf", ["nativa"])
    sha = T.sha256_arquivo(frio)
    con.execute("INSERT INTO aquisicao(id, fonte, no, detalhe) VALUES ('e3:v', 'sei:e3', 'vm3', %s)", (json.dumps({"outdir": str(out)}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                "(%s, 'sei:90000011', %s, 0, 'sei:e3', 'x', 'binario', 'e3:v')", (PROC, sha))
    con.execute("INSERT INTO arquivamento(processo, doc_id, sha256, md5, bytes, destino, chave, origem, apagado, job_chave, ficha) VALUES "
                "(%s, 'sei:90000011', %s, 'm', 1, 'porta_unica', 'k', '/outra/maquina/007.pdf', true, 'j', 1)", (PROC, sha))
    pedidos = []
    monkeypatch.setattr(T, "trazer_captura", lambda *a, **k: pytest.fail("foi à rede"))
    monkeypatch.setattr(BO, "da_nuvem", lambda p, s, obter=None: pedidos.append(str(p)) or (frio if "007" in str(p) else None))
    assert T.localizar_binario(con, PROC, "sei:90000011", sha) == frio
    assert pedidos == ["/outra/maquina/007.pdf"]
    # sem registro de arquivamento, o caminho que o índice por sha guardou (de qualquer máquina) também vem antes da rede
    con.execute("DELETE FROM arquivamento")
    con.execute("DELETE FROM binario_onde")
    BO.registrar(con, sha, "vm3", "/de/vm3/007.pdf", "nuvem", 1)
    assert T.localizar_binario(con, PROC, "sei:90000011", sha) == frio and pedidos[1:] == ["/de/vm3/007.pdf"]


def test_captura_ausente_no_no_e_trazida_da_vm2(tmp_path, monkeypatch):
    """26/11/2026: o E4 tem a VM-1 de volta e o E5 prefere o it-campo, mas a captura canônica mora na VM-2; fora dela a
    pasta faltava («manifest.json ausente»). Pasta ausente no nó ⇒ traz da VM-2 (rsync --checksum) e segue; o sha256
    da versão continua conferido depois."""
    from compliance_agent.aplicacao.estagios import texto as T
    out = tmp_path / "data" / "sei_cache" / "integra_9_9_2026"
    chamados = []

    def rodar(argv, **k):
        chamados.append(argv)
        out.mkdir(parents=True, exist_ok=True)
        (out / "manifest.json").write_text('{"docs": []}')
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    monkeypatch.setattr(T.subprocess, "run", rodar)
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    assert T.trazer_captura(out) is True
    assert chamados[0][0] == "rsync" and chamados[0][-2] == "vm2-ts:JFN-worker/data/sei_cache/integra_9_9_2026/"
    monkeypatch.delenv("JFN_E3_ESPELHO")
    assert T.trazer_captura(tmp_path / "outra") is False               # sem destino canônico: não tenta


def test_estagio_de_baixo_passa_na_frente_do_texto():
    """26/11/2026: o E6 (confirmar_ocr) tinha a prioridade do E4 (60) e, com 1.448 textos mais antigos na fila da VM-2,
    ficava parado horas. Num fluxo, o estágio de baixo termina o que está em curso antes de o de cima puxar mais."""
    from compliance_agent.aplicacao.estagios import estagio_de
    p = {t: estagio_de(t).prioridade for t in ("texto", "ocr", "confirmar_ocr")}
    assert p["confirmar_ocr"] < p["texto"] and p["ocr"] < p["texto"], p


def test_lateral_fora_da_vm2_e_espelhado_e_o_que_falta_e_trazido(tmp_path, monkeypatch):
    """26/11/2026: o E5 rodava no it-campo e gravava o lateral do OCR lá; o E6 na VM-2 caía em quarentena «sem lateral
    do E5». O lateral gravado fora da VM-2 é espelhado nela; o que falta no nó é trazido dela."""
    from compliance_agent.aplicacao.estagios import texto as T
    monkeypatch.setenv(T.ENV_RAIZ_TEXTO, str(tmp_path / "sei_texto"))
    monkeypatch.setenv("JFN_TEXTO_ESPELHO", "vm2-ts:JFN-worker/data/sei_texto")
    chamados = []

    def rodar(argv, **k):
        chamados.append(argv)
        if argv[0] == "rsync" and argv[-1].endswith(".json") and not argv[-1].startswith("vm2-ts:"):
            Path(argv[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(argv[-1]).write_text('{"ok": 1}')
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    monkeypatch.setattr(T.subprocess, "run", rodar)
    p = T.caminho_lateral("1/2/2026", "sei:9", "a" * 64, "e5")
    monkeypatch.setenv("JFN_NO", "itcampo")
    T.gravar_lateral(p, {"x": 1})
    assert chamados[-1][0] == "rsync" and chamados[-1][-1].startswith("vm2-ts:JFN-worker/data/sei_texto/")
    chamados.clear()
    monkeypatch.setenv("JFN_NO", "vm2")
    T.gravar_lateral(p, {"x": 2})
    assert chamados == []                                            # na própria VM-2: nada a espelhar
    falta = T.caminho_lateral("1/2/2026", "sei:10", "b" * 64, "e5")
    assert T.ler_lateral(falta) is None                               # na VM-2 não há de onde trazer
    monkeypatch.setenv("JFN_NO", "itcampo")
    assert T.ler_lateral(falta)[0] == {"ok": 1}                       # fora dela: trazido da VM-2


def test_confirmar_ocr_pede_cpu_pesado():
    """26/11/2026: o E6 rasteriza páginas (código de barras, leitura independente) e chegava a 850 MB com teto de 1 GB
    do cpu_leve — encostado no próprio teto, a pressão de memória fazia o governador matá-lo (5 mortes em 2 h)."""
    from compliance_agent.aplicacao.estagios import estagio_de
    from compliance_agent.fluxo import supervisor as S
    rec = estagio_de("confirmar_ocr").recursos
    assert "cpu_pesado" in rec and S.limites_do_job(rec)[0] == "3G"    # + fonte_coleta (presença do SIAFE, 26/11)


def test_lateral_local_resolve_o_caminho_gravado_por_outro_no(tmp_path, monkeypatch):
    """4/12/2026: o E5 no it-campo grava `/home/iterj/.../sei_texto/<pasta>/<arq>`; na VM-1/VM-2 o mesmo lateral está
    sob a raiz local — 267 processos parados em «lateral ausente» com o arquivo no lugar."""
    monkeypatch.setenv(T.ENV_RAIZ_TEXTO, str(tmp_path / "texto"))
    alvo = tmp_path / "texto" / "integra_1_2_2026" / "sei_9.abcd.e5.json"
    alvo.parent.mkdir(parents=True)
    alvo.write_text("{}")
    assert T.lateral_local("/home/iterj/JFN-worker/data/sei_texto/integra_1_2_2026/sei_9.abcd.e5.json") == alvo
    assert T.lateral_local(str(alvo)) == alvo                                     # absoluto que existe aqui: ele mesmo
    assert T.lateral_local("data/sei_texto/x/y.json") == T.A.RAIZ / "data/sei_texto/x/y.json"   # E4: relativo ao repo
    assert T.lateral_local(None) is None and T.lateral_local("") is None


def test_pagina_de_texto_vetorial_vai_ao_ocr_e_a_vazia_segue_branca(tmp_path):
    """4/12/2026: NE/NF/ficha do SIGA impressas com o texto em curvas (0 caractere, 0 fonte) eram «branca» e ninguém as
    lia — 1.535 documentos em 371 processos. Controle positivo (vetorial → escaneada) e negativo (vazia → branca)."""
    ex = T.extrair(pdf_de(tmp_path / "v.pdf", ["vetorial", "branca", "nativa"]))
    assert [p["perfil"] for p in ex["paginas"]] == [T.ESCANEADA, T.BRANCA, T.NATIVA]
    assert ex["escaneadas"] == [1] and ex["paginas"][0]["tracos"] >= T.MIN_TRACOS_VETOR
    assert ex["paginas"][1]["tracos"] == 0 and ex["paginas"][2]["tracos"] == 0       # nativa: nem conta (custo)
    assert T.perfil_pagina("", 0.0, T.MIN_TRACOS_VETOR - 1) == T.BRANCA              # moldura/linha solta: não


def test_nome_renumerado_vai_ao_indice_por_sha_antes_de_desistir(tmp_path, monkeypatch):
    """21/12/2026: 144.pdf virou 149.pdf quando a árvore ganhou documentos; 505 jobs presos com o índice sabendo o lugar."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    trocado, certo = tmp_path / "144.pdf", tmp_path / "149.pdf"
    trocado.write_bytes(b"outro documento")
    certo.write_bytes(b"o documento da versao")
    sha = T.sha256_arquivo(certo)
    monkeypatch.setattr(BO, "da_nuvem", lambda *a, **k: None)
    monkeypatch.setattr(BO, "buscar", lambda con, s, raiz: certo if s == sha else None)
    assert T.localizar_binario(None, PROC, "sei:1", sha, str(trocado)) == certo
    monkeypatch.setattr(BO, "do_arquivo", lambda *a: None)
    monkeypatch.setattr(BO, "buscar", lambda *a: None)                  # controle: ninguém tem ⇒ segue permanente
    with pytest.raises(ErroPermanente, match="não é a versão"):
        T.localizar_binario(None, PROC, "sei:1", sha, str(trocado))


@precisa_pg
def test_mesmo_pdf_arquivado_por_outro_processo_e_achado(pg, tmp_path, monkeypatch):
    """21/12/2026: PDF idêntico em dois processos; o irmão arquivou e apagou, e este dizia «não está no disco»."""
    from compliance_agent import armazenamento as AR
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    con, _ = pg
    frio = tmp_path / "frio.pdf"
    frio.write_bytes(b"%PDF igual nos dois")
    sha = T.sha256_arquivo(frio)
    con.execute("INSERT INTO arquivamento(processo, doc_id, sha256, md5, bytes, destino, chave, origem, apagado, job_chave, ficha) "
                "VALUES ('outro', 'sei:9', %s, 'm', 1, 'porta_unica', 'k', '/no/integra_x/014.pdf', true, 'j', 1)", (sha,))
    monkeypatch.setattr(AR, "obter", lambda c: frio if str(c) == "/no/integra_x/014.pdf" else 1 / 0)
    assert BO.do_arquivo(con, sha) == frio
    assert BO.do_arquivo(con, "0" * 64) is None
    frio.write_bytes(b"outro conteudo")
    assert BO.do_arquivo(con, sha) is None                       # só vale com o sha da versão


def test_pagina_sem_texto_com_tinta_vai_ao_ocr_e_so_a_vazia_de_verdade_e_branca(tmp_path):
    """23/12/2026: 145 de 160 documentos «em branco» tinham conteúdo (cronograma, relatório fotográfico, proposta)."""
    ex = T.extrair(pdf_de(tmp_path / "t.pdf", ["tiras", "foto_pequena", "branca", "nativa"]))
    assert [p["perfil"] for p in ex["paginas"]] == ["escaneada", "escaneada", "branca", "nativa"]
    assert ex["escaneadas"] == [1, 2] and ex["paginas"][0]["imagem"] >= T.FRACAO_IMAGEM > ex["paginas"][1]["imagem"]


RODAPE = "Proposta X - RETIFICADA (124365940)         SEI SEI-080002/031709/2025 / pg. 2191"


def test_rodape_do_sei_sobre_folha_digitalizada_nao_e_o_texto_dela(tmp_path):
    """26/12/2026: contrato, proposta e nota fiscal juntados de outro processo só tinham «lido» o rodapé do SEI."""
    ex = T.extrair(pdf_de(tmp_path / "r.pdf", [("escaneada", RODAPE), ("vetorial", ""), "nativa", "branca"]))
    assert ex["escaneadas"] == [1, 2]
    f = 1.0
    assert T.perfil_pagina(RODAPE, f) == T.perfil_pagina("Docusign Envelope ID: 4EBAD01B-3D8A-49D7-ADC0-766BC487F744", 0.6) == T.ESCANEADA
    assert T.perfil_pagina("05/11/26, 15:32\nNFS-e - Nota Fiscal\nhttps://spe.itaguai.rj.gov.br/nfse.aspx\n1/1", 0.85) == T.ESCANEADA
    assert T.perfil_pagina(RODAPE, 0.0, T.MIN_TRACOS_VETOR) == T.ESCANEADA                  # mapa de preços em curvas
    assert T.perfil_pagina(RODAPE, 0.1, 0) == T.NATIVA                                       # folha vazia com rodapé
    # atesto digitado por cima da nota digitalizada: o atesto não é a nota
    assert T.perfil_pagina("Atesto que os serviços foram prestados a contento.", 0.92) == T.ESCANEADA
    assert T.perfil_pagina("Atesto que os serviços foram prestados a contento.", 0.5) == T.NATIVA
    assert T.perfil_pagina("Despacho que cita o Processo SEI SEI-080002/031709/2025 e autoriza o pagamento.", 0.5) == T.NATIVA
    assert T.perfil_pagina(NATIVO * 3 + "\n" + RODAPE, 1.0) == T.NATIVA                        # digitalização que já veio com o texto


@precisa_pg
def test_texto_refeito_em_outra_maquina_atualiza_o_sha_do_lateral(pg, tmp_path):  # noqa: F811
    """23/12/2026: o lateral guarda o caminho do PDF; refeito em outro nó, o sha mudava e o do PG ficava o antigo."""
    con, _ = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    sha, ex, lat = T.sha256_arquivo(pdf), T.extrair(pdf), tmp_path / "x.e4.json"
    for no in ("/vm2/001.pdf", "/itcampo/001.pdf"):
        s = T.gravar_lateral(lat, {"versao": T.VERSAO, "entrada_sha": sha, "arquivo": no, **ex})
        ef = T.registrar(con, PROC, "sei:77", sha, ex, lat, s, ctx("texto", "sei:77", sha)) | {"arquivo": str(pdf)}
        assert T.conferir(con, ef)["ok"], no
    assert con.execute("SELECT count(*) FROM transformacao WHERE doc_id = 'sei:77'").fetchone()[0] == 1


@precisa_pg
def test_pdf_deslocado_pela_recaptura_e_achado_em_retomada(pg, tmp_path, monkeypatch):
    """23/12/2026: a árvore ganhou documento, 000.pdf virou de OUTRO e o PDF desta versão foi para `_retomada/<id>.pdf`:
    79 textos de um processo diziam «não está no disco»."""
    con, nome = pg
    monkeypatch.delenv("JFN_E3_ESPELHO", raising=False)
    out = tmp_path / "integra_r"
    (out / "_retomada").mkdir(parents=True)
    pdf_de(out / "000.pdf", ["outro"])
    (out / "manifest.json").write_text(json.dumps({"docs": [{"i": 0, "arquivo": "000.pdf", "titulo": "Despacho 90000009"}]}))
    certo = pdf_de(out / "_retomada" / "777.pdf", ["nativa"])
    sha = T.sha256_arquivo(certo)
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('e3:r', 'sei:e3', %s)", (json.dumps({"outdir": str(out)}),))
    con.execute("ALTER TABLE versoes ADD COLUMN IF NOT EXISTS id_documento text")
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id, id_documento) "
                "VALUES (%s, 'sei:90000001', %s, 0, 'sei:e3', 'x', 'binario', 'e3:r', '777')", (PROC, sha))
    assert T.localizar_binario(con, PROC, "sei:90000001", sha) == certo
    certo.write_bytes(b"%PDF outro")                                    # conteúdo diferente nunca passa pelo certo
    with pytest.raises(RuntimeError, match="não está no disco"):
        T.localizar_binario(con, PROC, "sei:90000001", sha)


def test_copia_velha_do_lateral_e_trocada_pela_do_espelho_so_quando_confere(monkeypatch, tmp_path):
    """23/12/2026: 4 processos parados porque o it-campo lia a própria cópia velha do texto; o espelho tinha a certa."""
    import subprocess

    from compliance_agent.aplicacao.estagios import fatos as F
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setenv("JFN_TEXTO_ESPELHO", "no-falso:base")
    monkeypatch.setattr(T, "raiz_texto", lambda: tmp_path)
    p = tmp_path / "proc" / "doc.e4.json"
    p.parent.mkdir()
    certo = json.dumps({"paginas": [], "v": 2}).encode()
    p.write_text('{"v": 1}')
    espelho = {"corpo": b'{"v": 3}'}

    def rsync(cmd, **k):
        Path(cmd[-1]).write_bytes(espelho["corpo"])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(T.subprocess, "run", rsync)
    monkeypatch.setattr(T, "texto_composto", lambda d: "texto certo")
    tr = {"saida_sha": T.sha256_texto("texto certo"),
          "parametros": {"lateral": str(p), "lateral_sha": T.sha256_bytes(certo)}}
    texto, motivo = F._texto_gravado(tr, "E4")               # o espelho também diverge: recusa e não toca na cópia
    assert texto is None and "não confere" in motivo and p.read_text() == '{"v": 1}'
    espelho["corpo"] = certo
    assert F._texto_gravado(tr, "E4") == ("texto certo", "")
    assert p.read_bytes() == certo and [x.name for x in p.parent.iterdir()] == ["doc.e4.json"]
    monkeypatch.setenv("JFN_NO", T.NO_CANONICO)              # o nó do espelho não busca em si mesmo
    p.write_text('{"v": 1}')
    assert F._texto_gravado(tr, "E4")[0] is None


@pytest.mark.parametrize("origem,ok", [(None, True), ("sei:e5", True), ("sei:e4", False)])
def test_folha_em_branco_ja_conferida_pelo_ocr_nao_reprova_a_leitura(tmp_path, monkeypatch, origem, ok):
    """26/12/2026: 10 textos reprovados 15 vezes cada um: a versão vazia que existia era do OCR, não deste estágio."""
    pdf = pdf_de(tmp_path / "001.pdf", ["escaneada"])
    ex, sha, lat = T.extrair(pdf), T.sha256_arquivo(pdf), tmp_path / "x.e4.json"
    assert ex["chars"] == 0
    lat_sha = T.gravar_lateral(lat, {"versao": T.VERSAO, "entrada_sha": sha, **ex})
    monkeypatch.setattr(T, "lateral_local", lambda p: Path(p))
    monkeypatch.setattr(T, "transformacao_de", lambda *a, **k: {"saida_sha": ex["texto_sha"], "parametros": {
        "lateral_sha": lat_sha, "paginas": [[p["pagina"], p["perfil"], p["chars"]] for p in ex["paginas"]]}})
    con = type("Con", (), {"execute": lambda s, sql, par: type("R", (), {"fetchone": lambda _: origem and (origem,)})()})()
    c = T.conferir(con, {"processo": "1/2/2026", "doc_id": "sei:1", "entrada_sha": sha, "texto_sha": ex["texto_sha"],
                         "lateral": str(lat), "arquivo": str(pdf), "versao_texto": False})
    assert c["ok"] is ok, c


@pytest.mark.parametrize("titulo,prova", [
    ("Contrato 012/2024 (90000001)", True), ("Anexo 2º Termo Aditivo (90000002)", True), ("Termo Aditivo de Contrato 3 (1)", True),
    ("Atestado de Realização de Serviços 90000003", True), ("Anexo 7ª Medição (1)", True), ("Planilha de Medição (1)", True),
    ("Nota Fiscal - NF 123 (1)", True), ("Anexo NFe 55 (1)", True), ("Nota de Empenho Original - NE 2024NE00012 (1)", True),
    ("Nota de Liquidação - NL 2024NL00012 (1)", True), ("Ordem Bancária - OB 2024OB00012 (1)", True), ("Parecer 12 (1)", True),
    ("Termo de Referência de Material/Serviço 1", True), ("Relatório de Fiscalização 90000004", True),
    ("Despacho de Encaminhamento de Processo 1", False), ("Minuta de Contrato (1)", False), ("Contrato Social (1)", False),
    ("Atestado de Capacidade Técnica (1)", False), ("Atestado de Regularidade da Liquidação da Despesa (1)", False),
    ("Certidão Negativa (1)", False), ("Termo de Cancelamento de Documento 1", False), ("Anexo (1)", False), ("", False), (None, False)])
def test_titulo_que_prova_a_despesa(titulo, prova):
    assert T.peca_de_prova(titulo) is prova


@pytest.mark.parametrize("titulo,burocratica", [
    ("Despacho de Encaminhamento de Processo 90000001", True), ("E-mail (1)", True), ("Certidão da União (1)", True),
    ("Anexo CNDT 3 (1)", True), ("Certificado de Regularidade do FGTS – CRF (1)", True), ("Checklist 90000002", True),
    ("Recibo Eletrônico de Protocolo 90000003", True), ("Termo de Encerramento de Processo 1", True),
    ("Despacho de Encaminhamento de Fatura (1)", False), ("E-mail atesto da medição (1)", False),
    ("Despacho de Formalização de Liquidação de Despesa 1", False), ("Despacho 90000004", False), ("Anexo 3 OB 55 INSS (1)", False),
    ("Termo de Ajuste de Contas 7 (1)", False), ("Planilha Orçamentária Lote 2 Medição Agosto (1)", False),
    ("Ordem de Serviço Lote 1 (1)", False), ("Folha de Ponto (1)", False), ("Contrato 1/2024 (1)", False), ("Anexo (1)", False), (None, False)])
def test_titulo_burocratico_nao_alcanca_o_que_fala_de_despesa(titulo, burocratica):
    assert T.peca_burocratica(titulo) is burocratica
    assert T.marca_do_titulo(titulo).get("burocratica", False) is burocratica


@precisa_pg
def test_peca_de_prova_sai_marcada_da_expansao(pg):
    """26/12/2026: 680 mil textos na fila por chegada; o atesto e o contrato esperavam atrás de 157 mil despachos."""
    con, _ = pg
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('e3:p', 'sei:e3', %s)", (json.dumps({"processo": PROC}),))
    for d, s, t in (("sei:1", "a1" * 32, "Contrato 1/2024 (1)"), ("sei:2", "b2" * 32, "Despacho de Encaminhamento de Processo 2"), ("sei:3", "c3" * 32, None)):
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                    "(%s, %s, %s, 0, 'sei:e3', 'x', 'binario', 'e3:p')", (PROC, d, s))
        if t:
            con.execute("INSERT INTO documentos(processo, doc_id, titulo, visto_em) VALUES (%s, %s, %s, 'x')", (PROC, d, t))
    marcas = {j["payload"]["doc_id"]: {"prova", "burocratica"} & set(j["payload"]) for j in T.jobs_da_aquisicao(con, "e3:p")}
    assert marcas == {"sei:1": {"prova"}, "sei:2": {"burocratica"}, "sei:3": set()}


def test_contar_tracos_de_planta_pesada_nao_monta_os_desenhos(monkeypatch):
    """27/12/2026: seis plantas de 330001/000568/2025 morriam no teto de 1 GB só para saber se havia 20 traços."""
    fitz = pytest.importorskip("pymupdf")
    with fitz.open() as doc:
        leve, pesada = doc.new_page(), None
        for i in range(30):
            leve.draw_line((10, 10 + i), (200, 10 + i))
        assert T.contar_tracos(leve) == len(leve.get_drawings()) == 30
        monkeypatch.setattr(T, "TRACOS_DEMAIS", 20)
        pesada = doc[0]
        monkeypatch.setattr(type(pesada), "get_drawings", lambda *a, **k: pytest.fail("montou os desenhos"))
        assert T.contar_tracos(pesada) == 30


def test_zip_juntado_que_cita_o_menu_do_sei_e_documento(tmp_path, monkeypatch):
    """30/12/2026, 180001/002393/2026: o currículo de 260 folhas num ZIP foi descartado como «tela do SEI»."""
    import zipfile

    from compliance_agent.aplicacao.estagios import arvore as A
    monkeypatch.setattr(A, "RAIZ", tmp_path)
    arq = tmp_path / "013.html"
    with zipfile.ZipFile(arq, "w") as z:
        z.writestr("curriculo.txt", "Atividades: controle de processos; base de conhecimento; blocos de assinatura")
    ex = T.extrair(arq)
    assert ex["perfil"] != T.INVALIDA and "curriculo.txt" in ex["paginas"][0]["texto"]
    tela = tmp_path / "014.html"
    tela.write_text("<html><body>Controle de Processos<br>Iniciar Processo<br>Base de Conhecimento</body></html>")
    assert T.extrair(tela)["perfil"] == T.INVALIDA
