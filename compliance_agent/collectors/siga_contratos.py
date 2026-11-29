# -*- coding: utf-8 -*-
"""Contratos do SIGA (Sistema Integrado de Gestão de Aquisições do RJ) — dados abertos, 2011 em diante.

Fonte: dataset `contratos_siga` da SEPLAG no portal dadosabertos.rj.gov.br, arquivo
https://www.compras.rj.gov.br/siga/imagens/CONTRATOS.CSV (latin-1, `;`, cabeçalho na 1ª linha, extração diária).
É a MESMA origem dos contratos do TCE-RJ (`contratos_tcerj`, API só de 2023 em diante): medido em 29/11/2026,
40.651 de 40.818 contratos do TCE (99,6%) batem número, processo e valor; a diferença são cancelados em que o SIGA
apaga o processo. Daqui sai o recorte por governo antes de 2023 (Pezão, Witzel, Castro 2020–2022).

Vazio na fonte fica None (desconhecido ≠ zero). A tabela é `contratos_siga`; `contratos_tcerj` não é tocada.

    python -m compliance_agent.collectors.siga_contratos --baixar --ingerir
    python -m compliance_agent.collectors.siga_contratos --conferir
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from compliance_agent.collectors.arquivos import abrir_banco, gravar_atomico
from compliance_agent.collectors.formato import so_digitos, valor_br_ou_ponto

URL = "https://www.compras.rj.gov.br/siga/imagens/CONTRATOS.CSV"
BRUTO = Path(__file__).resolve().parents[2] / "data" / "brutos" / "siga_contratos" / "CONTRATOS.CSV"

COLUNAS = ("codigo", "contratacao", "status", "data_contratacao", "ano_contratacao", "unidade", "id_ug", "cod_ug",
           "processo", "sei_norm", "objeto", "tipo_aquisicao", "criterio_julgamento", "vig_inicio", "vig_fim",
           "fornecedor", "cnpj", "valor_contrato", "valor_empenhado", "valor_liquidado", "valor_pago",
           "data_public_doerj", "regime", "url_pncp", "data_assinatura", "emergencial", "data_extracao", "ingerido_em")
_DDL = (f"CREATE TABLE IF NOT EXISTS contratos_siga ({', '.join(c + (' TEXT PRIMARY KEY' if c == 'codigo' else '') for c in COLUNAS)})",
        "CREATE INDEX IF NOT EXISTS ix_siga_ano ON contratos_siga(ano_contratacao)",
        "CREATE INDEX IF NOT EXISTS ix_siga_cnpj ON contratos_siga(cnpj)",
        "CREATE INDEX IF NOT EXISTS ix_siga_sei ON contratos_siga(sei_norm)",
        "CREATE INDEX IF NOT EXISTS ix_siga_ug ON contratos_siga(cod_ug)")


def _data(v) -> str | None:
    """'03/02/2017' → '2017-02-03'; vazio ou fora do formato → None."""
    s = (v or "").strip()
    try:
        return datetime.strptime(s, "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def _txt(v) -> str | None:
    s = (v or "").strip()
    return s or None


def _valor(v):
    return valor_br_ou_ponto(v) if (v or "").strip() else None


def ler(arquivo) -> "iter[dict]":
    """Linhas do CSV (caminho ou objeto de texto) → registros normalizados."""
    f = open(arquivo, encoding="latin1", newline="") if isinstance(arquivo, (str, Path)) else arquivo
    try:
        for r in csv.DictReader(f, delimiter=";"):
            r = {k.strip(): v for k, v in r.items() if k}
            dc = _data(r.get("Data Contratação"))
            proc = (r.get("Processo") or "").strip()
            yield {"codigo": r["Código do Contrato"].strip(), "contratacao": _txt(r.get("Contratação")),
                   "status": _txt(r.get("Status Contratação")), "data_contratacao": dc,
                   "ano_contratacao": int(dc[:4]) if dc else None, "unidade": _txt(r.get("Unidade")),
                   "id_ug": _txt(r.get("IDUG")), "cod_ug": _txt(r.get("CodUG")), "processo": proc or None,
                   "sei_norm": re.sub(r"\D", "", proc) or None, "objeto": _txt(r.get("Objeto")),
                   "tipo_aquisicao": _txt(r.get("Tipo de Aquisição")),
                   "criterio_julgamento": _txt(r.get("Critério de Julgamento")),
                   "vig_inicio": _data(r.get("Data Início Vigência")), "vig_fim": _data(r.get("Data Fim Vigência")),
                   "fornecedor": _txt(r.get("Fornecedor")), "cnpj": so_digitos(r.get("CPF/CNPJ")) or None,
                   "valor_contrato": _valor(r.get("Valor Total Contrato/Valor Estimado para Contratação (R$)")),
                   "valor_empenhado": _valor(r.get("Valor Total Empenhado (R$)")),
                   "valor_liquidado": _valor(r.get("Valor Total Liquidado (R$)")),
                   "valor_pago": _valor(r.get("Valor Total Pago (R$)")),
                   "data_public_doerj": _data(r.get("Data Public DEORJ")), "regime": _txt(r.get("regimejuridico")),
                   "url_pncp": _txt(r.get("URL PNCP")), "data_assinatura": _data(r.get("DATA_ASSINATURA")),
                   "emergencial": {"S": 1, "N": 0}.get((r.get("EMERGENCIAL") or "").strip().upper()),
                   "data_extracao": _data(r.get("data_extracao"))}
    finally:
        if isinstance(arquivo, (str, Path)):
            f.close()


def baixar(destino: Path = BRUTO) -> Path:
    import httpx
    r = httpx.get(URL, timeout=900, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    if not r.content.startswith("Código do Contrato".encode("latin1")):
        raise RuntimeError("SIGA: o arquivo baixado não começa pelo cabeçalho esperado (página de erro?)")
    gravar_atomico(destino, r.content)
    return destino


def ingerir(arquivo=BRUTO, db=None) -> int:
    con = abrir_banco(db) if db is None else sqlite3.connect(db, timeout=60)
    agora = datetime.now().isoformat(timespec="seconds")
    try:
        for s in _DDL:
            con.execute(s)
        n = 0
        with con:
            lote = []
            for r in ler(arquivo):
                lote.append(tuple(r.get(c) for c in COLUNAS[:-1]) + (agora,))
                if len(lote) >= 5000:
                    con.executemany(f"INSERT OR REPLACE INTO contratos_siga VALUES ({','.join('?' * len(COLUNAS))})", lote)
                    n += len(lote); lote = []
            con.executemany(f"INSERT OR REPLACE INTO contratos_siga VALUES ({','.join('?' * len(COLUNAS))})", lote)
            n += len(lote)
        return n
    finally:
        con.close()


def conferir_tcerj(db=None) -> dict:
    """Controle positivo: o contrato do TCE-RJ (2023+) tem de estar no SIGA com o mesmo processo e valor."""
    con = abrir_banco(db) if db is None else sqlite3.connect(db, timeout=60)
    try:
        siga = {c: (p, v) for c, p, v in con.execute("SELECT contratacao, processo, valor_contrato FROM contratos_siga")}
        r = {"tcerj": 0, "iguais": 0, "diferentes": 0, "ausentes_no_siga": 0}
        for nc, p, v in con.execute("SELECT num_contratacao, processo, valor_contrato FROM contratos_tcerj"):
            r["tcerj"] += 1
            s = siga.get(str(nc).strip())
            if s is None:
                r["ausentes_no_siga"] += 1
            elif s[0] == p and s[1] is not None and v is not None and abs(s[1] - v) < 0.01:
                r["iguais"] += 1
            else:
                r["diferentes"] += 1
        return r
    finally:
        con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--baixar", action="store_true")
    ap.add_argument("--ingerir", action="store_true")
    ap.add_argument("--conferir", action="store_true")
    ap.add_argument("--arquivo", default=str(BRUTO))
    a = ap.parse_args()
    if a.baixar:
        print("baixado:", baixar(Path(a.arquivo)))
    if a.ingerir:
        print("ingeridos:", ingerir(a.arquivo))
    if a.conferir:
        print(conferir_tcerj())
