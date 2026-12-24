#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fila de BUSCA NO SEI do processo de pagamento de um credor, para as competências sem processo.

Por que existe (12/11/2026): ~930 competências do resolvedor de duplicidade seguem INDETERMINADAS porque a OB
veio sem processo — 2021–2022 sobretudo (SIAFE 1 desativado em 10/11; contratos do TCE-RJ só de 2023). O SEI
tem os processos de pagamento; a pesquisa de texto completo (`tools/sei_busca_mgs.py`, documentos considerados)
acha os processos que citam o CNPJ do credor no período.

Filtro que segura a busca larga (lição de 21/06: CNPJ em texto pega processo que só MENCIONA a empresa):
  · só processo cujo TIPO diz "pagamento";
  · só processo cujo prefixo de unidade SEI (6 dígitos) a UG JÁ USA em OB com processo (aprendido do SIAFE).
O que sobra vai para `sei_busca_credor` (candidatos) e para `sei_fila_captura` (o sweep captura). O resolvedor
decide: candidato ÚNICO vira o processo; vários → vale o que tiver NF com o valor da OB.

Fila persistente, lote pequeno, sob o `browser_lock` do SEI (o mesmo do sweep). Repete só o que deu
`nao_parseei`/erro, depois de 3 dias.

    PYTHONPATH=. .venv/bin/python tools/sei_busca_credor.py [--lote 6] [--minutos 20] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from tools.resolver_duplicidade_nf import mapa_contratos, tag_processo  # noqa: E402

DB = REPO / "data" / "compliance.db"
_DDL = """CREATE TABLE IF NOT EXISTS sei_busca_credor (
    cnpj TEXT, ug TEXT, ano INTEGER, estado TEXT, n_total INTEGER, candidatos_json TEXT, buscado_em TEXT,
    PRIMARY KEY (cnpj, ug, ano))"""
_RETENTAR_DIAS = 3
# Desde 20/11/2026 a busca diz COMO a paginação acabou (`fim_paginacao`); antes disso um `com_resultado`/`sem_resultado`
# podia ser lista cortada no teto de páginas sem que ninguém soubesse. Resultado anterior a este marco é refeito uma vez
# e, até lá, o resolvedor o trata como PARCIAL (medido em 20/11: 10 linhas — uma `sem_resultado` com 1 candidato).
# 24/12/2026: até aqui a paginação relia a página anterior quando a nova demorava e gravava a lista pela metade como inteira
# (587 registros, 30 processos); o `sem_resultado` do período também não prova nada. O marco avança para refazer os 244.
INICIO_FIM_PAGINACAO = "2026-12-24T07:00:00"


def cnpj_fmt(c: str) -> str:
    d = re.sub(r"\D", "", c or "")
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else d


def prefixos_por_ug(c) -> dict[str, set[str]]:
    """UG → prefixos de unidade SEI (6 dígitos) que ela já usou em OB com processo (≥ 3 OBs, para não aprender
    ruído de digitação)."""
    cont: dict[str, Counter] = defaultdict(Counter)
    for ug, proc in c.execute("SELECT ug_emitente, processo FROM ob_orcamentaria_siafe WHERE processo LIKE '%/%/%'"):
        t = tag_processo(proc)
        if t:
            cont[str(ug)][t[:6]] += 1
    return {ug: {p for p, n in v.items() if n >= 3} for ug, v in cont.items()}


def filtrar(todos: dict[str, str], prefixos: set[str]) -> list[str]:
    """Do resultado da busca, só os processos de PAGAMENTO de unidade que a UG usa."""
    out = []
    for num, tipo in (todos or {}).items():
        t = tag_processo(num)
        if t and t[:6] in prefixos and re.search(r"pagament", tipo or "", re.I):
            out.append("SEI-" + t.replace("_", "/"))
    return sorted(set(out))


ORGAOS_SEI = REPO / "data" / "sei_orgaos_pesquisa.json"   # `sei_busca_mgs.py x --listorgaos`


