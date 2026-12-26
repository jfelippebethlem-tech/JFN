# -*- coding: utf-8 -*-
"""atas_julgamento — coleta as ATAS DE JULGAMENTO/SESSÃO reais do PNCP (onde vivem as PERDEDORAS).

O `/resultados` estruturado do PNCP só devolve o VENCEDOR (ordem=1); as licitantes perdedoras
(inabilitadas/desclassificadas) só existem no texto da ata de sessão / mapa de lances, publicada
como documento (arquivo) da contratação — em geral PDF, com frequência ESCANEADO (sem camada de
texto). Este coletor:

  1. varre certames de modalidade COMPETITIVA (concorrência/pregão/dispensa eletrônica com disputa);
  2. baixa só os documentos cujo título/tipo tem marcador de ATA/JULGAMENTO/SESSÃO/RESULTADO;
  3. extrai o texto (pypdf; se vier vazio = PDF escaneado → fallback OCR PyMuPDF+tesseract-por);
  4. guarda em `ata_documento` só o que tem marcador REAL de ata + ≥2 CNPJs (não boilerplate).

A tabela alimenta `rodizio_grafo.coletar_atas_do_corpus` → `conluio_qsa`/rodízio. Determinístico;
educado com a API (serial + pausa). OCR é CARO (2 vCPU) — gated: 1 doc/certame, poucas páginas,
serial; rodar em sweep de background com `limite` modesto."""
from __future__ import annotations

import asyncio
import logging
import re
import sqlite3

import requests

from compliance_agent.adaptadores import rede_segura
from compliance_agent.collectors.arquivos import abrir_banco
from compliance_agent.collectors.pncp import _get_pncp, _parse_id_pncp, _texto_de_pdf
from compliance_agent.collectors.pncp_resultados import certames_da_esfera

logger = logging.getLogger(__name__)

# título/tipo de documento que sinaliza ata de julgamento (não é edital/TR/DFD)
_RX_ATA_TITULO = re.compile(
    r"\bata\b|julgamento|sess[aã]o|resultado|mapa\s*d?e?\s*lanc|habilita[çc]|classifica[çc]", re.I)
# marcador FORTE no CONTEÚDO (mesma régua do coletor_ata) — evita edital-boilerplate. NÃO usa
# 'inabilitad'/'declarada vencedora' isolados: aparecem no próprio edital ("será inabilitado o
# licitante que…") e gerariam falso positivo. Só frases inequívocas de ata de sessão.
_RX_ATA_CONTEUDO = re.compile(
    r"ata\s+d[ae]\s+(?:sess|reuni|julgamento|realiza[çc][ãa]o\s+d[oa]\s+preg)|sess[ãa]o\s+p[úu]blica|"
    r"julgamento\s+das?\s+propostas?|mapa\s+de\s+lances|resultado\s+d[ao]\s+julgamento|"
    r"reuni[ãa]o\s+de\s+julgamento|encerrada\s+a\s+sess[ãa]o", re.I)
_RX_CNPJ = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")

_DDL = """
CREATE TABLE IF NOT EXISTS ata_documento (
    certame       TEXT NOT NULL,
    orgao_cnpj    TEXT,
    titulo        TEXT,
    fonte_texto   TEXT,              -- 'pdf' | 'ocr'
    n_cnpj        INTEGER,
    texto         TEXT,
    coletado_em   TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (certame, titulo)
)"""

# concorrência(4/5) e pregão(6/7) — modalidades com disputa e ata de sessão. Dispensa (8/12)
# raramente publica ata multi-licitante; fica fora p/ não gastar chamadas de /arquivos à toa.
_MODALIDADES_COMPETITIVAS = (4, 5, 6, 7)


