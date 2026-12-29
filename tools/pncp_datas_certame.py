# -*- coding: utf-8 -*-
"""Datas do certame do Estado no PNCP — insumo da lacuna 4.2 (`docs/TIPOLOGIAS-CORRUPCAO-E-DETECCAO.md`, 5/12/2026).

Para cada compra do Estado do RJ e da Prefeitura do Rio que a casa já conhece (`pncp_resultado.certame`, formato `<cnpj>-<n>-<seq>/<ano>`),
busca na API de CONSULTA do PNCP (`/orgaos/{cnpj}/compras/{ano}/{seq}`) as datas que a casa não tinha: publicação
no PNCP, abertura e encerramento do recebimento de propostas, processo, modalidade, situação e unidade.

Grava em `pncp_certame_datas` (compliance.db). Retomável: compra já gravada com estado 'ok' não é pedida de novo;
'erro' é retentada na próxima rodada. 204/404/410 do PNCP = 'ausente' (410 = publicação excluída no PNCP, medido 06/12/2026 nos 51 que sobraram) (fato da fonte, não falha). 5xx/rede = 'erro'
(INDISPONÍVEL ≠ «sem data»). Ritmo: 1 requisição por segundo (API pública, sem login).

    python -m tools.pncp_datas_certame [--limite N] [--minutos N] [--so-estado] [--ensaio]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent.parent
DB = RAIZ / "data" / "compliance.db"
URL = "https://pncp.gov.br/api/consulta/v1/orgaos/{cnpj}/compras/{ano}/{seq}"
INTERVALO_S = 1.0
TENTATIVAS_429 = 4
CNPJ_PREFEITURA = "42498733000148"
ID = re.compile(r"^(\d{14})-\d+-(\d+)/(\d{4})$")

DDL = """CREATE TABLE IF NOT EXISTS pncp_certame_datas (
    certame TEXT PRIMARY KEY, estado TEXT NOT NULL, http INTEGER, processo TEXT, modalidade_id INTEGER,
    modalidade TEXT, situacao TEXT, unidade_codigo TEXT, unidade TEXT, objeto TEXT, srp INTEGER,
    data_publicacao TEXT, data_abertura TEXT, data_encerramento TEXT, valor_estimado REAL,
    amparo_legal TEXT, coletado_em TEXT NOT NULL)"""


def partes(certame: str) -> tuple[str, int, int] | None:
    m = ID.match(certame or "")
    return (m.group(1), int(m.group(3)), int(m.group(2))) if m else None


def linha(certame: str, http: int, d: dict | None) -> tuple:
    agora = datetime.now().isoformat(timespec="seconds")
    if not d:
        return (certame, "ausente" if http in (204, 404, 410) else "erro", http) + (None,) * 13 + (agora,)
    uni = d.get("unidadeOrgao") or {}
    amp = d.get("amparoLegal") or {}
    return (certame, "ok", http, d.get("processo"), d.get("modalidadeId"), d.get("modalidadeNome"),
            d.get("situacaoCompraNome"), uni.get("codigoUnidade"), uni.get("nomeUnidade"),
            (d.get("objetoCompra") or "")[:500], int(bool(d.get("srp"))), d.get("dataPublicacaoPncp"),
            d.get("dataAberturaProposta"), d.get("dataEncerramentoProposta"), d.get("valorTotalEstimado"),
            amp.get("nome") or amp.get("descricao"), agora)


def pendentes(con: sqlite3.Connection, so_estado: bool = False) -> list[str]:
    """Estado inteiro (Executivo, Assembleia, Tribunais, MP…) antes da Prefeitura do Rio: até 25/12/2026 só o CNPJ do Executivo entrava,
    e nenhuma rotina rodava isto desde 6/12. 29/12/2026: a lista saía só de `pncp_resultado`; os 860 certames SEM resultado publicado (os que o
    índice deixa INDETERMINADO) nunca eram pedidos, e sem o processo os autos deles não eram lidos. Vão na frente: são os que não têm nada."""
    from compliance_agent.collectors.pncp_resultados import certames_das_esferas
    feitos = {r[0] for r in con.execute("SELECT certame FROM pncp_certame_datas WHERE estado IN ('ok', 'ausente')")}
    fabrica, con.row_factory = con.row_factory, sqlite3.Row
    try:
        por_esfera = [sorted(certames_das_esferas(con, {e}) or ()) for e in ("estado", "prefeitura")]
    finally:
        con.row_factory = fabrica
    try:
        sem_nota = [r[0] for r in con.execute("SELECT certame FROM certame_indice WHERE faixa = 'INDETERMINADO' ORDER BY certame")]
    except sqlite3.OperationalError:            # base sem o índice ainda
        sem_nota = []
    if so_estado:                               # dono, 29/12/2026: contratos da Prefeitura do Rio fora de todas as filas por enquanto
        da_prefeitura = {CNPJ_PREFEITURA, *(c[:14] for c in por_esfera.pop())}
        sem_nota = [c for c in sem_nota if c[:14] not in da_prefeitura]
    return [c for c in dict.fromkeys([*sem_nota, *(c for lista in por_esfera for c in lista)]) if c not in feitos and partes(c)]


def buscar(certame: str, sessao=requests, espera=time.sleep) -> tuple[int, dict | None]:
    """429 = o PNCP pedindo para esperar (25/12/2026: 20 seguidos pararam a coleta com 2.594 compras na fila): espera e pede de novo."""
    cnpj, ano, seq = partes(certame)
    for n in range(TENTATIVAS_429 + 1):
        try:
            r = sessao.get(URL.format(cnpj=cnpj, ano=ano, seq=seq), timeout=60,
                           headers={"User-Agent": "JFN-Compliance/2.0"})
        except requests.RequestException:
            return 0, None
        if r.status_code != 429 or n == TENTATIVAS_429:
            break
        espera(min(15.0 * 2 ** n, 120.0))
    if r.status_code == 200:
        try:
            return 200, r.json()
        except ValueError:                      # 200 com corpo que não é JSON (página de erro) = erro, não dado
            return 200, None
    return r.status_code, None


def gravar(con, ln: tuple, tentativas: int = 6, espera=time.sleep) -> bool:
    """Grava uma linha; trava do compliance.db (outro escritor > 60 s) espera e tenta de novo. Trava persistente
    devolve False e a compra fica para a próxima rodada — antes derrubava a coleta inteira (5/12 18h, 1.811 pendentes)."""
    for _ in range(tentativas):
        try:
            con.execute("INSERT OR REPLACE INTO pncp_certame_datas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ln)
            con.commit()
            return True
        except sqlite3.OperationalError as e:
            if "locked" not in str(e):
                raise
            espera(30)
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limite", type=int, default=0)
    ap.add_argument("--minutos", type=float, default=0, help="depois disso não pede outra compra (o PNCP lento gastava a rotina inteira)")
    ap.add_argument("--so-estado", action="store_true", help="deixa os certames da Prefeitura do Rio para depois")
    ap.add_argument("--ensaio", action="store_true", help="só conta o que falta")
    a = ap.parse_args(argv)
    con = sqlite3.connect(DB, timeout=60)
    con.execute(DDL)
    fila = pendentes(con, a.so_estado)
    if a.limite:
        fila = fila[:a.limite]
    if a.ensaio:
        print(json.dumps({"pendentes": len(fila)}))
        return 0
    cont = {"ok": 0, "ausente": 0, "erro": 0}
    erros_seguidos = 0
    inicio = time.monotonic()
    for c in fila:
        if a.minutos and time.monotonic() - inicio >= a.minutos * 60:
            cont["parou"] = f"{a.minutos:g} min gastos: o resto fica para a próxima rodada"
            break
        http, d = buscar(c)
        ln = linha(c, http, d)
        if not gravar(con, ln):     # commit por linha (5/12: commit a cada 50 segurava a trava ~50 s)
            cont["trava"] = cont.get("trava", 0) + 1
            continue
        cont[ln[1]] += 1
        erros_seguidos = erros_seguidos + 1 if ln[1] == "erro" else 0
        if erros_seguidos >= 20:                # fonte fora do ar: para e deixa o resto para a próxima rodada
            cont["parou"] = f"20 erros seguidos (último HTTP {http}) — PNCP INDISPONÍVEL, retomar depois"
            break
        time.sleep(INTERVALO_S)
    con.commit()
    print(json.dumps({"pedidos": sum(v for k, v in cont.items() if k not in ("parou", "trava")), **cont}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