def siglas_por_ug(c) -> dict[str, str]:
    """UG → sigla do órgão na pesquisa do SEI. A unidade do TCE-RJ começa pela sigla ("ITERJ - INSTIT DE TERRAS…")
    e o mapa UG→unidade já é aprendido do dado (`mapa_contratos`). Só vale sigla que EXISTE na lista de órgãos da
    pesquisa (`ORGAOS_SEI`): filtro com nome errado devolveria zero, e zero não é "não achei".

    POR QUE FILTRAR (13/11/2026): sem órgão, um credor com contratos em muitos órgãos (MGS) pagina dezenas de
    processos de pagamento alheios e passa de 15 min antes de chegar ao órgão certo (controle positivo)."""
    try:
        validas = {o.strip().upper() for o in json.loads(ORGAOS_SEI.read_text()).get("orgaos", [])}
    except (OSError, ValueError):
        return {}
    ug2un, _ = mapa_contratos(c)
    out = {}
    for ug, un in ug2un.items():
        sig = sigla_sei((un or "").split(" - ")[0], validas)
        if sig:
            out[ug] = sig
    return out


# Sigla do TCE-RJ → órgão da pesquisa do SEI quando o nome difere (medido 13/11/2026 contra as 105 opções).
# Fundo especial vai para a secretaria que o gere: os processos dele nascem nas unidades dela.
_ALIAS_SEI = {"FSERJ": "FS", "FES": "SES", "SETRANS": "SETRAM", "SEPPENRJ": "SEPPEN", "FUNPERJ": "PGE",
              "FUNESBOM": "SEDEC", "SEAPPA": "SEAPPADI", "FAF": "SEFAZ", "FUNESPOM": "SEPM",
              "RIOPREVIDENCIA": "RIOPREV", "SMGSI": "GSI", "RIO SEGURANCA": "ISP", "FSCABRINI": "FSC",
              "PROCON RJ": "PROCON"}


def sigla_sei(sigla_tce: str, validas: set[str]) -> str:
    """Sigla do TCE → opção de órgão do SEI: exata; sem sufixo -RJ/-RIO/ RJ; sem 'NOVO '; tabela de equivalência.
    Nada casa → '' (a chave não é buscada às cegas)."""
    import unicodedata
    s = unicodedata.normalize("NFKD", (sigla_tce or "").strip().upper()).encode("ascii", "ignore").decode()
    cands = [s, re.sub(r"[- ](RJ|RIO)$", "", s), re.sub(r"^NOVO ", "", s), _ALIAS_SEI.get(s, "")]
    return next((x for x in cands if x and x in validas), "")


def chaves(c) -> list[tuple[str, str, int]]:
    """(cnpj, ug, ano) das competências INDETERMINADAS por falta de processo, mais competências primeiro."""
    cont = Counter()
    for cnpj, ug, comp in c.execute("SELECT cnpj, ug, competencia FROM resolucao_duplicidade "
                                    "WHERE veredito='INDETERMINADO' AND motivo LIKE '%sem processo SEI%'"):
        if comp[-4:].isdigit():
            cont[(cnpj, str(ug), int(comp[-4:]))] += 1
    return [k for k, _ in cont.most_common()]


def pendentes(c, todas: list[tuple]) -> list[tuple]:
    feitos = {}
    try:
        for cnpj, ug, ano, estado, em in c.execute("SELECT cnpj, ug, ano, estado, buscado_em FROM sei_busca_credor"):
            feitos[(cnpj, ug, ano)] = (estado, em)
    except sqlite3.OperationalError:
        return todas
    limite = (datetime.now() - timedelta(days=_RETENTAR_DIAS)).isoformat(timespec="seconds")
    return [k for k in todas if k not in feitos
            or (feitos[k][0] not in ("com_resultado", "sem_resultado") and (feitos[k][1] or "") < limite)
            or (feitos[k][1] or "") < INICIO_FIM_PAGINACAO]