# CURSOR por certame (laudo de motores 13/11/2026, 4.12): sem ele, o lote de 400 era o MESMO todo dia
# (108 de 116 rodadas com 0 atas; estatística idêntica em 11, 12 e 13/11). Todo certame examinado ganha
# `examinado_em` + motivo e sai da fila por `_REEXAME_DIAS`; falha da API (INDISPONÍVEL ≠ "sem ata") sai só
# por `_REEXAME_INDISPONIVEL_DIAS`.
_DDL_EXAME = """
CREATE TABLE IF NOT EXISTS ata_exame (
    certame       TEXT PRIMARY KEY,
    examinado_em  TEXT NOT NULL DEFAULT (datetime('now')),
    motivo        TEXT NOT NULL
)"""
_REEXAME_DIAS = 30
_REEXAME_INDISPONIVEL_DIAS = 1
_MOTIVOS_TRANSITORIOS = ("api_indisponivel", "download_falhou")


def init_schema(con: sqlite3.Connection) -> None:
    con.execute(_DDL)
    con.execute("CREATE INDEX IF NOT EXISTS ix_ata_certame ON ata_documento(certame)")
    con.execute(_DDL_EXAME)
    con.commit()


def _marcar_exame(con, certame: str, motivo: str) -> None:
    con.execute("INSERT OR REPLACE INTO ata_exame (certame, examinado_em, motivo) "
                "VALUES (?, datetime('now'), ?)", (certame, motivo))


def _motivo_do_certame(motivos: list[str]) -> str:
    """Um motivo por certame: download falho (transitório) vence tudo, até a ata gravada — a outra ata do certame
    ficaria perdida; ata gravada vence descarte de conteúdo."""
    for m in ("download_falhou", "ata_gravada"):
        if m in motivos:
            return m
    return motivos[-1] if motivos else "sem_arquivo_ata"


def linha_resumo(tot: dict) -> str:
    """Linha de resumo com carimbo `[AAAA-MM-DD HH:MM:SS]` — o `efeito` do AO VIVO só lê linha datada."""
    import time
    return f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] resumo atas: {tot}"


def _ocr_pdf(blob: bytes, max_paginas: int = 300, dpi: int = 200) -> str:
    """OCR de PDF escaneado (PyMuPDF renderiza → tesseract-por). CARO — só quando o pypdf falha. Página não lida (limite ou
    erro) sai DECLARADA no texto (26/12/2026: parava na 60 calado)."""
    try:
        import io

        import pymupdf as fitz  # PyMuPDF
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        logger.warning("OCR indisponível (dep faltando): %s", exc)
        return ""
    try:
        doc = fitz.open(stream=blob, filetype="pdf")
    except Exception as exc:
        logger.debug("PDF ilegível p/ OCR: %s", exc)
        return ""
    partes, total = [], doc.page_count
    try:
        for pg in doc[:max_paginas]:
            pix = pg.get_pixmap(dpi=dpi)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            partes.append(pytesseract.image_to_string(img, lang="por"))
    except Exception as exc:
        logger.warning("OCR parou na página %d de %d: %s", len(partes) + 1, total, exc)
    finally:
        doc.close()
    texto = "\n".join(partes)
    if texto.strip() and len(partes) < total:
        texto += f"\n\n[⚠️ OCR PARCIAL: transcritas {len(partes)} de {total} páginas deste documento. As demais NÃO foram lidas.]"
    return texto


def _extrair_texto_ata(blob: bytes, com_ocr: bool) -> tuple[str, str]:
    """(texto, fonte). pypdf primeiro; se vier pobre (<400 chars = escaneado) e com_ocr → OCR."""
    txt = _texto_de_pdf(blob)
    if len(txt.strip()) >= 400:
        return txt, "pdf"
    if com_ocr and blob[:4] == b"%PDF":
        ocr = _ocr_pdf(blob)
        if len(ocr.strip()) > len(txt.strip()):
            return ocr, "ocr"
    return txt, "pdf"


