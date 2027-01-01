"""Pacote ZIP do SEI → UM documento legível por página (23/12/2026).

O SEI entrega contratos, aditivos e orçamentos num .zip salvo com nome de .html ou .pdf. O E4 mandava o pacote ao leitor de
Office, que devolvia vazio, e a peça ficava gravada como «página em branco»: mais de 200 pacotes, ~2.700 PDFs dentro, sem
alarme. Aqui o pacote vira um PDF derivado: folha de rosto com o nome de cada peça, as páginas dela e, para planilha e texto, o
teor em página nativa. Texto (E4), OCR (E5) e conferência abrem o MESMO derivado — a página escaneada de dentro do pacote vai ao
OCR como qualquer outra. A versão continua sendo o sha256 do arquivo original; o derivado é regenerável.

O que não se abre (senha, formato, tamanho) é DITO na folha da peça, nunca calado. ZIP é entrada não confiável: nada é gravado
com o nome que vem de dentro, e há teto de peças, de bytes e de profundidade.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

VERSAO = "pacote-4"            # subir SEMPRE que a leitura mudar: o derivado fica guardado com ela no nome
GUARDA_DIAS = 7
REVISAO = "-rev-"               # no nome do derivado que é só a revisão anterior de um PDF quebrado
MAX_PECAS = 600
MAX_PECA = 200 * 1024 * 1024
MAX_TOTAL = 800 * 1024 * 1024
MAX_OFFICE = 3_000_000
OFFICE_GRANDE = 1_000_000           # abaixo disto o PyMuPDF abre o .docx/.xlsx sozinho, com as imagens
IMAGEM_MIN_BYTES, IMAGEM_MIN_LADO, IMAGENS_MAX = 40_000, 600, 200      # menor que isso é logotipo
LADO_SEM_TEXTO = 300                # arquivo sem nenhuma letra: a captura de tela colada É o documento
_OUTROS = (b"7z\xbc\xaf", b"Rar!")    # abertos pelo bsdtar (libarchive)
MAX_FUNDO = 3                       # zip dentro de zip dentro de zip
_IGNORAR = ("__macosx/", ".ds_store", "thumbs.db", "desktop.ini")
_IMAGEM = (".png", ".jpg", ".jpeg", ".jfif", ".tif", ".tiff", ".bmp", ".webp", ".gif")
_BITMAP_NO_WMF = {0x0B41: 26, 0x0F43: 28}      # registro DIBSTRETCHBLT e STRETCHDIB → onde começa o bitmap
_OFFICE = (".xlsx", ".xlsm", ".xlsb", ".xls", ".docx", ".doc", ".ods", ".odt")
_TEXTO = (".txt", ".csv", ".xml", ".html", ".htm", ".json", ".md")
_FONTE = 7.0
VIDEO_QUADROS = 24                  # espalhados pela duração: placa, equipamento e público lidos como página


def _membros(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    return [m for m in zf.infolist() if not m.is_dir() and not any(x in m.filename.lower() for x in _IGNORAR)]


def eh_pacote(arq: Path) -> bool:
    """ZIP de arquivos avulsos? .docx/.xlsx/.ods são ZIP por dentro e NÃO são pacote."""
    try:
        with open(arq, "rb") as f:
            cab = f.read(4)
        if cab in _OUTROS:
            return True
        if cab != b"PK\x03\x04":
            return False
        with zipfile.ZipFile(arq) as zf:
            nomes = set(zf.namelist())
    except zipfile.BadZipFile:              # cortado no fim (28/12/2026, SEI-270060/000212/2023): sem índice, mas as peças estão lá
        dados = arq.read_bytes()
        nome = dados[30:30 + int.from_bytes(dados[26:28], "little")]
        return bool(nome) and len(dados) > 30 + len(nome) and b"[Content_Types].xml" not in dados and nome != b"mimetype"
    except (OSError, ValueError):
        return False
    return not ({"[Content_Types].xml", "mimetype"} & nomes)


def _imagens(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """As imagens do Office grandes o bastante para serem folha digitalizada."""
    return sorted((m for m in zf.infolist() if ("/media/" in m.filename or m.filename.startswith("Pictures/"))
                   and m.filename.lower().endswith((*_IMAGEM, ".wmf")) and IMAGEM_MIN_BYTES <= m.file_size <= MAX_PECA),
                  key=lambda x: (len(x.filename), x.filename))[:IMAGENS_MAX]


def _office_a_derivar(arq: Path) -> bool:
    """O PyMuPDF não abre OpenDocument, ignora as imagens do Excel, perde o Office grande e dá por branco, calado, o Word que
    é só uma folha digitalizada e a planilha «Estrita». O Word comum pequeno ele lê, com as imagens: fica com ele."""
    try:
        if _cabeca(arq) != b"PK\x03\x04":
            return False
        with zipfile.ZipFile(arq) as zf:
            nomes = set(zf.namelist())
            if "mimetype" in nomes:
                return zf.read("mimetype").startswith(b"application/vnd.oasis.opendocument")
            if "[Content_Types].xml" not in nomes:
                return False
            if arq.stat().st_size > OFFICE_GRANDE or ("xl/workbook.xml" in nomes and _imagens(zf)):
                return True
        import pymupdf as fitz
        with fitz.open(arq) as d:
            t = "".join(p.get_text() for p in d).strip()        # «PK…»: leu os bytes crus do ZIP como se fossem texto
            return t.startswith("PK") or not (t or any(p.get_images() for p in d))
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError):
        return False


def eh_midia(arq: Path) -> bool:
    """Vídeo ou áudio juntado ao processo (o SEI o entrega com nome de .html). Foto HEIC/AVIF tem o mesmo cabeçalho e não é."""
    try:
        with open(arq, "rb") as f:
            return _cabeca_de_midia(f.read(16))
    except OSError:
        return False


def _cabeca_de_midia(c: bytes) -> bool:
    if c[4:8] == b"ftyp":
        return c[8:12] not in (b"heic", b"heix", b"mif1", b"msf1", b"avif")
    return c[:4] in (b"\x1aE\xdf\xa3", b"OggS") or c[:3] == b"ID3" or (c[:4] == b"RIFF" and c[8:12] in (b"AVI ", b"WAVE"))


def _assinado(arq: Path) -> bytes | None:
    """O PDF de dentro do envelope de assinatura (.p7m/.p7s, PKCS#7); None se não é envelope ou não traz PDF."""
    with open(arq, "rb") as f:
        c = f.read(64)
        if c[:1] != b"\x30" or b"\x2a\x86\x48\x86\xf7\x0d\x01\x07\x02" not in c:
            return None
        c += f.read()
    i, j = c.find(b"%PDF-"), c.rfind(b"%%EOF")
    return c[i:j + 5] if 0 <= i < j else None


def precisa_derivar(arq: Path) -> bool:
    return eh_pacote(arq) or eh_midia(arq) or _assinado(arq) is not None or _office_a_derivar(arq)


def _midia(doc, arq: Path) -> None:
    """Ficha técnica em página nativa e, no vídeo, quadros com o horário (vão ao OCR); com som, a página da fala."""
    import pymupdf as fitz
    from compliance_agent.aplicacao.estagios import ErroPermanente
    from compliance_agent.sei import fala as F
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(arq)],
                           capture_output=True, text=True, errors="replace", timeout=120)
        d = json.loads(r.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise ErroPermanente(f"{arq.name}: vídeo ou áudio que o ffprobe não lê ({str(e)[:120]})") from e
    faixas, fmt = d.get("streams") or [], d.get("format") or {}
    if not faixas:
        raise ErroPermanente(f"{arq.name}: vídeo ou áudio sem nenhuma faixa ({r.stderr.strip()[-120:]})")
    dur = float(fmt.get("duration") or 0)
    marcas = {k.lower(): v for x in (*faixas, fmt) for k, v in (x.get("tags") or {}).items()}
    video = next((x for x in faixas if x.get("codec_type") == "video"), None)
    som = any(x.get("codec_type") == "audio" for x in faixas)
    quadros = []
    with tempfile.TemporaryDirectory() as td:
        for i in range(min(VIDEO_QUADROS, max(1, int(dur / 2))) if video else 0):
            t = dur * (i + 0.5) / min(VIDEO_QUADROS, max(1, int(dur / 2)))
            q = Path(td) / f"{i}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(arq), "-frames:v", "1", "-vf",
                            "scale='min(1600,iw)':-2", "-q:v", "3", str(q)], capture_output=True, timeout=180)
            if q.is_file() and q.stat().st_size:
                quadros.append((t, q.read_bytes()))
    local = marcas.get("location") or marcas.get("com.apple.quicktime.location.iso6709")
    _pagina_de_texto(doc, [ln for ln in (
        f"=== {'VÍDEO' if video else 'ÁUDIO'} JUNTADO AO PROCESSO ===",
        f"Duração: {int(dur // 60):02d}:{int(dur % 60):02d}",
        f"Imagem: {video.get('width')} x {video.get('height')}" if video else "",
        f"Som: {'sim (a fala vem na última página)' if som else 'não'}",
        f"Data de gravação nos metadados: {marcas['creation_time']}" if marcas.get("creation_time") else
        "Data de gravação nos metadados: não informada",
        f"Local nos metadados: {local}" if local else "Local nos metadados: não informado",
        f"Quadros extraídos, a seguir: {len(quadros)}" if video else "") if ln])
    for t, dados in quadros:
        px = fitz.Pixmap(dados)
        pg = doc.new_page(width=595, height=max(200.0, 595 * px.height / px.width) + 16)
        pg.insert_image(fitz.Rect(0, 16, pg.rect.width, pg.rect.height), stream=dados)
        pg.insert_text((6, 11), f"Quadro aos {int(t // 60):02d}:{int(t % 60):02d}", fontsize=_FONTE)
    if som:
        _pagina_de_texto(doc, F.pagina(F.transcrever(arq, dur)))


