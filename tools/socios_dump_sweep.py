#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""socios_dump_sweep — indexa o QSA REAL dos NOSSOS fornecedores a partir do dump de Sócios da Receita
(Dados Abertos CNPJ), VM-safe por STREAMING (lê linha-a-linha do ZIP via `unzip -p`, NUNCA carrega tudo).

POR QUÊ (vs `enriquecer_socios_ob` que usa BrasilAPI por-CNPJ): o dump é a FONTE MAIS COMPLETA e oficial do
QSA, inclui DIRETORES/PRESIDENTES de associações (qualif. 16/10/05/49...) — que aqui NÃO são descartados. A
tabela `socios_fornecedor` (que rede, grafo e conflito consomem) acompanha esta foto ao fim da carga (`acompanhar_receita`);
`socios_receita` é a fonte preferencial do dump e habilita a REDE (pessoas ligando ≥2 fornecedores nossos).

Formato Socios CSV (`;`-delim, latin1, SEM header):
  col1=CNPJ_BÁSICO(8) col2=ident(1=PJ,2=PF,3=estrang) col3=NOME col4=CPF_CNPJ_SÓCIO(PF mascarado ***NNNNNN**)
  col5=QUALIF(cód: 16=Presidente,10=Diretor,05=Administrador,49=Sócio-Adm) col6=data_entrada col11=faixa_etária
LGPD: CPF de PF já vem MASCARADO no dump — mantemos assim, nunca desmascarar.

Uso:
  PYTHONPATH=. .venv/bin/python -m tools.socios_dump_sweep            # indexa todos os Socios*.zip
  PYTHONPATH=. .venv/bin/python -m tools.socios_dump_sweep --rede     # (re)materializa só o cruzamento
