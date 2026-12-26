# -*- coding: utf-8 -*-
"""Cadastro da Receita de quem contrata com o Estado, DENTRO do compliance.db, para viajar com a fonte até os nós.

25/12/2026: as regras de situação na data, idade e porte (`pericia_regras`) deram INDISPONÍVEL em 1.694 de 1.694 laudos. A
perícia roda na VM-2 e no it-campo, e `data/receita_estab.db` (3,5 GB) só existe na VM-1: arquivo ausente virava «fora da
base da Receita». A tabela `receita_credor` guarda só os CNPJs credores ou contratados (~50 mil) e é refeita antes de cada
backup, que é a cópia que os nós recebem (`fluxo.fonte_coleta`).

CLI (VM-1): `python -m compliance_agent.receita_credor materializar`
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import sys

from compliance_agent.collectors.arquivos import abrir_banco, dir_dados
from compliance_agent.dominio.pagamento import ob_paga_sql
from compliance_agent.limites_porte import CNAE_CONTA_ALHEIA

logger = logging.getLogger(__name__)

TABELA = "receita_credor"
DDL = f"""CREATE TABLE IF NOT EXISTS {TABELA} (
    cnpj TEXT PRIMARY KEY, situacao TEXT, data_situacao TEXT, motivo TEXT,
    abertura_empresa TEXT,       -- estabelecimento mais antigo do CNPJ básico (filial nova de empresa velha não é nova)
    atualizado_em TEXT, cnae TEXT)"""
_UNIVERSO = (("ob_orcamentaria_siafe", "credor"), ("contratos_siga", "cnpj"), ("contratos_tcerj", "cnpj"),
             ("pcrj_contratos", "fornecedor_documento"), ("pncp_resultado", "fornecedor_cnpj"))


def data_receita(bruta) -> dt.date | None:
    """'AAAAMMDD' da Receita → data; zeros, vazio ou data impossível → None."""
    s = str(bruta or "").replace("-", "")
    try:
        return dt.datetime.strptime(s, "%Y%m%d").date() if len(s) == 8 else None
    except ValueError:
        return None


def materializar(con: sqlite3.Connection, estab: sqlite3.Connection) -> dict:
    """Refaz a tabela a partir do dump. Lê tudo antes de escrever: a transação no compliance.db dura segundos."""
    alvo: set[str] = set()
    for tabela, coluna in _UNIVERSO:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone():
            alvo.update(r[0] for r in con.execute(
                f"SELECT DISTINCT {coluna} FROM {tabela} WHERE length({coluna})=14 AND {coluna} NOT GLOB '*[^0-9]*'"))
    linhas, abertura = [], {}
    for cnpj in sorted(alvo):
        r = estab.execute("SELECT situacao_cadastral, data_situacao, motivo_situacao, cnae_principal FROM estabelecimentos WHERE cnpj=?",
                          (cnpj,)).fetchone()
        if not r:
            continue
        basico = cnpj[:8]
        if basico not in abertura:
            abertura[basico] = estab.execute(
                "SELECT MIN(data_inicio_atividade) FROM estabelecimentos WHERE cnpj >= ? AND cnpj < ? "
                "AND data_inicio_atividade GLOB '[12][0-9][0-9][0-9]*'", (basico, basico + "~")).fetchone()[0]
        linhas.append((cnpj, *r[:3], abertura[basico], r[3]))
    if not linhas:
        raise RuntimeError(f"nenhum dos {len(alvo)} CNPJs achado no dump da Receita: tabela anterior mantida")
    con.execute(DDL)
    if "cnae" not in {r[1] for r in con.execute(f"PRAGMA table_info({TABELA})")}:
        con.execute(f"ALTER TABLE {TABELA} ADD COLUMN cnae TEXT")
    with con:
        con.execute(f"DELETE FROM {TABELA}")
        con.executemany(f"INSERT INTO {TABELA} VALUES (?,?,?,?,?,datetime('now'),?)", linhas)
    return {"cnpjs": len(alvo), "na_receita": len(linhas), "fora_da_receita": len(alvo) - len(linhas)}


def conta_alheia(con: sqlite3.Connection, esquema: str = "main") -> set[str]:
    """CNPJ básico de quem recebe em conta alheia (`limites_porte.CNAE_CONTA_ALHEIA`): o pago não mede a receita dele.
    Base sem a coluna `cnae` (tabela ainda não refeita) avisa no log e devolve vazio: o detector segue sem a exclusão."""
    try:
        return {r[0] for r in con.execute(f"SELECT DISTINCT substr(cnpj,1,8) FROM {esquema}.{TABELA} WHERE cnae IN "
                                          f"({','.join('?' * len(CNAE_CONTA_ALHEIA))})", tuple(CNAE_CONTA_ALHEIA))}
    except sqlite3.OperationalError as exc:
        logger.warning("conta alheia não apurada (%s): intermediários entram na conta do porte", exc)
        return set()


def ler(fonte: sqlite3.Connection, cnpj: str) -> dict:
    """{situacao: (código, data) | None, abertura, porte, pico: (ano, valor) | None} do CNPJ na fonte distribuída.
    Fonte sem a tabela (cópia de antes de 25/12/2026) levanta: o nó velho não pode parecer empresa fora da Receita.
    Fonte só sem a coluna `cnae`: não se sabe se o CNPJ recebe em conta alheia, então o pico sai None (porte não apurado)."""
    tem_cnae = "cnae" in {c[1] for c in fonte.execute(f"PRAGMA table_info({TABELA})")}
    r = fonte.execute(f"SELECT situacao, data_situacao, abertura_empresa, {'cnae' if tem_cnae else 'NULL'} FROM {TABELA} WHERE cnpj=?", (cnpj,)).fetchone()
    p = fonte.execute("SELECT porte_txt FROM empresas_cadastro WHERE cnpj_basico=?", (cnpj[:8],)).fetchone()
    if not tem_cnae:
        logger.warning("fonte sem a coluna cnae: pico de recebimento não apurado para %s", cnpj)
    # ano em que a EMPRESA (matriz + filiais) mais recebeu do Estado em OB paga, todas as UGs (régua do Couto D04)
    v = fonte.execute("SELECT substr(data_emissao,7,4) ano, SUM(valor) v FROM ob_orcamentaria_siafe WHERE credor >= ? AND "
                      f"credor < ? AND length(credor)=14 AND {ob_paga_sql(fonte)} GROUP BY ano ORDER BY v DESC LIMIT 1",
                      (cnpj[:8], cnpj[:8] + "~")).fetchone() if tem_cnae else None
    return {"situacao": (str(r[0] or ""), data_receita(r[1])) if r else None,
            "abertura": data_receita(r[2]) if r else None, "porte": (p and p[0]) or None, "cnae": (r and r[3]) or None,
            "pico": (int(v[0]), float(v[1])) if v and v[1] and str(v[0]).isdigit() else None}


def main(argv: list[str]) -> int:
    if argv != ["materializar"]:
        print(__doc__)
        return 2
    con = abrir_banco()
    con.execute("PRAGMA busy_timeout=60000")
    estab = sqlite3.connect(f"file:{dir_dados() / 'receita_estab.db'}?mode=ro", uri=True)
    try:
        r = materializar(con, estab)
    finally:
        estab.close()
        con.close()
    print(f"receita_credor: {r['na_receita']} de {r['cnpjs']} CNPJs com cadastro ({r['fora_da_receita']} fora do dump)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