def _bitmap_do_wmf(dados: bytes) -> bytes:
    """O bitmap dentro do metarquivo do Windows (captura de tela colada no Word), em PNG. ValueError se só há traço."""
    import struct

    from PIL import BmpImagePlugin
    i = 18 + (22 if dados[:4] == b"\xd7\xcd\xc6\x9a" else 0)
    while i + 6 <= len(dados):
        palavras, funcao = struct.unpack_from("<IH", dados, i)
        if funcao in _BITMAP_NO_WMF:
            f = io.BytesIO()
            BmpImagePlugin.DibImageFile(io.BytesIO(dados[i + _BITMAP_NO_WMF[funcao]:i + 2 * palavras])).convert("RGB").save(f, "PNG")
            return f.getvalue()
        if palavras < 3 or funcao == 0:
            break
        i += 2 * palavras
    raise ValueError("WMF sem bitmap")


def _imagens_do_office(doc, dados: bytes, lado: int = IMAGEM_MIN_LADO) -> int:
    """Folha digitalizada colada no Word ou no Excel vira página, para o OCR. Devolve quantas."""
    import pymupdf as fitz
    n = 0
    if dados[:4] != b"PK\x03\x04":
        return 0
    with zipfile.ZipFile(io.BytesIO(dados)) as zf:
        for m in _imagens(zf):
            try:
                corpo = zf.read(m)
                px = fitz.Pixmap(_bitmap_do_wmf(corpo) if m.filename.lower().endswith(".wmf") else corpo)
                if min(px.width, px.height) < lado:
                    continue
                pg = doc.new_page(width=595, height=max(200.0, 595 * px.height / px.width))
                pg.insert_image(pg.rect, pixmap=fitz.Pixmap(fitz.csRGB, px) if px.colorspace is None or px.colorspace.n > 3 else px)
                n += 1
            except (RuntimeError, ValueError, OSError, zipfile.BadZipFile) as e:
                logger.info("imagem %s do Office não abre: %s", m.filename, str(e)[:80])
    return n


