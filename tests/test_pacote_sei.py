"""Pacote ZIP do SEI lido peça por peça (23/12/2026: mais de 200 pacotes gravados como «página em branco»)."""
import io
import zipfile

import pytest

fitz = pytest.importorskip("pymupdf")

from compliance_agent.aplicacao.estagios import arvore as A, texto as T  # noqa: E402
from compliance_agent.sei import pacote as P  # noqa: E402


def _pdf(*textos, imagem=False) -> bytes:
    d = fitz.open()
    for t in textos:
        d.new_page().insert_text((50, 80), t)
    if imagem:
        px = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 500, 700), False)
        px.clear_with(120)
        pg = d.new_page()
        pg.insert_image(pg.rect, pixmap=px)
    return d.tobytes()


def _zip(membros: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, c in membros.items():
            z.writestr(n, c)
    return b.getvalue()


@pytest.fixture(autouse=True)
def _raiz(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "RAIZ", tmp_path)


def _grava(tmp_path, nome, corpo):
    p = tmp_path / nome
    p.write_bytes(corpo)
    return p


def test_pacote_vira_paginas_com_o_nome_de_cada_peca(tmp_path):
    corpo = _zip({"Contrato_020/": b"", "Contrato_020/1º Termo Aditivo.pdf": _pdf("Acréscimo de 25% ao Contrato 020/2022, R$ 1.234,56"),
                  "Contrato_020/medição.pdf": _pdf(imagem=True), "interno.zip": _zip({"nota.txt": "NF 991 valor 10,00"}),
                  "planta.dwg": b"\x00\x01", "__MACOSX/x.pdf": b"lixo", "ruim.pdf": b"nao e pdf"})
    for nome in ("178.html", "008.pdf"):
        ex = T.extrair(_grava(tmp_path, nome, corpo))
        t = "\n".join(p["texto"] for p in ex["paginas"])
        assert "=== Contrato_020/1º Termo Aditivo.pdf ===" in t and "R$ 1.234,56" in t and "NF 991 valor 10,00" in t
        assert "interno.zip › nota.txt" in t.replace("?", "›") and "lixo" not in t
        assert t.count("[não lido:") == 2                     # .dwg sem leitor e PDF que não abre: ditos, não calados
        assert ex["pacote"] and ex["perfil"] == T.MISTA and len(ex["escaneadas"]) == 1        # a página-imagem vai ao OCR
    pag = ex["escaneadas"][0]
    from compliance_agent.aplicacao.estagios import ocr as O
    assert O.hashes_imagem(tmp_path / "008.pdf", [pag])[pag]                                   # o OCR abre a MESMA página


def test_office_e_pdf_nao_sao_pacote(tmp_path):
    assert not P.eh_pacote(_grava(tmp_path, "a.pdf", _pdf("x")))
    assert not P.eh_pacote(_grava(tmp_path, "a.html", _zip({"[Content_Types].xml": "<x/>", "xl/a.xml": ""})))
    assert not P.eh_pacote(_grava(tmp_path, "b.html", b"PK\x03\x04 quebrado"))
    p = _grava(tmp_path, "c.pdf", _pdf("texto"))
    assert P.documento(p) == p


def test_peca_com_senha_e_teto_sao_declarados(tmp_path, monkeypatch):
    d = fitz.open(stream=_pdf("segredo"), filetype="pdf")
    fechado = d.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
    monkeypatch.setattr(P, "MAX_PECA", 100_000)
    ex = T.extrair(_grava(tmp_path, "p.html", _zip({"fechado.pdf": fechado, "grande.txt": "x" * 200_000})))
    t = "\n".join(p["texto"] for p in ex["paginas"])
    assert "protegido por senha" in t and "acima do teto de tamanho" in t and "segredo" not in t


def test_linha_longa_de_planilha_nao_e_partida(tmp_path):
    linha = " | ".join(f"item {i} R$ {i}.000,00" for i in range(120))
    ex = T.extrair(_grava(tmp_path, "l.html", _zip({"orc.csv": linha})))
    assert linha in "\n".join(p["texto"] for p in ex["paginas"])


def test_nome_com_acento_divergente_no_indice_nao_barra_a_peca(tmp_path):
    corpo = bytearray(_zip({"Certidao FGTS.pdf": _pdf("CRF valido ate 23/01/2024")}))
    corpo[corpo.index(b"Certidao")+7:corpo.index(b"Certidao")+8] = b"_"          # só no cabeçalho local, como nos autos
    ex = T.extrair(_grava(tmp_path, "c.html", bytes(corpo)))
    t = "\n".join(p["texto"] for p in ex["paginas"])
    assert "CRF valido ate 23/01/2024" in t and "[não lido" not in t


@pytest.mark.skipif(not __import__("shutil").which("bsdtar"), reason="bsdtar ausente")
def test_7z_e_aberto(tmp_path):
    import subprocess
    (tmp_path / "medicao.txt").write_text("BM 11 valor 48.072,00")
    (tmp_path / "notas.zip").write_bytes(_zip({"nf.txt": "NF 77 dentro do zip"}))
    subprocess.run(["bsdtar", "--format", "7zip", "-cf", str(tmp_path / "a.html"), "-C", str(tmp_path), "medicao.txt", "notas.zip"], check=True)
    ex = T.extrair(tmp_path / "a.html")
    t = "\n".join(p["texto"] for p in ex["paginas"])
    assert ex["pacote"] and "BM 11 valor 48.072,00" in t and "NF 77 dentro do zip" in t


def test_office_ilegivel_e_erro_visivel_e_nao_pagina_em_branco(tmp_path):
    with pytest.raises(T.ErroPermanente, match="sem texto legível"):
        T.extrair(_grava(tmp_path, "x.html", b"\xd0\xcf\x11\xe0" + b"\0" * 5000))


def test_office_grande_leva_a_folha_colada_ao_ocr_e_ignora_vinculo_ausente(tmp_path):
    import os

    import openpyxl
    px = fitz.Pixmap(fitz.csRGB, 700, 900, os.urandom(700 * 900 * 3), False)
    wb = openpyxl.Workbook()
    wb.active.append(["Boletim de medição 11", 48072.5])
    wb.save(tmp_path / "m.xlsx")
    corpo = (tmp_path / "m.xlsx").read_bytes()
    com = {}
    with zipfile.ZipFile(io.BytesIO(corpo)) as z:
        com = {n: z.read(n) for n in z.namelist()}
    com["xl/media/image1.png"] = px.tobytes("png")
    com["xl/media/logo.png"] = b"x" * 10
    com["xl/_rels/workbook.xml.rels"] = com["xl/_rels/workbook.xml.rels"].replace(
        b"</Relationships>", b'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
        b'externalLink" Target="externalLinks/externalLink1.xml"/></Relationships>')
    com["xl/workbook.xml"] = com["xl/workbook.xml"].replace(
        b"</sheets>", b'</sheets><externalReferences><externalReference xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
        b'2006/relationships" r:id="rId99"/></externalReferences>')
    ex = T.extrair(_grava(tmp_path, "210.html", _zip(com)))
    assert len(ex["escaneadas"]) == 1 and "Boletim de medição 11 | 48072.5" in "\n".join(p["texto"] for p in ex["paginas"])


def _folha_png():
    import os
    return fitz.Pixmap(fitz.csRGB, 700, 900, os.urandom(700 * 900 * 3), False).tobytes("png")


def test_planilha_estrita_word_so_com_folha_e_opendocument_nao_saem_em_branco(tmp_path):
    """23/12/2026: quatro arquivos do acervo abriam «sem erro» e vazios nos dois leitores."""
    import docx
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["Mapa de preços", "R$ 1.234,56"])
    wb.save(tmp_path / "m.xlsx")
    with zipfile.ZipFile(tmp_path / "m.xlsx") as z:
        estrita = _zip({n: z.read(n).replace(b"schemas.openxmlformats.org/spreadsheetml/2006/", b"purl.oclc.org/ooxml/spreadsheetml/")
                        .replace(b"schemas.openxmlformats.org/officeDocument/2006/", b"purl.oclc.org/ooxml/officeDocument/")
                        for n in z.namelist()})
    ex = T.extrair(_grava(tmp_path, "038.html", estrita))
    assert "Mapa de preços | R$ 1.234,56" in ex["paginas"][0]["texto"]

    (tmp_path / "f.png").write_bytes(_folha_png())
    d = docx.Document()
    d.add_picture(str(tmp_path / "f.png"))
    d.save(tmp_path / "w.docx")
    assert T.extrair(_grava(tmp_path, "595.html", (tmp_path / "w.docx").read_bytes()))["escaneadas"]

    ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
          ' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"')
    xml = (f"<office:document-content {ns}><office:body><text:p>Memória de cálculo</text:p><table:table><table:table-row>"
           "<table:table-cell><text:p>Servente</text:p></table:table-cell><table:table-cell><text:p>4.170,92</text:p>"
           "</table:table-cell></table:table-row></table:table></office:body></office:document-content>")
    ods = _zip({"mimetype": b"application/vnd.oasis.opendocument.spreadsheet", "content.xml": xml.encode()})
    ex = T.extrair(_grava(tmp_path, "031.html", ods))
    assert ex["perfil"] == "nativa" and "Memória de cálculo\nServente | 4.170,92" in ex["paginas"][0]["texto"]


