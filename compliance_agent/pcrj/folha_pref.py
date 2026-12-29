# -*- coding: utf-8 -*-
"""Cadastro COMPLETO de servidores da Prefeitura do Rio (folha mensal, em bloco).

Fonte pública em bloco (descoberta 2026-07): o portal de remuneração
(jeap.rio.rj.gov.br/contrachequeapi) expõe um repositório de CSVs mensais:
    https://contrachequedoc.rio.gov.br/repositorio/ArquivoTC{AAAAMM}.csv
Cada arquivo (~22MB, latin-1, ';') traz TODA a folha da competência:
    NOME · MATRICULA · SIGLA_UA (unidade/órgão) · TIPO_FOLHA · remunerações.
São ~214 mil linhas/mês (efetivos, comissionados, cedidos e aposentados/pensionistas
via FUNPREVI). É o cadastro que faltava para cruzar a Prefeitura inteira por órgão —
substitui a consulta nome a nome (contrachequeapi), que só paginava 10.

Grava em tabela dedicada ``pcrj_folha_pref`` no mesmo banco do PCRJ. Idempotente por
competência (limpa e regrava a competência). VM-safe: stream do CSV, sem carregar tudo em RAM.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone

import httpx

from compliance_agent.pcrj import db as _db
from compliance_agent.pcrj.nomes import normalizar
from compliance_agent.pcrj.orgaos_siglas import decodificar

_URL = "https://contrachequedoc.rio.gov.br/repositorio/ArquivoTC{ym}.csv"
_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/124.0 Safari/537.36")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pcrj_folha_pref (
    nome_norm   TEXT NOT NULL,
    nome        TEXT,
    matricula   TEXT,
    sigla_ua    TEXT,           -- código da unidade administrativa (órgão) na folha
    orgao       TEXT,           -- SIGLA_UA decodificada p/ nome legível
    tipo_folha  TEXT,           -- NORMAL / PREVNORMAL (aposent./pens.) / TSVE / ...
    remun_bruta TEXT,
    competencia TEXT NOT NULL,  -- AAAAMM
    coletado_em TEXT,
    desc_teto   REAL,           -- «descontos excedente de teto» que a própria folha cortou
    folhas      TEXT,           -- [[tipo, bruto, corte], …] quando a pessoa tem mais de uma folha no mês
    PRIMARY KEY (matricula, sigla_ua, competencia)
);
CREATE INDEX IF NOT EXISTS ix_folha_nome ON pcrj_folha_pref(nome_norm);
CREATE INDEX IF NOT EXISTS ix_folha_comp ON pcrj_folha_pref(competencia);
"""

# TIPO_FOLHA que indica APOSENTADO/PENSIONISTA (não é nomeação ativa) — útil p/ separar no cruzamento.
_INATIVO = ("PREV", "APA", "PENSAO", "PENSÃO", "APOSENT")


def eh_ativo(tipo_folha: str | None) -> bool:
    t = (tipo_folha or "").upper()
    return not any(k in t for k in _INATIVO)


def _valor(s: str) -> float:
    return float((s or "").strip().replace(".", "").replace(",", ".") or 0)


def _ptbr(v: float) -> str:
    return f"{v:.2f}".replace(".", ",")


def juntar(linhas) -> dict[tuple, dict]:
    """Uma entrada por (matrícula, unidade), com a SOMA de todas as folhas do mês: normal, férias, 13º, suplemento.

    Até 29/12/2026 só a primeira linha ficava (INSERT OR IGNORE): em 10/2026 sumiam R$ 358.765.829,16 de R$ 1.538.022.125,16.
    `folhas` guarda [tipo, bruto, corte do teto] quando há mais de uma; o tipo que vale para a pessoa é o da folha normal."""
    cab = [c.strip().upper() for c in next(linhas, None) or []]
    if not cab:
        return {}
    corte = next((i for i, c in enumerate(cab) if "EXCEDENTE" in c), None)
    out: dict[tuple, dict] = {}
    for r in linhas:
        if len(r) < 5:
            continue
        x = out.setdefault((r[1].strip(), r[2].strip()), {"nome": r[0].strip(), "partes": []})
        x["partes"].append((r[3].strip(), _valor(r[4]), _valor(r[corte]) if corte is not None and corte < len(r) else 0.0))
    for x in out.values():
        ps = x.pop("partes")
        x["tipo"] = max(ps, key=lambda p: ("NORMAL" in p[0].upper(), p[1]))[0]
        x["bruto"], x["desc_teto"] = round(sum(p[1] for p in ps), 2), round(sum(p[2] for p in ps), 2)
        x["folhas"] = json.dumps(ps, ensure_ascii=False) if len(ps) > 1 else None
    return out