def _cabeca(arq: Path) -> bytes:
    with open(arq, "rb") as f:
        return f.read(4)


def _nome(m: zipfile.ZipInfo) -> str:
    """Sem o aviso de UTF-8 no ZIP, o Python lê o nome como cp437 e «Orçamento» vira «Or├ºamento»."""
    if m.flag_bits & 0x800:
        return m.filename
    for cod in ("utf-8", "cp850"):
        try:
            return m.filename.encode("cp437").decode(cod)
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return m.filename


def _pagina_de_texto(doc, linhas: list[str]) -> None:
    """Uma página nativa com as linhas inteiras (a página alarga; quebrar a linha partiria o número da planilha)."""
    linhas = [ln.replace("\t", "    ").encode("latin-1", "replace").decode("latin-1") for ln in linhas] or [""]
    larg = min(14_000.0, max(595.0, 60 + max(len(ln) for ln in linhas) * _FONTE * 0.62))
    pg = doc.new_page(width=larg, height=max(842.0, 60 + len(linhas) * _FONTE * 1.4))
    pg.insert_text((30, 36), linhas, fontsize=_FONTE, lineheight=1.3)


def _texto(doc, texto: str) -> None:
    linhas = texto.splitlines()
    for i in range(0, len(linhas), 400):
        _pagina_de_texto(doc, linhas[i:i + 400])