def _wmf(larg: int, alt: int) -> bytes:
    """Metarquivo do Windows só com um bitmap dentro, como o Word grava a captura de tela colada."""
    import struct

    from PIL import Image
    f = io.BytesIO()
    Image.new("RGB", (larg, alt), (200, 30, 30)).save(f, "BMP")
    dib = f.getvalue()[14:]
    rec = struct.pack("<IH", 13 + len(dib) // 2, 0x0B41) + b"\0" * 20 + dib
    return struct.pack("<HHHIHIH", 1, 9, 0x300, 0, 0, 0, 0) + rec + struct.pack("<IH", 3, 0)


def test_word_so_com_captura_de_tela_em_wmf_vai_ao_ocr(tmp_path):
    """01/01/2027, 270131/000360/2022: índice do IPCA colado como imagem (768 × 505) num Word sem nenhuma letra."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    corpo = _zip({"[Content_Types].xml": b"<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>",
                  "word/document.xml": f"<w:document xmlns:w='{w}'><w:body><w:p/></w:body></w:document>".encode(),
                  "word/media/image0.wmf": _wmf(100, 100), "word/media/image1.wmf": _wmf(768, 505)})
    ex = T.extrair(_grava(tmp_path, "031.html", corpo))
    assert ex["escaneadas"] == [1] and len(ex["paginas"]) == 1


def test_faxina_tira_so_o_derivado_parado(tmp_path):
    import os
    import time

    from compliance_agent.sei import pacote as PC
    velho, novo, outro = tmp_path / "pacote-2-a.pdf", tmp_path / "pacote-3-b.pdf", tmp_path / ("c" * 64 + ".pdf")
    for p in (velho, novo, outro):
        p.write_bytes(b"x")
    for p in (velho, outro):
        os.utime(p, (time.time() - 8 * 86400,) * 2)
    assert PC._faxina(tmp_path) == 1 and not velho.exists() and novo.exists() and outro.exists()


def test_video_vira_ficha_e_quadros_que_vao_ao_ocr(tmp_path):
    """23/12/2026: 3 vídeos de execução em «não abre como documento». O SEI os entrega com nome de .html."""
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("sem ffmpeg")
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=6:s=640x480:r=5", "-metadata",
                    "creation_time=2024-03-20T11:28:00Z", "-pix_fmt", "yuv420p", str(v)], check=True)
    arq = _grava(tmp_path, "281.html", v.read_bytes())
    assert P.eh_midia(arq) and P.precisa_derivar(arq)
    ex = T.extrair(arq)
    t = ex["paginas"][0]["texto"]
    assert "VÍDEO JUNTADO AO PROCESSO" in t and "00:06" in t and "2024-03-20" in t and "Som: não" in t
    assert len(ex["paginas"]) == 4 and ex["escaneadas"] == [2, 3, 4] and not ex["invalido"]


def _video_com_som(tmp_path) -> bytes:
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("sem ffmpeg")
    v = tmp_path / "som.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=4:s=640x480:r=5", "-f", "lavfi", "-i",
                    "sine=d=4", "-pix_fmt", "yuv420p", "-shortest", str(v)], check=True)
    return v.read_bytes()


def test_fala_do_video_ocupa_sempre_uma_pagina_com_ou_sem_transcritor(tmp_path, monkeypatch):
    """23/12/2026: 5 dos 14 vídeos do acervo eram propaganda do Governo, com números ditos em voz alta que ninguém lia."""
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.sei import fala as F
    monkeypatch.setattr(A, "RAIZ", tmp_path)
    arq = _grava(tmp_path, "9.html", _video_com_som(tmp_path))
    monkeypatch.setattr(F, "disponivel", lambda: False)
    sem = T.extrair(arq)
    assert F.PENDENTE in sem["paginas"][-1]["texto"] and "Som: sim" in sem["paginas"][0]["texto"]
    # onde há transcritor, a leitura incompleta guardada não serve: refaz, e a numeração das páginas é a mesma
    monkeypatch.setattr(F, "disponivel", lambda: True)
    monkeypatch.setattr(F, "transcrever", lambda a, d: [(3.0, "O programa já limpou 800 rios."), (65.0, "Trabalha todos os dias.")])
    com = T.extrair(arq)
    assert len(com["paginas"]) == len(sem["paginas"]) and com["escaneadas"] == sem["escaneadas"]
    assert "00:03 O programa já limpou 800 rios." in com["paginas"][-1]["texto"] and "01:05 " in com["paginas"][-1]["texto"]
    assert "conferir no vídeo" in com["paginas"][-1]["texto"] and F.PENDENTE not in com["paginas"][-1]["texto"]
    monkeypatch.setattr(F, "transcrever", lambda a, d: pytest.fail("a leitura completa já estava guardada"))
    assert T.extrair(arq)["texto_sha"] == com["texto_sha"]


def test_frase_inventada_em_video_mudo_fica_de_fora():
    """Probabilidades reais de 180002/001655/2023 e 150001/010577/2024."""
    from compliance_agent.sei import fala as F
    assert F.filtrar([[0, 0.80, "Vem pro nosso"], [30, 0.90, "Legenda Adriana Zanotto"], [28, 0.04, "E trabalha pra todos."]]) == [
        (28.0, "E trabalha pra todos.")]
    assert "sem fala reconhecida" in F.pagina([])[1] and F.PENDENTE in F.pagina(None)[1]


def test_video_dentro_do_zip_e_lido(tmp_path, monkeypatch):
    import io
    import zipfile
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.sei import fala as F
    monkeypatch.setattr(A, "RAIZ", tmp_path)
    monkeypatch.setattr(F, "disponivel", lambda: True)
    monkeypatch.setattr(F, "transcrever", lambda a, d: [])
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("obra/vistoria.mp4", _video_com_som(tmp_path))
        z.writestr("obra/nota.txt", "Vistoria de 3 de maio")
    t = "\n".join(p["texto"] for p in T.extrair(_grava(tmp_path, "p.html", b.getvalue()))["paginas"])
    assert "vistoria.mp4" in t and "VÍDEO JUNTADO" in t and "sem fala reconhecida" in t and "não lido" not in t and "3 de maio" in t


def test_midia_estragada_e_dita_e_foto_heic_nao_e_video(tmp_path):
    from compliance_agent.aplicacao.estagios import ErroPermanente
    with pytest.raises(ErroPermanente):
        P.documento(_grava(tmp_path, "x.html", b"\0\0\0\x18ftypmp42" + b"\0" * 64))
    assert not P.eh_midia(_grava(tmp_path, "f.html", b"\0\0\0\x18ftypheic" + b"\0" * 64))
    assert not P.eh_midia(_grava(tmp_path, "p.pdf", _pdf("oi")))


def test_pagina_com_letra_embaralhada_vai_ao_ocr_e_a_legivel_fica():
    """Textos reais: 080002/009726/2026 (embaralhado), menu do PCA.RJ com ícones, certidão da Receita."""
    lixo = "\x00\x00\x01\x02\x03\x04\x03\x05\x06\x00\x01\x02\x07\x08\x06\x0b\x0c\x00\x07\x00\x0e\x07\x02\x04\x03" * 8
    assert T.embaralhado(lixo) and T.a_reler(lixo)
    assert T.embaralhado("7HUPR\x03GH\x035HIHUrQFLD\x1d\x15\x10\x13\x1c\x19\x14\x1a\x16 *HVWmR\x03GH\x035HFXUVRV\x03+XPDQRV" * 4)
    assert T.embaralhado("".join(chr(0xF020 + i % 60) for i in range(400)))
    # 27/12/2026: troca letra por letra (080001/016954/2021 e a demonstração contábil de 350006/000006/2024)
    assert T.embaralhado("Ϯ͘ϭ͘ϭ͘ K ƉƌŽĐĞĚŝŵĞŶƚŽ ƐĞƌĄ ĚŝǀƵůŐĂĚŽ ŶŽ WŽƌƚĂů ĚĂ dƌĂŶƐƉĂƌġŶĐŝĂ Ğ ŶŽ ŝĄƌŝŽ KĨŝĐŝĂů ")
    assert T.embaralhado("ϭϮͬ ϮϬϮϱ ϭϮͬ ϮϬϮϰ >ƵĐƌŽ ŽƵ WƌĞũƵşǌŽ ůşƋƵŝĚŽ ϭϵ͘ ϰϲϵ͘ ϴϳϵ ϲ͘ ϲϵϯ͘ Ϯϲϯ ĞƉƌĞĐŝĂĕĆŽ Ğ ĂŵŽƌƚŝǌĂĕĆŽ")
    assert not T.embaralhado("Razão social: Škoda Łódź Œuvre Győr Müller Įžuolas ŠKODA Žižkov, fornecedora de peças ao Estado do Rio. " * 3)
    assert not T.embaralhado("\uf060 Voltar\n\uf1da Histórico\n\uf062\nInício\nCatálogo de Itens\n\uf505\uf484\nDFD\nPCA\nGestão")
    assert not T.embaralhado("45936 ALG037827\n9225000000003295\nRTH7D33\n2022/2023\n" * 20)
    certidao = "MINISTÉRIO\x03DA\x03FAZENDA\nCERTIDÃO\x03POSITIVA\x03COM\x03EFEITOS\x03DE\x03NEGATIVA\x03DE\x03DÉBITOS" * 3
    assert not T.embaralhado(certidao) and T.a_reler(certidao)
    assert not T.a_reler("Ofício nº 12, de 3 de maio de 2025. " * 10) and not T.embaralhado("") and not T.a_reler("")


def test_foto_grande_com_nome_html_e_pdf_assinado(tmp_path, monkeypatch):
    """23/12/2026: foto acima de 1 MB com nome .html virava 200 mil letras; PDF em envelope .p7s virava 445 mil."""
    monkeypatch.setattr(T, "HTML_GRANDE_BYTES", 1000)
    px = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 700, 900), False)
    px.clear_with(120)
    ex = T.extrair(_grava(tmp_path, "071.html", px.tobytes("jpg")))
    assert ex["perfil"] == T.ESCANEADA and ex["chars"] == 0
    env = b"\x30\x83\x01\x00\x00\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x07\x02" + b"\0" * 20 + _pdf("Contrato 012/2024 assinado") + b"\n" + b"\xa0" * 90
    ex = T.extrair(_grava(tmp_path, "072.html", env))
    assert "Contrato 012/2024 assinado" in ex["paginas"][0]["texto"] and ex["pacote"]


def test_embaralhada_na_extracao(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "embaralhado", lambda t: "segunda" in t)
    ex = T.extrair(_grava(tmp_path, "d.pdf", _pdf("primeira página legível, com texto bastante para não ser foto", "segunda")))
    assert ex["escaneadas"] == [2] and ex["paginas"][1]["texto"] == "" and ex["paginas"][1]["embaralhado"] == 8


@pytest.mark.skipif(not __import__("shutil").which("bsdtar"), reason="bsdtar ausente")
def test_zip_cortado_no_fim_entrega_as_pecas_inteiras_e_diz_que_faltou(tmp_path):
    """28/12/2026, SEI-270060/000212/2023: 20 MB de certidões sem o índice do fim caíam em «Office sem texto legível»."""
    inteiro = _zip({f"CNDT/{k}.pdf": _pdf(f"Certidao numero {k}") for k in range(1, 5)})
    fim = inteiro.index(b"PK\x01\x02")
    for corte in (len(inteiro) - 30, fim - 200):               # sem o fecho do índice; sem índice e com a última peça cortada
        ex = T.extrair(_grava(tmp_path, f"c{corte}.html", inteiro[:corte]))
        t = "\n".join(p["texto"] for p in ex["paginas"])
        assert ex["pacote"] and all(f"Certidao numero {k}" in t for k in (1, 2, 3))
    assert "extração incompleta" in t
    planilha = _zip({"[Content_Types].xml": "<x/>", "xl/workbook.xml": "<x/>"})
    assert not P.eh_pacote(_grava(tmp_path, "p.html", planilha[:-30]))                          # planilha estragada segue no leitor dela


def test_office_com_senha_diz_que_tem_senha(tmp_path):
    cifrado = b"\xd0\xcf\x11\xe0" + b"\0" * 600 + "EncryptedPackage".encode("utf-16-le") + b"\0" * 600
    with pytest.raises(T.ErroPermanente, match="com senha"):
        T.extrair(_grava(tmp_path, "s.html", cifrado))
    ex = T.extrair(_grava(tmp_path, "z.html", _zip({"medicao.xlsx": cifrado})))
    assert "protegido por senha" in "\n".join(p["texto"] for p in ex["paginas"])


def test_pdf_sem_o_fim_e_lido_com_as_folhas_que_vieram(tmp_path, monkeypatch):
    """30/12/2026, 080002/007867/2025: o SEI entrega o PDF cortado, sempre igual; o índice não veio, as folhas sim."""
    import pymupdf as fitz

    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.aplicacao.estagios import texto as T
    from compliance_agent.sei import pacote as PC
    monkeypatch.setattr(A, "RAIZ", tmp_path)
    d = fitz.open()
    for i in range(5):
        d.new_page().insert_text((50, 80), f"Folha {i + 1}: nota fiscal de R$ {i + 1}.234,56 atestada pela comissão do contrato")
    inteiro = d.tobytes()
    corte = inteiro.rfind(b"xref", 0, inteiro.rfind(b"startxref"))
    arq = tmp_path / "013.pdf"
    pedaco = inteiro[:corte].replace(b"/Type/Catalog", b"/Tirado/Indic").replace(b"/Type/Pages", b"/Tirado/Lista")
    assert pedaco != inteiro[:corte]                                      # no arquivo real o índice estava no trecho que não veio
    arq.write_bytes(pedaco)
    aberto = PC.documento(arq)
    assert aberto != arq and arq.read_bytes() == pedaco, "o original é a prova: não muda"
    ex = T.extrair(arq)
    assert ex["perfil"] != T.INVALIDA and len(ex["paginas"]) == 6
    assert "R$ 5.234,56" in ex["paginas"][4]["texto"] and "CORTADO NA ORIGEM" in ex["paginas"][5]["texto"]
    assert PC.documento(arq) == aberto                                    # feito uma vez
    arq.write_bytes(b"%PDF-1.4\n1 0 obj\n<</Type/Catalog")               # nenhuma folha: segue inválido
    assert PC.documento(arq) == arq and T.extrair(arq)["perfil"] == T.INVALIDA