async def _certames_pendentes(con, limite: int) -> list[tuple[str, str]]:
    """Certames competitivos com vencedor conhecido e SEM ata coletada ainda.

    PRIORIZAÇÃO (2026-07-22): certames com índice ALTO/EXTREMO primeiro — é onde a família
    certame_ata mais muda a conclusão — e SÓ DEPOIS os recentes. Certame de 2026 recém-publicado
    quase nunca tem ata anexada ainda (yield 0/100 medido); começar pelos quentes rende mais."""
    init_schema(con)
    marc = ",".join("?" * len(_MODALIDADES_COMPETITIVAS))
    rows = con.execute(
        f"SELECT DISTINCT p.certame, p.orgao_cnpj, "
        f"  CASE ci.faixa WHEN 'EXTREMO' THEN 0 WHEN 'ALTO' THEN 1 ELSE 2 END AS prio "
        f"FROM pncp_resultado p LEFT JOIN certame_indice ci ON ci.certame = p.certame "
        f"WHERE p.modalidade IN ({marc}) AND p.ordem_classificacao=1 AND p.certame IS NOT NULL "
        # ata gravada só encerra o certame se foi lida inteira (antes de 25/12/2026 o PDF parava na 12ª página)
        f"AND p.certame NOT IN (SELECT certame FROM ata_exame WHERE motivo='ata_gravada' AND examinado_em >= '2026-12-25') "
        f"AND p.certame NOT IN (SELECT certame FROM ata_exame WHERE examinado_em > datetime('now', "
        f"  CASE WHEN motivo IN ({','.join('?' * len(_MOTIVOS_TRANSITORIOS))}) THEN ? ELSE ? END)) "
        f"ORDER BY prio, p.data_pub DESC",
        (*_MODALIDADES_COMPETITIVAS, *_MOTIVOS_TRANSITORIOS, f"-{_REEXAME_INDISPONIVEL_DIAS} days",
         f"-{_REEXAME_DIAS} days")).fetchall()
    # 21/11/2026: só Estado do RJ + Prefeitura do Rio (dono 19/11, filtro canônico). Antes, 323 dos 400 da
    # noite eram de outros entes (municípios do interior, federais) e o motor gravava 0 ata do escopo.
    rf, con.row_factory = con.row_factory, sqlite3.Row      # o filtro lê as colunas pelo nome
    try:
        alvo = certames_da_esfera(con, None)
    finally:
        con.row_factory = rf
    return [(r[0], r[1]) for r in rows if alvo is None or r[0] in alvo][:limite]


def _anotar(tot: dict, certame: str, titulo: str, motivo: str, teto: int = 12) -> None:
    """Guarda uma amostra dos descartes. Contador diz QUANTOS; a amostra diz O QUE consertar."""
    if len(tot["amostra_descartes"]) < teto:
        tot["amostra_descartes"].append({"certame": certame, "titulo": (titulo or "")[:90],
                                         "motivo": motivo[:240]})


