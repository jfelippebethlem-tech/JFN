"""Escrita de texto em PDF que NÃO perde conteúdo em silêncio.

`Page.insert_textbox` devolve o espaço sobrando e, quando o texto não cabe, devolve
NEGATIVO e **não escreve nada** — a página fica em branco. O que estoura a caixa não
é texto longo, é texto com MUITAS LINHAS CURTAS: a fontsize 8 cabem ~79 linhas, e um
despacho do SEI (um campo por linha) passa disso fácil.

Ignorar esse retorno custou 11.901 documentos em branco no arquivo SEI (2026-07-23):
o PDF era salvo vazio e a função devolvia sucesso. Aqui o retorno é SEMPRE conferido
e o texto é repartido até caber — nada é dado por escrito sem prova de que foi.
"""
from __future__ import annotations

import io
import zipfile

import pymupdf as fitz

CAIXA = fitz.Rect(40, 40, 555, 800)
FONTE = 8


def escrever_texto(doc: fitz.Document, titulo: str, texto: str,
                   *, caixa: fitz.Rect = CAIXA, fontsize: int = FONTE) -> int:
    """Escreve `[titulo]` + `texto` em quantas páginas forem necessárias.

    Retorna o nº de páginas criadas. Garante que TODO o texto foi escrito: cada
    página confere o retorno de `insert_textbox` e, se não coube, reduz o pedaço
    até caber (nunca abandona o resto, nunca salva página muda).
    """
    resto = f"[{titulo}]\n\n{texto}".strip()
    paginas = 0
    while resto:
        pagina = doc.new_page()
        paginas += 1
        pedaco, resto = _maior_pedaco_que_cabe(pagina, resto, caixa, fontsize)
        if not pedaco:
            # nem uma linha coube (caixa absurda ou fonte grande demais):
            # não deixa página muda nem loop infinito — corta na força bruta
            pedaco, resto = resto[:200], resto[200:]
            pagina.insert_textbox(caixa, pedaco, fontsize=max(4, fontsize - 2))
    return paginas


def _maior_pedaco_que_cabe(pagina: fitz.Page, texto: str, caixa: fitz.Rect,
                           fontsize: int) -> tuple[str, str]:
    """Escreve na `pagina` o maior prefixo de `texto` que couber. → (escrito, resto).

    Busca binária sobre LINHAS (a linha é a unidade que estoura a caixa). A prova é feita numa página de rascunho: até
    26/12/2026 era na própria página, com `clean_contents()` entre as tentativas — que não apaga nada. Cada prefixo que
    coube ficava escrito por baixo, e o texto lido saía repetido, com o começo da página colado no meio do seguinte.
    """
    linhas = texto.split("\n")
    baixo, alto, melhor = 1, len(linhas), 0
    while baixo <= alto:
        meio = (baixo + alto) // 2
        with fitz.open() as rascunho:
            coube = rascunho.new_page(width=pagina.rect.width, height=pagina.rect.height).insert_textbox(
                caixa, "\n".join(linhas[:meio]), fontsize=fontsize) >= 0
        if coube:
            melhor, baixo = meio, meio + 1
        else:
            alto = meio - 1
    if not melhor:
        return "", texto
    escrito = "\n".join(linhas[:melhor])
    pagina.insert_textbox(caixa, escrito, fontsize=fontsize)
    return escrito, "\n".join(linhas[melhor:])


# formatos que o leitor de documentos (E4/E5) abre pelo conteúdo: PDF, ZIP/OOXML, 7z, RAR, Office antigo e imagem
_ZIP = b"PK\x03\x04"
_ORIGINAIS = (b"%PDF-", b"7z\xbc\xaf", b"Rar!", b"\xd0\xcf\x11\xe0")
_IMAGENS = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"II*\x00", b"MM\x00*")


def original_legivel(corpo: bytes | None) -> bool:
    """O leitor abre estes bytes? ZIP e imagem são conferidos: download cortado não é guardado, volta a ser pedido."""
    if not corpo:
        return False
    if corpo.startswith(_ZIP):
        return zipfile.is_zipfile(io.BytesIO(corpo))
    if corpo.startswith(_IMAGENS):
        try:
            with fitz.open(stream=corpo) as d:
                return d.page_count > 0
        except (RuntimeError, ValueError):
            return False
    return corpo.startswith(_ORIGINAIS)


def gravar_doc(fp, titulo: str, texto: str, anexo_bytes: bytes | None = None) -> bool:
    """Grava UM documento da íntegra em `fp` (Path). Retorna True se gravou algo útil.

    - Anexo num formato que o leitor abre (`original_legivel`; até 23/12/2026 só PDF, e o ZIP de comprovantes de
      pagamento era baixado e jogado fora): grava o PDF ORIGINAL, preservando as
      IMAGENS — é delas que o arquivador extrai as fotos de prova (medição, relatório
      fotográfico, fiscalização). Perder isso foi a regressão que o fix do GET-direto
      envenenador quase introduziu (2026-07-23).
    - Nativo (texto do editor, sem imagem a preservar): grava um PDF de texto via
      `escrever_texto`, que confere o retorno e nunca deixa página em branco.
    """
    from pathlib import Path
    fp = Path(fp)
    if original_legivel(anexo_bytes):
        fp.unlink(missing_ok=True)      # cópia unida por hardlink (tools/hd2_repetidos): nunca regravar no lugar
        fp.write_bytes(anexo_bytes)
        return True
    if len((texto or "").strip()) < 15:
        return False
    doc = fitz.open()
    escrever_texto(doc, titulo, texto)
    ok = any(p.get_text().strip() for p in doc)
    if ok:
        fp.unlink(missing_ok=True)
        doc.save(str(fp))
    doc.close()
    return ok