def _peca(doc, nome: str, dados: bytes) -> str:
    """Acrescenta o teor da peça; devolve '' ou o motivo de não ter lido."""
    import pymupdf as fitz
    ext = os.path.splitext(nome.lower())[1]
    if dados[:5] == b"%PDF-" or ext == ".pdf" or ext in _IMAGEM:
        with fitz.open(stream=dados, filetype="pdf" if dados[:5] == b"%PDF-" or ext == ".pdf" else ext.lstrip(".")) as d:
            if d.needs_pass:
                return "protegido por senha"
            if d.is_pdf:
                doc.insert_pdf(d)
            else:
                with fitz.open("pdf", d.convert_to_pdf()) as p:
                    doc.insert_pdf(p)
        return ""
    if ext in _OFFICE:
        from compliance_agent.sei import office_texto as OT
        if OT.com_senha(dados):
            return "protegido por senha"
        t = OT.texto_de_office(dados, maximo=MAX_OFFICE)
        imagens = _imagens_do_office(doc, dados, IMAGEM_MIN_LADO if t else LADO_SEM_TEXTO)
        if not t and imagens:
            return ""
        if not t:
            return "planilha ou documento do Office sem texto legível"
        _texto(doc, t)
        return f"lido até {MAX_OFFICE} caracteres; o resto do arquivo não foi lido" if len(t) >= MAX_OFFICE else ""
    if ext in _TEXTO:
        try:
            t = dados.decode("utf-8")
        except UnicodeDecodeError:
            t = dados.decode("latin-1")
        _texto(doc, t)
        return ""
    if _cabeca_de_midia(dados[:16]):
        with tempfile.TemporaryDirectory() as td:
            arq = Path(td) / "midia"
            arq.write_bytes(dados)
            _midia(doc, arq)
        return ""
    return f"formato {ext or 'sem extensão'} não tem leitor"


def _ler(zf: zipfile.ZipFile, m: zipfile.ZipInfo) -> bytes:
    """O nome no índice e o do cabeçalho divergem só no acento («Certid╞o» × «Certid_o») e o Python recusa a peça: 9 delas,
    7 certidões de um processo. O CRC da peça continua conferido."""
    try:
        return zf.read(m)
    except zipfile.BadZipFile as e:
        if "header" not in str(e):
            raise
        zf.fp.seek(m.header_offset + 26)
        n = int.from_bytes(zf.fp.read(2), "little")
        zf.fp.seek(m.header_offset + 30)
        m.orig_filename = zf.fp.read(n).decode("utf-8" if m.flag_bits & 0x800 else "cp437")
        return zf.read(m)