def buscar(cnpj: str, ano: int, sigla: str, paginas: int = 25) -> dict:
    env = dict(os.environ, SEI_BUSCA_PAGINAS=str(paginas), SEI_BUSCA_PRAZO_S="600")
    try:
        r = subprocess.run([sys.executable, str(REPO / "tools" / "sei_busca_mgs.py"), cnpj_fmt(cnpj),
                            f"--de=01/01/{ano}", f"--ate=31/12/{ano + 1}", f"--orgao=^{re.escape(sigla)}$"],
                           capture_output=True, text=True, timeout=900, env=env, cwd=REPO)
    except subprocess.TimeoutExpired:
        # a busca maior pode não caber no relógio: é FALHA do método, refeita depois — nunca resultado
        return {"ok": False, "erro": f"busca passou de 900 s ({paginas} páginas)"}
    out = r.stdout.strip()
    i = out.find("{")
    try:
        return json.loads(out[i:]) if i >= 0 else {"ok": False, "erro": (r.stderr or "")[-200:]}
    except ValueError:
        return {"ok": False, "erro": f"saída sem JSON (rc={r.returncode})"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lote", type=int, default=6)
    ap.add_argument("--minutos", type=float, default=0, help="não começa busca nova depois deste tempo (0 = sem limite)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    ro = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
    pref = prefixos_por_ug(ro)
    siglas = siglas_por_ug(ro)
    fila = pendentes(ro, chaves(ro))
    ro.close()
    print(f"[{time.strftime('%F %T')}] {len(fila)} chave(s) pendentes; lote {a.lote}", flush=True)
    if a.dry_run:
        for k in fila[: a.lote]:
            print("  ", k, siglas.get(k[1], "SEM SIGLA"), sorted(pref.get(k[1], set())))
        return 0
    from compliance_agent.recursos import browser_lock
    inicio = time.monotonic()
    for cnpj, ug, ano in fila[: a.lote]:
        if a.minutos and time.monotonic() - inicio >= a.minutos * 60:
            print(f"  parou em {a.minutos:g} min: a vaga do navegador também é do SIAFE", flush=True)
            break
        d = {}
        if not pref.get(ug):
            estado, cands, n = "sem_prefixo_ug", [], 0
        elif not siglas.get(ug):
            estado, cands, n = "sem_orgao_sei", [], 0      # sem filtro de órgão a busca não cabe no slot
        else:
            # 25 páginas já na 1ª vez (24/12/2026): com 10, as duas primeiras buscas certas pararam no teto e seriam refeitas inteiras;
            # quem segura o tempo é o SEI_BUSCA_PRAZO_S
            with browser_lock(espera_max=1800):
                d = buscar(cnpj, ano, siglas[ug], paginas=25)
            estado = d.get("estado") or ("erro" if not d.get("ok") else "nao_parseei")
            if d.get("vm_guard"):
                estado = "adiado_carga"
            n = d.get("n_total") or 0
            cands = filtrar(d.get("todos") or {}, pref[ug])
            # LISTA CORTADA NÃO É RESULTADO FINAL: a paginação parou no teto (ou caiu) antes da última página. Os
            # candidatos vão para a captura do mesmo jeito, mas o estado declara a leitura parcial — não entra como
            # `com_resultado` (terminal) e o resolvedor não aceita "candidato único" dela.
            if d.get("parcial") and estado in ("com_resultado", "sem_resultado"):
                estado = "com_resultado_parcial"
        c = sqlite3.connect(DB, timeout=120)
        try:
            c.execute(_DDL)
            c.execute("INSERT OR REPLACE INTO sei_busca_credor VALUES (?,?,?,?,?,?,?)",
                      (cnpj, ug, ano, estado, n, json.dumps(cands), datetime.now().isoformat(timespec="seconds")))
            for p in cands:
                c.execute("INSERT OR IGNORE INTO sei_fila_captura (numero_sei, sei_norm, motivo, total_pago, n_docs, "
                          "visto_em) VALUES (?,?,?,?,?,?)",
                          (p, re.sub(r"\D", "", p), f"busca_credor: {cnpj} UG {ug} {ano}", None, 0,
                           datetime.now().isoformat(timespec="seconds")))
            c.commit()
        finally:
            c.close()
        print(f"  {cnpj} UG {ug} {ano}: {estado} · {n} achado(s) · {len(cands)} candidato(s) {cands[:4]}"
              + (f" · {d.get('n_registros')} registro(s), fim: {d['fim_paginacao']}" if d.get("fim_paginacao") else "")
              + (f" · motivo: {str(d.get('erro') or d.get('vm_guard') or '')[-160:]}" if estado == "erro" else ""), flush=True)
        if estado == "adiado_carga":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
