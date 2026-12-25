# -*- coding: utf-8 -*-
"""Favorecido FINAL de cada emenda — quem recebeu o dinheiro.

Fluxo (descoberto ao vivo em 2026-07-10; /emendas/documentos NÃO traz favorecido):
  1. GET /emendas/documentos/{codigoEmenda}?pagina=N → lista de documentos por fase
  2. GET /despesas/documentos/{codigoDocumento}      → codigoFavorecido + nomeFavorecido + valor

POR QUE priorizar a fase Pagamento: é o dinheiro que SAIU (regra-mãe OB=verdade);
sem pagamento, o empenho indica o destinatário pretendido. Cap de documentos por
emenda com log — truncamento silencioso é proibido (INDISPONÍVEL ≠ 0).
"""
from __future__ import annotations

import logging
import re
import time

import httpx

from .camara import _HEADERS
from .coletor import _BASE, _chave, parse_brl

logger = logging.getLogger(__name__)
_TIMEOUT = 30


def escolher_documentos(docs: list[dict], cap: int = 25) -> list[dict]:
    """Pagamentos se existirem; senão empenhos. No máximo `cap` (logando corte)."""
    pagamentos = [d for d in docs if d.get("fase") == "Pagamento"]
    escolhidos = pagamentos or [d for d in docs if d.get("fase") == "Empenho"]
    if len(escolhidos) > cap:
        logger.info("emenda com %d docs na fase escolhida; usando os %d primeiros",
                    len(escolhidos), cap)
        escolhidos = escolhidos[:cap]
    return escolhidos


def _limpa_doc(codigo: str) -> str:
    """'06.083.453/0001-05' → dígitos; CPF já vem mascarado do Portal (mantém máscara)."""
    c = (codigo or "").strip()
    if "*" in c:                      # ***.123.456-** → ***123456**
        return re.sub(r"[.\-/]", "", c)
    return re.sub(r"\D", "", c)


def parse_documento_detalhe(codigo_emenda: str, det: dict) -> dict:
    return dict(
        codigo_emenda=codigo_emenda,
        documento_favorecido=_limpa_doc(det.get("codigoFavorecido") or ""),
        nome_favorecido=(det.get("nomeFavorecido") or "").strip(),
        fase=det.get("fase"),
        documento_ref=det.get("documento"),
        valor=parse_brl(det.get("valor")),
    )


def _get(cli: httpx.Client, url: str, params: dict | None = None):
    """GET com tratamento de 429 (espera) e retry de transporte."""
    for i in range(4):
        try:
            r = cli.get(url, params=params)
        except httpx.TransportError:
            time.sleep(10 * (i + 1))
            continue
        if r.status_code == 429:
            time.sleep(30)
            continue
        return r
    return None