def _montar_outro(doc, corpo: bytes | Path, caminho: str, fundo: int, conta: dict) -> None:
    """.7z e .rar: o bsdtar extrai para uma pasta temporária (ele recusa «..» e caminho absoluto) e só arquivo comum é lido."""
    with tempfile.TemporaryDirectory() as td:
        arq, fora = Path(td) / "pacote", Path(td) / "fora"
        fora.mkdir()
        arq.write_bytes(corpo if isinstance(corpo, bytes) else Path(corpo).read_bytes())
        try:
            lista = subprocess.run(["bsdtar", "-tvf", str(arq)], capture_output=True, text=True, errors="replace", timeout=120)
            total = sum(int(x[4]) for ln in lista.stdout.splitlines() if len(x := ln.split()) > 5 and x[4].isdigit())
            if total > MAX_TOTAL:
                raise ValueError(f"{total} bytes, acima do teto de tamanho")
            r = subprocess.run(["bsdtar", "-xf", str(arq), "-C", str(fora)], capture_output=True, text=True, errors="replace", timeout=600)
            motivo = "" if r.returncode == 0 else f"extração incompleta: {r.stderr.strip()[-120:]}"
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            motivo = f"pacote não abre ({str(e)[:120]})"
        for p in sorted(x for x in fora.rglob("*") if x.is_file() and not x.is_symlink()):
            nome, n = str(p.relative_to(fora)), p.stat().st_size
            if any(x in nome.lower() for x in _IGNORAR):
                continue
            conta["pecas"] += 1
            barra = _barrada(n, conta)
            _folha(doc, caminho + nome, None if barra else p.read_bytes(), barra, fundo, conta)
        if motivo:
            conta["nao_lidas"] += 1
            _pagina_de_texto(doc, [f"[não lido: {motivo}]"])


def _barrada(tamanho: int, conta: dict) -> str:
    if conta["pecas"] > MAX_PECAS:
        return f"acima do teto de {MAX_PECAS} peças"
    if tamanho > MAX_PECA or conta["bytes"] + tamanho > MAX_TOTAL:
        return f"{tamanho} bytes, acima do teto de tamanho"
    return ""


def _folha(doc, nome: str, dados: bytes | None, motivo: str, fundo: int, conta: dict) -> None:
    """Folha de rosto da peça + o teor dela, ou o motivo de não ter lido. Pacote dentro de pacote é aberto."""
    conta["bytes"] += len(dados or b"")
    if dados is not None and (dados[:4] in _OUTROS or dados[:4] == b"PK\x03\x04" and nome.lower().endswith(".zip")):
        if fundo < MAX_FUNDO:
            try:
                return _montar(doc, dados, nome + " › ", fundo + 1, conta)
            except (zipfile.BadZipFile, ValueError) as e:
                motivo = f"pacote interno ilegível ({type(e).__name__})"
        else:
            motivo = "pacote dentro de pacote, fundo demais"
        dados = None
    capa = doc.page_count
    _pagina_de_texto(doc, [f"=== {nome} ==="])
    if dados is not None:
        try:
            motivo = _peca(doc, nome, dados)
        except (RuntimeError, ValueError, OSError, KeyError) as e:       # peça hostil não derruba o pacote
            motivo = f"não abre ({type(e).__name__})"
    if motivo:
        conta["nao_lidas"] += 1
        doc[capa].insert_text((30, 60), [f"[não lido: {motivo}]"], fontsize=_FONTE)


def _montar(doc, corpo: bytes | Path, caminho: str, fundo: int, conta: dict) -> None:
    if (corpo[:4] if isinstance(corpo, bytes) else _cabeca(corpo)) in _OUTROS:
        return _montar_outro(doc, corpo, caminho, fundo, conta)
    try:
        aberto = zipfile.ZipFile(io.BytesIO(corpo) if isinstance(corpo, bytes) else corpo)
    except zipfile.BadZipFile:              # sem o índice do fim: o bsdtar lê peça por peça e a cortada sai como «não lido»
        return _montar_outro(doc, corpo, caminho, fundo, conta)
    with aberto as zf:
        for m in _membros(zf):
            nome = caminho + _nome(m)
            conta["pecas"] += 1
            motivo, dados = _barrada(m.file_size, conta) or ("protegido por senha" if m.flag_bits & 0x1 else ""), None
            if not motivo:
                try:
                    dados = _ler(zf, m)
                except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError, RuntimeError, EOFError) as e:
                    motivo = f"pacote danificado nesta peça ({type(e).__name__})"
            _folha(doc, nome, dados, motivo, fundo, conta)


_RX_PECA = re.compile(r"^\f?=== (.+) ===[ \t]*$", re.M)