"""
from __future__ import annotations

import sys
import argparse
import os
import sqlite3
import subprocess
import time
from pathlib import Path

from compliance_agent.collectors.arquivos import gravar_atomico
from compliance_agent.cruzamentos_intel import _ob_paga
from compliance_agent.osint.historico_societario import _com_espera, normalizar_doc_socio
from compliance_agent.osint.historico_societario import nome_norm as _norm
from compliance_agent.rede_societaria import acompanhar_receita
from tools.receita_dump import conectar, zip_ok

_REPO = Path(__file__).resolve().parent.parent
_DB = _REPO / "data" / "compliance.db"
_DUMP = _REPO / "data" / "receita_dump"
_RAIZES = _DUMP / "_nossas_raizes.txt"

# códigos de qualificação -> texto (subset relevante; resto vem do Qualificacoes.csv se disponível)
_QUALIF_FALLBACK = {
    "05": "Administrador", "08": "Conselheiro de Administração", "10": "Diretor",
    "16": "Presidente", "49": "Sócio-Administrador", "22": "Sócio", "65": "Titular Pessoa Física",
}


def _carregar_qualif() -> dict[str, str]:
    """Lê Qualificacoes.zip se existir (latin1, `cod;texto`); senão usa fallback."""
    m = dict(_QUALIF_FALLBACK)
    zq = _DUMP / "Qualificacoes.zip"
    if zq.exists():
        try:
            out = subprocess.run(["unzip", "-p", str(zq)], capture_output=True, timeout=30).stdout
            for ln in out.decode("latin1").splitlines():
                p = ln.replace('"', "").split(";")
                if len(p) >= 2 and p[0].strip().isdigit():
                    m[p[0].strip().zfill(2)] = p[1].strip()
        except Exception as exc:  # tabela auxiliar ilegível: o mapa sai sem ela, mas fica o rastro
            print(f"[socios_dump_sweep] tabela auxiliar ilegível: {str(exc)[:120]}", file=sys.stderr)
    return m


# De onde sai «empresa nossa»: quem recebeu do Estado, tem contrato ou venceu certame.
_FONTES_DE_RAIZ = (("favorecido_resumo", "favorecido_cpf"), ("contratos_siga", "cnpj"), ("contratos_tcerj", "cnpj"),
                   ("contrato_siafe", "contratado"), ("pncp_resultado", "fornecedor_cnpj"), ("socios_fornecedor", "cnpj"))


def atualizar_raizes(con: sqlite3.Connection) -> set[str]:
    """Soma à lista as empresas que apareceram desde a última carga e devolve as novas. Até 29/12/2026 a lista era um arquivo
    de 29/07 que nenhum código gerava: 1.206 empresas pagas pelo Estado nunca entraram no quadro de sócios."""
    velhas = _carregar_raizes() if _RAIZES.exists() else set()
    novas: set[str] = set()
    for tabela, coluna in _FONTES_DE_RAIZ:
        try:
            for (v,) in con.execute(f"SELECT DISTINCT {coluna} FROM {tabela}"):
                d = "".join(ch for ch in str(v or "") if ch.isdigit())
                if len(d) == 14:
                    novas.add(d[:8])
        except sqlite3.OperationalError as exc:
            print(f"[raizes] {tabela}: {str(exc)[:80]}", file=sys.stderr)
    novas -= velhas
    if novas:
        gravar_atomico(_RAIZES, "\n".join(sorted(velhas | novas)) + "\n")
    print(f"[raizes] {len(velhas):,} na lista, {len(novas):,} novas", flush=True)
    return novas


def completar(mes: str) -> int:
    """Traz do arquivo completo guardado (`socios_full.csv.zst`, do mesmo mês) os sócios das empresas que não estão na foto."""
    con = conectar(_DB)
    try:
        atualizar_raizes(con)
        foto = {r[0] for r in con.execute("SELECT DISTINCT fonte_mes FROM socios_receita")}
        if foto != {mes}:
            raise SystemExit(f"[completar] a foto é de {sorted(foto)}, não de {mes}")
        faltam = _carregar_raizes() - {r[0] for r in con.execute("SELECT DISTINCT cnpj_basico FROM socios_receita")}
        qualif = _carregar_qualif() | dict(con.execute(
            "SELECT DISTINCT qualificacao_cod, qualificacao_txt FROM socios_receita WHERE qualificacao_txt<>''"))
        linhas = []
        with subprocess.Popen(["zstdcat", str(_DUMP / "socios_full.csv.zst")], stdout=subprocess.PIPE, bufsize=1 << 20) as proc:
            for raw in proc.stdout:
                if raw[1:9].decode("latin1") in faltam:
                    c = [x.strip('"') for x in raw.decode("latin1").rstrip("\r\n").split(";")]
                    cod = c[4].zfill(2) if c[4] else ""
                    linhas.append((c[0], c[1], c[2], _norm(c[2]), normalizar_doc_socio(c[1], c[3]), cod, qualif.get(cod, ""), "", "", mes))
        if proc.returncode:
            raise SystemExit("[completar] o arquivo completo não pôde ser lido até o fim: nada gravado")

        def gravar():
            with con:
                con.executemany(f"INSERT OR IGNORE INTO socios_receita ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?,?)", linhas)
        _com_espera(gravar, rotulo="completar socios_receita")
        print(f"[completar] {len(faltam):,} empresas fora da foto, {len({x[0] for x in linhas}):,} com sócio, "
              f"{len(linhas):,} linhas", flush=True)
        return len(linhas)
    finally:
        con.close()


def _carregar_raizes() -> set[str]:
    if not _RAIZES.exists():
        raise SystemExit(f"raizes não geradas: {_RAIZES} (rode o passo de extração)")
    return {ln.strip() for ln in _RAIZES.read_text().splitlines() if ln.strip().isdigit()}


_DDL = """
CREATE TABLE IF NOT EXISTS socios_receita (
    cnpj_basico     TEXT NOT NULL,
    ident           TEXT,            -- 1=PJ 2=PF 3=estrangeiro
    nome_socio      TEXT,
    nome_norm       TEXT,
    doc_socio       TEXT,            -- PF mascarado ***NNNNNN** ; PJ = raiz (8)
    qualificacao_cod TEXT,
    qualificacao_txt TEXT,
    data_entrada    TEXT,
    faixa_etaria    TEXT,
    fonte_mes       TEXT,
    PRIMARY KEY (cnpj_basico, nome_norm, doc_socio, qualificacao_cod)
)
"""
# Carga em tabela de trabalho e TROCA numa transação só: a foto anterior sai inteira (ex-sócio não
# fica para sempre, o que o INSERT OR IGNORE por cima fazia) e falha no meio não deixa a tabela vazia.
_CARGA = "_socios_receita_carga"
_COLS = ("cnpj_basico,ident,nome_socio,nome_norm,doc_socio,qualificacao_cod,qualificacao_txt,"
         "data_entrada,faixa_etaria,fonte_mes")

_IDX = [
    "CREATE INDEX IF NOT EXISTS ix_socrec_cnpj ON socios_receita(cnpj_basico)",
    "CREATE INDEX IF NOT EXISTS ix_socrec_nome ON socios_receita(nome_norm)",
    "CREATE INDEX IF NOT EXISTS ix_socrec_doc  ON socios_receita(doc_socio)",
]


def _guarda_recursos() -> None:
    from tools.freio_carga import esperar_folga
    esperar_folga("socrec")


def indexar(mes: str) -> None:
    """Reconstrói `socios_receita` com a foto do mês `mes` (o mês que foi de fato baixado)."""
    con = conectar(_DB)
    atualizar_raizes(con)
    raizes = _carregar_raizes()
    qualif = _carregar_qualif()
    con.execute(_DDL)
    for ddl in _IDX:
        con.execute(ddl)
    con.execute(f"DROP TABLE IF EXISTS {_CARGA}")
    con.execute(_DDL.replace("socios_receita", _CARGA, 1))
    con.commit()

    zips = sorted(_DUMP.glob("Socios*.zip"))
    if not zips:
        raise SystemExit(f"nenhum Socios*.zip em {_DUMP}")
    print(f"[socrec] {len(zips)} zips | {len(raizes)} raízes nossas", flush=True)

    t0 = time.time()
    total_lidas = 0
    total_match = 0
    for zf in zips:
        if not zip_ok(zf):
            # pular um zip e trocar a foto seria publicar um QSA parcial como se fosse o do mês
            con.execute(f"DROP TABLE IF EXISTS {_CARGA}")
            con.commit()
            con.close()
            raise SystemExit(f"[socrec] {zf.name} incompleto/inválido — foto anterior PRESERVADA")
        _guarda_recursos()
        lidas, match = _stream_zip(zf, raizes, qualif, con, mes, tabela=_CARGA)
        total_lidas += lidas
        total_match += match
        print(f"[socrec] {zf.name}: lidas={lidas:,} match={match:,} "
              f"| acum match={total_match:,} | {time.time()-t0:.0f}s", flush=True)
    con.commit()
    n_carga = con.execute(f"SELECT COUNT(*) FROM {_CARGA}").fetchone()[0]
    if n_carga == 0:
        con.execute(f"DROP TABLE IF EXISTS {_CARGA}")
        con.commit()
        con.close()
        raise SystemExit("[socrec] carga VAZIA (nenhuma raiz nossa casou) — foto anterior PRESERVADA")

    def _trocar():
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM socios_receita")
            con.execute(f"INSERT INTO socios_receita ({_COLS}) SELECT {_COLS} FROM {_CARGA}")
            con.execute(f"DROP TABLE {_CARGA}")
            con.commit()
        except sqlite3.Error:
            con.rollback()
            raise
    _com_espera(_trocar, rotulo="troca da foto de socios_receita")
    n = con.execute("SELECT COUNT(*) FROM socios_receita").fetchone()[0]
    nf = con.execute("SELECT COUNT(DISTINCT cnpj_basico) FROM socios_receita").fetchone()[0]
    print(f"[socrec] CONCLUÍDO: {total_lidas:,} linhas lidas | {n:,} sócios | "
          f"{nf:,} fornecedores nossos c/ QSA | {time.time()-t0:.0f}s", flush=True)
    con.close()


def _stream_zip(zf: Path, raizes: set[str], qualif: dict, con: sqlite3.Connection, mes: str,
                tabela: str = "socios_receita"):
    """Stream linha-a-linha do ZIP; insere só linhas cujo CNPJ_BÁSICO ∈ raízes nossas."""
    proc = subprocess.Popen(["unzip", "-p", str(zf)], stdout=subprocess.PIPE, bufsize=1 << 20)
    lidas = match = 0
    buf = []
    BATCH = 5000
    sql = (f"INSERT OR IGNORE INTO {tabela}(cnpj_basico,ident,nome_socio,nome_norm,doc_socio,"
           "qualificacao_cod,qualificacao_txt,data_entrada,faixa_etaria,fonte_mes) "
           "VALUES (?,?,?,?,?,?,?,?,?,?)")
    try:
        for raw in proc.stdout:
            lidas += 1
            # raiz são os 8 primeiros chars úteis; checa barato antes de decodificar tudo
            # linha começa com  "12345678";...  -> raiz nos chars 1..9
            if raw[:1] != b'"':
                continue
            raiz = raw[1:9].decode("latin1", "ignore")
            if raiz not in raizes:
                continue
            ln = raw.decode("latin1", "ignore").rstrip("\r\n")
            p = [c.strip('"') for c in ln.split(";")]
            if len(p) < 6:
                continue
            cod = (p[4] or "").zfill(2) if p[4] else ""
            buf.append((
                p[0], p[1], p[2], _norm(p[2]), normalizar_doc_socio(p[1], p[3]), cod, qualif.get(cod, ""),
                p[5], p[10] if len(p) > 10 else "", mes,
            ))
            match += 1
            if len(buf) >= BATCH:
                con.executemany(sql, buf)
                con.commit()
                buf.clear()
        if buf:
            con.executemany(sql, buf)
            con.commit()
    finally:
        proc.stdout.close()
        proc.wait()
    return lidas, match


def materializar_rede(con: sqlite3.Connection | None = None) -> None:
    """rede_socios_fornecedores: pessoas (nome+doc) que aparecem em ≥2 fornecedores NOSSOS.
    Casa por nome_norm + doc_socio (doc mascarado já desambigua homônimo pelos 6 díg do CPF)."""
    own = con is None
    if con is None:
        con = conectar(_DB)
    # o objeto pode existir como VIEW ou TABLE (estados históricos do DB);
    # DROP do tipo errado é OperationalError no SQLite — tentar ambos
    for _stmt in ("DROP VIEW IF EXISTS rede_socios_fornecedores",
                  "DROP TABLE IF EXISTS rede_socios_fornecedores"):
        try:
            con.execute(_stmt)
        except sqlite3.OperationalError:
            pass
    con.execute("DROP TABLE IF EXISTS _receb_raiz")
    con.execute("DROP TABLE IF EXISTS _pessoa_raiz")
    # total recebido por raiz — OB paga do SIAFE pela régua da casa (`_ob_paga`), nunca o espelho TFE. O SIAFE da
    # casa cobre 2021+: é PISO para quem também recebeu em 2019–2020. Materializado p/ join eficiente.
    con.execute(f"""
        CREATE TEMP TABLE _receb_raiz AS
        SELECT substr(o.credor,1,8) AS raiz, SUM(o.valor) AS total
        FROM ob_orcamentaria_siafe o
        WHERE length(o.credor)=14 AND o.credor NOT GLOB '*[^0-9]*' AND {_ob_paga(con, 'o')}
        GROUP BY substr(o.credor,1,8)
    """)
    con.execute("CREATE INDEX _ix_receb ON _receb_raiz(raiz)")
    # junção pessoa×raiz só para pessoas que ligam ≥2 fornecedores (filtro 1º, barato)
    con.execute("""
        CREATE TEMP TABLE _pessoa_raiz AS
        SELECT s.nome_norm, s.doc_socio, s.cnpj_basico
        FROM socios_receita s
        JOIN (
            SELECT nome_norm, doc_socio
            FROM socios_receita
            WHERE nome_norm <> '' AND doc_socio <> ''
            GROUP BY nome_norm, doc_socio
            HAVING COUNT(DISTINCT cnpj_basico) >= 2
        ) f ON f.nome_norm = s.nome_norm AND f.doc_socio = s.doc_socio
        GROUP BY s.nome_norm, s.doc_socio, s.cnpj_basico
    """)
    # _pessoa_raiz já é 1 linha por (pessoa, raiz distinta) → soma direta do receb sem dupla contagem
    con.execute("""
        CREATE TABLE rede_socios_fornecedores AS
        SELECT
            (SELECT MAX(s.nome_socio) FROM socios_receita s
               WHERE s.nome_norm = pr.nome_norm AND s.doc_socio = pr.doc_socio) AS nome_socio,
            pr.nome_norm,
            pr.doc_socio,
            COUNT(DISTINCT pr.cnpj_basico)        AS n_fornecedores,
            GROUP_CONCAT(DISTINCT pr.cnpj_basico) AS cnpjs_basicos,
            (SELECT GROUP_CONCAT(DISTINCT s.qualificacao_txt) FROM socios_receita s
               WHERE s.nome_norm = pr.nome_norm AND s.doc_socio = pr.doc_socio) AS qualificacoes,
            COALESCE(SUM(r.total), 0)             AS total_recebido
        FROM _pessoa_raiz pr
        LEFT JOIN _receb_raiz r ON r.raiz = pr.cnpj_basico
        GROUP BY pr.nome_norm, pr.doc_socio
    """)
    con.execute("DROP TABLE IF EXISTS _receb_raiz")
    con.execute("DROP TABLE IF EXISTS _pessoa_raiz")
    con.execute("CREATE INDEX IF NOT EXISTS ix_rede_doc ON rede_socios_fornecedores(doc_socio)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_rede_nome ON rede_socios_fornecedores(nome_norm)")
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM rede_socios_fornecedores").fetchone()[0]
    print(f"[rede] rede_socios_fornecedores: {n:,} pessoas ligando ≥2 fornecedores nossos", flush=True)
    if own:
        con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rede", action="store_true", help="só (re)materializa o cruzamento")
    ap.add_argument("--completar", action="store_true", help="só as empresas que faltam na foto, do arquivo completo guardado")
    ap.add_argument("--mes", help="AAAA-MM do dump baixado (obrigatório ao indexar; o refresh repassa)")
    args = ap.parse_args()
    os.nice(10)
    if args.rede:
        materializar_rede()
    else:
        if not args.mes:
            ap.error("--mes é obrigatório ao indexar (o mês que foi de fato baixado)")
        completar(args.mes) if args.completar else indexar(args.mes)
        materializar_rede()
        print("[socios_fornecedor]", acompanhar_receita(_DB), flush=True)