def coletar_favorecidos(con, chave: str | None = None, pausa: float = 1.0,
                        max_emendas: int | None = None, cap_docs: int = 25,
                        orcamento_s: float | None = None) -> dict:
    """Para cada emenda nunca lida por inteiro ou cujo pago/empenhado mudou desde a leitura (maior pago primeiro):
    lista documentos → detalha os que a base ainda não tem → grava emenda_favorecidos.

    `cap_docs` é o teto de documentos NOVOS por emenda e rodada: o que sobra fica devido (`completa=0`) e entra na
    próxima. Antes o teto era definitivo (247 emendas com exatos 25) e um favorecido gravado aposentava a emenda.

    ``orcamento_s``: teto de tempo — encerra LIMPO ao estourar (retomada é idempotente:
    pend = left join null). Sem teto, 488 emendas × ~25 docs × pausa estoura o
    TimeoutStartSec do systemd e o processo morre no meio (lição 2026-07-13)."""
    chave = chave or _chave()
    if not chave:
        return {"verificado": False, "emendas": 0, "favorecidos": 0, "motivo": "sem chave"}
    con.execute("create table if not exists emenda_lida (codigo_emenda text primary key, lida_em text, "
                "completa integer not null, pago real, empenhado real, resto_pago real)")
    pend = [r[0] for r in con.execute(
        """select e.codigo from emendas e
           left join emenda_lida l on l.codigo_emenda = e.codigo
           where (e.pago > 0 or e.empenhado > 0)
             and (l.codigo_emenda is null or l.completa = 0 or l.pago is not e.pago or l.empenhado is not e.empenhado
                  or l.resto_pago is not e.resto_pago)
           order by l.completa is not null, e.pago desc, e.empenhado desc""").fetchall()]
    if max_emendas:
        pend = pend[:max_emendas]
    tot = devidas = 0
    t0 = time.monotonic()
    parcial = False
    with httpx.Client(timeout=_TIMEOUT, headers={**_HEADERS, "chave-api-dados": chave}) as cli:
        for i_em, cod in enumerate(pend, 1):
            if orcamento_s and time.monotonic() - t0 > orcamento_s:
                parcial = True
                logger.warning("favorecidos: orçamento de %.0fs estourou em %d/%d emendas — encerrando limpo (retomada continua de onde parou)", orcamento_s, i_em - 1, len(pend))
                break
            if i_em % 20 == 0:
                print(f"  favorecidos: {i_em}/{len(pend)} emendas ({tot} gravados)", flush=True)
            docs: list[dict] = []
            inteira = True                 # página ou detalhe que falhou deixa a emenda devida
            pagina = 1
            while True:
                r = _get(cli, f"{_BASE}/emendas/documentos/{cod}", {"pagina": pagina})
                if r is None or r.status_code != 200:
                    inteira = False
                    break
                try:
                    pagina_docs = r.json()
                except ValueError:  # 200 com corpo não-JSON (HTML de erro do Portal) — lição 2026-07-16
                    logger.warning("favorecidos: resposta não-JSON p/ emenda %s pág %s — pulando", cod, pagina)
                    inteira = False
                    break
                if not pagina_docs:
                    break
                docs.extend(pagina_docs)
                pagina += 1
                time.sleep(pausa)
            sabidos = {r[0] for r in con.execute(
                "select documento_ref from emenda_favorecidos where codigo_emenda=?", (cod,))}
            # passou de empenhada a paga: os dois juntos somariam o mesmo dinheiro duas vezes
            virou_paga = inteira and any(d.get("fase") == "Pagamento" for d in docs)
            linhas: list[dict] = []        # a rede toda antes; a transação dura só a escrita
            novos = [d for d in escolher_documentos(docs, cap=len(docs)) if d["codigoDocumento"] not in sabidos]
            inteira = inteira and len(novos) <= cap_docs
            for d in novos[:cap_docs]:
                rd = _get(cli, f"{_BASE}/despesas/documentos/{d['codigoDocumento']}")
                time.sleep(pausa)
                if rd is None or rd.status_code != 200:
                    inteira = False
                    continue
                try:
                    det = rd.json()
                except ValueError:
                    logger.warning("favorecidos: detalhe não-JSON p/ doc %s — pulando", d.get("codigoDocumento"))
                    inteira = False
                    continue
                row = parse_documento_detalhe(cod, det)
                if not row["documento_favorecido"]:
                    continue
                linhas.append(row)
            if virou_paga:
                con.execute("delete from emenda_favorecidos where codigo_emenda=? and fase='Empenho'", (cod,))
            con.executemany(
                """INSERT OR IGNORE INTO emenda_favorecidos
                     (codigo_emenda, documento_favorecido, nome_favorecido,
                      fase, documento_ref, valor)
                   VALUES (:codigo_emenda,:documento_favorecido,:nome_favorecido,
                           :fase,:documento_ref,:valor)""", linhas)
            tot += len(linhas)
            devidas += not inteira
            con.execute("insert or replace into emenda_lida select codigo, datetime('now'), ?, pago, empenhado, resto_pago "
                        "from emendas where codigo=?", (int(inteira), cod))
            con.commit()
    return {"verificado": True, "emendas": len(pend), "favorecidos": tot,
            "devidas": devidas, "parcial": parcial, "motivo": None}