def pecas(texto: str) -> list[tuple[str, str]]:
    """(nome, teor com a folha de rosto) de cada peça do texto de um pacote; [] se o texto não é de pacote."""
    m = list(_RX_PECA.finditer(texto))
    if not m or texto[:m[0].start()].strip():
        return []
    return [(x[1], texto[0 if i == 0 else x.start():m[i + 1].start() if i + 1 < len(m) else len(texto)]) for i, x in enumerate(m)]


def _office(doc, arq: Path) -> None:
    from compliance_agent.aplicacao.estagios import ErroPermanente
    with zipfile.ZipFile(arq) as zf:
        ext = next((e for p, e in (("word/", ".docx"), ("xl/", ".xlsx"), ("content.xml", ".odt"))
                    if any(n.startswith(p) for n in zf.namelist())), "")
    motivo = _peca(doc, "x" + ext, arq.read_bytes())
    if not doc.page_count:                  # nunca «página em branco»
        raise ErroPermanente(f"{arq.name}: arquivo do Office de {arq.stat().st_size} bytes sem texto legível")
    if motivo:
        _pagina_de_texto(doc, [f"[{motivo}]"])


def _faxina(pasta: Path, dias: int = GUARDA_DIAS) -> int:
    """Descarta o derivado parado há `dias` (só os `pacote-*` deste módulo: refeitos do original quando alguém pedir)."""
    n, corte = 0, time.time() - dias * 86400
    for p in pasta.glob("pacote-*.pdf"):
        try:
            if p.stat().st_mtime < corte:
                p.unlink()
                n += 1
        except FileNotFoundError:           # outro processo já tirou
            continue
    return n


def folhas(d) -> None:
    """Acha CADA folha no índice do PDF: «cycle in page tree» só aparece na folha atingida, não ao abrir nem na última."""
    if not d.page_count:
        raise ValueError("PDF sem folha")
    for i in range(d.page_count if d.is_pdf else 0):    # page_xref em foto aberta como documento derruba o processo
        d.page_xref(i)


def _abre(**onde) -> bool:
    import pymupdf as fitz
    try:
        with fitz.open(**onde) as d:
            if d.needs_pass:
                return True                 # com senha: quem lê é que o declara
            folhas(d)
        return True
    except (RuntimeError, ValueError, IndexError, fitz.mupdf.FzErrorBase):
        return False


def _revisao_que_abre(arq: Path) -> Path:
    """PDF cuja última gravação (assinatura, carimbo) quebrou o índice de páginas → a revisão anterior, que está inteira
    dentro do próprio arquivo (29/12/2026, SEI-270006/007833/2026: «cycle in page tree»; a anterior abre as 263 folhas).
    Só vale revisão com mais da metade do arquivo. Sem nenhuma que abra, devolve o próprio."""
    if _cabeca(arq) != b"%PDF" or _abre(filename=arq):
        return arq
    dados = arq.read_bytes()
    for fim in reversed([m.end() for m in re.finditer(rb"%%EOF", dados)]):
        if fim < len(dados) / 2:
            break
        corpo = dados[:fim] + b"\n"
        if _abre(stream=corpo, filetype="pdf"):
            from compliance_agent.aplicacao.estagios import arvore as A
            from compliance_agent.aplicacao.estagios.binario_onde import sha256_arquivo
            destino = Path(A.RAIZ) / "data" / "binario_cache" / f"{VERSAO}{REVISAO}{sha256_arquivo(arq)[:32]}.pdf"
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(corpo)
            return destino
    return _sem_o_fim(arq, dados)


_RX_OBJETO = re.compile(rb"(?<!\d)(\d+) 0 obj\b(.*?)endobj", re.S)
_RX_PAGINA = re.compile(rb"/Type\s*/Page(?![A-Za-z])")