def _colunas_novas(con) -> None:
    tem = {r[1] for r in con.execute("PRAGMA table_info(pcrj_folha_pref)")}
    for c, t in (("desc_teto", "REAL"), ("folhas", "TEXT")):     # desc_teto nulo = mês lido antes da correção de 29/12/2026
        if c not in tem:
            con.execute(f"ALTER TABLE pcrj_folha_pref ADD COLUMN {c} {t}")


def coletar(ym: str = "202605") -> dict:
    _db.inicializar()
    con = _db.conectar()
    con.execute("PRAGMA busy_timeout=180000")  # cede ao cron mensal que também escreve no pcrj.db
    con.executescript(_SCHEMA)
    _colunas_novas(con)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")

    url = _URL.format(ym=ym)
    print(f"[folha] baixando {url}", flush=True)
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=180,
                          headers={"User-Agent": _UA}, verify=False) as r:
            r.raise_for_status()
            buf = io.StringIO()
            for chunk in r.iter_bytes(1 << 20):
                buf.write(chunk.decode("latin-1", "replace"))
        buf.seek(0)
        linhas = juntar(csv.reader(buf, delimiter=";"))
        if not linhas:
            raise ValueError("csv vazio")
        # Atualiza no lugar e na ordem da chave: apagar e regravar o mês mexia em três índices espalhados por 5 GB e passava de
        # 12 min por mês. O nome fica de fora do UPDATE (é indexado, e a mesma matrícula no mesmo mês é a mesma pessoa).
        con.execute("PRAGMA cache_size=-262144")
        con.executemany(
            "INSERT INTO pcrj_folha_pref (nome_norm,nome,matricula,sigla_ua,orgao,tipo_folha,remun_bruta,competencia,"
            "coletado_em,desc_teto,folhas) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(matricula,sigla_ua,competencia) DO UPDATE SET "
            "orgao=excluded.orgao, tipo_folha=excluded.tipo_folha, remun_bruta=excluded.remun_bruta, "
            "coletado_em=excluded.coletado_em, desc_teto=excluded.desc_teto, folhas=excluded.folhas",
            [(normalizar(x["nome"]), x["nome"], m, ua, decodificar(ua), x["tipo"], _ptbr(x["bruto"]), ym, agora, x["desc_teto"], x["folhas"])
             for (m, ua), x in sorted(linhas.items())])
        con.execute("DELETE FROM pcrj_folha_pref WHERE competencia=? AND coletado_em IS NOT ?", (ym, agora))      # saiu do arquivo
        con.commit()
    except Exception as e:  # noqa: BLE001
        con.close()
        print(f"[folha] {ym} FALHOU: {e}", flush=True)
        return {"competencia": ym, "erro": str(e)}
    linhas = len(linhas)
    n_org = con.execute("SELECT COUNT(DISTINCT orgao) FROM pcrj_folha_pref WHERE competencia=?",
                        (ym,)).fetchone()[0]
    con.close()
    print(f"[folha] {ym}: {linhas} servidores, {n_org} órgãos distintos", flush=True)
    return {"competencia": ym, "servidores": linhas, "orgaos": n_org}


if __name__ == "__main__":
    import sys
    print(json.dumps(coletar(sys.argv[1] if len(sys.argv) > 1 else "202605"), ensure_ascii=False))