async def coletar_atas_julgamento(con, limite: int = 200, com_ocr: bool = True,
                                  pausa: float = 0.3) -> dict:
    """Baixa e grava as atas de julgamento dos próximos `limite` certames competitivos pendentes.
    Só grava o documento com marcador REAL de ata no conteúdo e ≥2 CNPJs (perdedora possível)."""
    pend = await _certames_pendentes(con, limite)
    # Todo descarte é CONTADO. Antes, dois `continue` saíam sem registro — download falho e
    # "sem marcador de ata no conteúdo" —, e o resultado era `atas_gravadas: 0` sem uma linha
    # dizendo por quê. Coleta que devolve zero sem motivo é indistinguível de coleta que não rodou.
    tot = {"certames": 0, "sem_id_valido": 0, "sem_arquivo_no_pncp": 0, "com_arquivo_ata": 0,
           "download_falhou": 0, "texto_vazio": 0, "sem_marcador_conteudo": 0,
           "sem_perdedora": 0, "atas_gravadas": 0, "por_ocr": 0, "api_indisponivel": 0,
           "fila_esgotada": not pend, "amostra_descartes": []}
    if not pend:
        logger.info("atas_julgamento: fila esgotada — todo certame elegível examinado nos últimos %d dias",
                    _REEXAME_DIAS)
    for idp, ocnpj in pend:
        tot["certames"] += 1
        pr = _parse_id_pncp(idp)
        if not pr:
            tot["sem_id_valido"] += 1
            _marcar_exame(con, idp, "sem_id_valido")
            continue
        cnpj, ano, seq = pr
        meta = await _get_pncp(f"/orgaos/{cnpj}/compras/{ano}/{seq}/arquivos", {})
        if meta is None:                       # falha da API: INDISPONÍVEL, não "sem arquivo"
            tot["api_indisponivel"] += 1
            _marcar_exame(con, idp, "api_indisponivel")
            con.commit()
            continue
        arqs = meta if isinstance(meta, list) else (meta or {}).get("data", []) if meta else []
        if not arqs:
            tot["sem_arquivo_no_pncp"] += 1
        gravou_algum = False
        motivos: list[str] = [] if arqs else ["sem_arquivo_no_pncp"]
        for a in (arqs or []):
            tit = a.get("titulo") or ""
            tipo = a.get("tipoDocumentoNome") or ""
            if not (_RX_ATA_TITULO.search(tit) or _RX_ATA_TITULO.search(tipo)):
                continue
            url = a.get("url") or a.get("uri")
            if not url:
                continue
            if not gravou_algum:
                tot["com_arquivo_ata"] += 1
                gravou_algum = True
            try:
                # URL vem do JSON do PNCP (dado externo): cliente seguro anti-SSRF (O0.4)
                d = await rede_segura.obter_async(url, "pncp", timeout=60,
                                                  headers={"User-Agent": "JFN-Compliance/2.0"})
                blob = d.content if d.status_code == 200 else b""
            except (requests.RequestException, rede_segura.RedeBloqueada):
                blob = b""
            if not blob:
                tot["download_falhou"] += 1
                _anotar(tot, idp, tit, "download falhou ou 4xx/5xx no arquivo")
                motivos.append("download_falhou")
                continue
            texto, fonte = _extrair_texto_ata(blob, com_ocr)
            if not (texto or "").strip():
                tot["texto_vazio"] += 1
                _anotar(tot, idp, tit, f"PDF sem camada de texto e OCR não produziu nada "
                                       f"({len(blob) // 1024} KB, com_ocr={com_ocr})")
                motivos.append("texto_vazio")
                continue
            if not _RX_ATA_CONTEUDO.search(texto):
                # NÃO é necessariamente "não é ata": pode ser ata cujo vocabulário o regex não
                # cobre. O trecho fica na amostra para que o padrão real seja visto, não suposto.
                tot["sem_marcador_conteudo"] += 1
                _anotar(tot, idp, tit,
                        f"sem marcador de ata no conteúdo ({len(texto)} chars, fonte={fonte}): "
                        + " ".join((texto or "")[:180].split()))
                motivos.append("sem_marcador_conteudo")
                continue
            n_cnpj = len(set(re.sub(r"\D", "", m.group(0)) for m in _RX_CNPJ.finditer(texto)))
            if n_cnpj < 2:
                tot["sem_perdedora"] += 1
                _anotar(tot, idp, tit, f"ata legível com {n_cnpj} CNPJ — sem disputa registrável")
                motivos.append("sem_perdedora")
                continue                       # <2 CNPJs → sem disputa registrável
            con.execute(
                "INSERT OR REPLACE INTO ata_documento "
                "(certame, orgao_cnpj, titulo, fonte_texto, n_cnpj, texto) VALUES (?,?,?,?,?,?)",
                (idp, ocnpj, tit[:200], fonte, n_cnpj, texto[:400_000]))
            con.commit()                       # o próximo arquivo pode levar minutos de download e OCR
            tot["atas_gravadas"] += 1
            motivos.append("ata_gravada")
            if fonte == "ocr":
                tot["por_ocr"] += 1
            await asyncio.sleep(pausa)
        _marcar_exame(con, idp, _motivo_do_certame(motivos))
        con.commit()
        await asyncio.sleep(pausa)
    return tot


if __name__ == "__main__":
    import sys

    _lim = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    _con = abrir_banco()
    _con.execute("PRAGMA busy_timeout=60000")
    _r = asyncio.run(coletar_atas_julgamento(_con, limite=_lim))
    _con.close()
    print(linha_resumo(_r))
    if _r.get("fila_esgotada"):
        print("fila esgotada — nenhum certame elegível fora da janela de reexame")