def _sem_o_fim(arq: Path, dados: bytes) -> Path:
    """PDF que o próprio SEI entrega cortado: o índice, que mora no fim, não veio, mas as folhas estão lá. 30/12/2026: três
    anexos baixados de novo a cada captura, byte a byte iguais (1.219 e 56 folhas dentro). O índice é refeito com as folhas
    inteiras, na ordem do arquivo, e a última folha diz que falta o resto. Sem folha inteira, devolve o próprio."""
    if b"%%EOF" in dados[-4096:]:
        return arq
    import pymupdf as fitz
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.aplicacao.estagios.binario_onde import sha256_arquivo
    destino = Path(A.RAIZ) / "data" / "binario_cache" / f"{VERSAO}{REVISAO}{sha256_arquivo(arq)[:32]}.pdf"
    if destino.is_file() and destino.stat().st_size:
        os.utime(destino)
        return destino
    objetos = [(int(m[1]), m[2]) for m in _RX_OBJETO.finditer(dados)]
    paginas = list(dict.fromkeys(n for n, corpo in objetos if _RX_PAGINA.search(corpo[:4000])))
    if not paginas:
        return arq
    n = max(int(x) for x in re.findall(rb"(?<!\d)(\d{1,7}) 0 obj\b", dados)) + 1
    corpo = dados + (b"\nendstream\nendobj\n%d 0 obj\n<</Type/Pages/Count %d/Kids[%s]>>\nendobj\n%d 0 obj\n<</Type/Catalog/Pages "
                     b"%d 0 R>>\nendobj\ntrailer\n<</Size %d/Root %d 0 R>>\nstartxref\n0\n%%%%EOF\n") % (
        n, len(paginas), b" ".join(b"%d 0 R" % x for x in paginas), n + 1, n, n + 2, n + 1)
    if not _abre(stream=corpo, filetype="pdf"):
        return arq
    destino.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open(stream=corpo, filetype="pdf") as d:
        _pagina_de_texto(d, ["=== ARQUIVO CORTADO NA ORIGEM ===",
                             f"O SEI entrega este PDF sem o fim ({len(dados)} bytes). Folhas recuperadas: {len(paginas)}.",
                             "O que vinha depois não está no arquivo: INDISPONÍVEL, não ausência."])
        fd, tmp = tempfile.mkstemp(dir=destino.parent, suffix=".tmp")
        os.close(fd)
        try:
            d.save(tmp, garbage=1, deflate=True)
            os.replace(tmp, destino)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return destino


def documento(arq: Path) -> Path:
    """O caminho a ABRIR: o próprio arquivo ou, se ele é pacote ou Office grande, o PDF derivado (feito uma vez por máquina)."""
    arq = Path(arq)
    if not precisa_derivar(arq):
        return _revisao_que_abre(arq)
    import pymupdf as fitz
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.aplicacao.estagios.binario_onde import sha256_arquivo
    from compliance_agent.sei import fala as F
    destino = Path(A.RAIZ) / "data" / "binario_cache" / f"{VERSAO}-{sha256_arquivo(arq)[:32]}.pdf"
    sem_fala = destino.with_name(destino.stem + "-semfala.pdf")       # feito onde não há transcritor: não serve a quem tem
    for p in (destino, *(() if F.disponivel() else (sem_fala,))):
        if p.is_file() and p.stat().st_size:
            os.utime(p)                     # em uso: a faxina conta deste dia
            return p
    _faxina(destino.parent)
    conta = {"pecas": 0, "bytes": 0, "nao_lidas": 0}
    destino.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    try:
        if eh_pacote(arq):
            _montar(doc, arq, "", 1, conta)
        elif eh_midia(arq):
            _midia(doc, arq)
        elif (dentro := _assinado(arq)) is not None:
            motivo = _peca(doc, "assinado.pdf", dentro)
            if motivo:
                _pagina_de_texto(doc, [f"[não lido: {motivo}]"])
        else:
            _office(doc, arq)
        if not doc.page_count:
            _pagina_de_texto(doc, ["[pacote sem nenhuma peça]"])
        if any(F.PENDENTE in p.get_text() for p in doc):
            destino = sem_fala
        fd, tmp = tempfile.mkstemp(dir=destino.parent, suffix=".tmp")
        os.close(fd)
        try:
            doc.save(tmp, garbage=1, deflate=True)
            os.replace(tmp, destino)
        finally:
            Path(tmp).unlink(missing_ok=True)
    finally:
        doc.close()
    logger.info("pacote %s: %d peças, %d não lidas", arq.name, conta["pecas"], conta["nao_lidas"])
    return destino
