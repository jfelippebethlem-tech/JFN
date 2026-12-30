# -*- coding: utf-8 -*-
"""Cruzamento INVERSO — comissionados da Prefeitura do Rio (2021+) que já foram CANDIDATOS.

Direção oposta ao ``cruzamento.py``: parte dos CANDIDATOS do TSE (RJ) e verifica quais
ocupam/ocuparam cargo COMISSIONADO na Prefeitura a partir de 2021. Escopo (decisão do dono):
comissionados (cargo em comissão, símbolo ESPECIAL/DAS/DAI), 2021→hoje; **sem aposentados**;
efetivos ficam de fora aqui (servem só ao cruzamento com a Câmara). Universo de candidatos:
município do Rio (mais provável de ser comissionado da Prefeitura) — extensível a todo o RJ.

Sem CPF → match por nome (indício). O município da candidatura = domicílio eleitoral (proxy).
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests
import urllib3

from compliance_agent.pcrj import db as _db
from compliance_agent.pcrj.nomes import normalizar
from compliance_agent.pcrj.pcrj_remuneracao import Sessao

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_URL = "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_{ano}.zip"
_C = {"ano": 2, "uf": 10, "munic": 12, "cargo": 14, "nome": 17}
ANOS_MUNICIPAIS = [2016, 2020, 2024]
# Comissionado na Prefeitura do Rio: classificador canônico (pericia_beneficios). A regex local antiga
# (\bESPECIAL\b em qualquer posição) gravava "AGENTE DE APOIO A EDUCACAO ESPECIAL" — cargo EFETIVO — como
# comissionado: 20 registros / 16 pessoas, removidos em 29/09/2026.
from compliance_agent.pcrj.cargos import cargo_comissionado as _cargo_comissionado  # noqa: E402
_ADM_MIN = 2021


class TSEIndisponivel(RuntimeError):
    """Nenhum candidato baixado nem em cache — cruzar contra lista vazia marcaria meses como feitos à toa."""


def _cache_path(ano: int):
    return _db.DB_PATH.parent / "tse_cache" / f"consulta_cand_{ano}_RJ.csv"


def _candidatos(anos: list[int], apenas_municipio: str | None) -> dict[str, dict]:
    """Nomes de candidatos (RJ) → info da candidatura mais recente. Dedup por nome normalizado.

    27/09/2026: o CDN do TSE passou a responder 403 (Akamai "Access Denied") para os IPs de nuvem das duas VMs, e
    esta função devolvia {} CALADA — o coletor mensal seguiu "cruzando" 33 competências contra zero candidatos e as
    marcou como feitas. Agora o CSV do RJ de cada ano fica em CACHE local ao baixar, é lido de lá quando o CDN recusa,
    e sem nenhum dos dois levanta TSEIndisponivel (o serviço fica 'failed', visível)."""
    cands: dict[str, dict] = {}
    for ano in anos:
        linhas = None
        cache = _cache_path(ano)
        try:
            r = requests.get(_URL.format(ano=ano), verify=False, timeout=300)
            r.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                nome_csv = next((n for n in z.namelist() if n.lower().endswith("_rj.csv")), None)
                if nome_csv:
                    bruto = z.read(nome_csv)
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_bytes(bruto)
                    linhas = bruto
        except (requests.RequestException, zipfile.BadZipFile) as exc:
            print(f"  [{ano}] erro download: {exc}", flush=True)
        if linhas is None and cache.exists():
            print(f"  [{ano}] usando CACHE local ({cache.name})", flush=True)
            linhas = cache.read_bytes()
        if linhas is None:
            continue
        leitor = csv.reader(io.TextIOWrapper(io.BytesIO(linhas), encoding="latin-1", newline=""), delimiter=";")
        next(leitor, None)
        for row in leitor:
            if len(row) <= _C["nome"] or (row[_C["uf"]] or "").strip().upper() != "RJ":
                continue
            munic = (row[_C["munic"]] or "").strip().upper()
            if apenas_municipio and munic != apenas_municipio:
                continue
            nn = normalizar(row[_C["nome"]])
            if not nn:
                continue
            cands[nn] = {"nome": row[_C["nome"]].strip(), "cidade": munic,
                         "ano": int(row[_C["ano"]] or ano), "cargo": row[_C["cargo"]].strip()}
        print(f"  [{ano}] {len(cands)} candidatos únicos acumulados", flush=True)
    if not cands:
        raise TSEIndisponivel("nenhum candidato do TSE (download recusado e sem cache local) — cruzamento NÃO rodado")
    return cands


def _ano(data: str) -> int | None:
    m = re.search(r"/(\d{4})$", (data or "").strip())
    return int(m.group(1)) if m else None


def coletar(anos: list[int] | None = None, apenas_municipio: str | None = "RIO DE JANEIRO",
            competencias: list[tuple[int, int]] | None = None, workers: int = 2,
            pausa: float = 0.4, db_path=None) -> dict:
    """Baixa candidatos, consulta cada nome na Prefeitura e grava os que são comissionados 2021+."""
    from compliance_agent.pcrj.cruzamento import competencia_mais_recente
    anos = anos or ANOS_MUNICIPAIS
    competencias = competencias or [competencia_mais_recente(), (6, 2024), (6, 2022)]
    _db.inicializar(db_path)
    print("Baixando candidatos do TSE (RJ)…", flush=True)
    cands = _candidatos(anos, apenas_municipio)
    print(f"{len(cands)} candidatos únicos a verificar na Prefeitura", flush=True)

    sessoes = [Sessao(pausa=pausa) for _ in range(workers)]
    itens = list(cands.items())

    def tarefa(i_item):
        i, (nn, info) = i_item
        sess = sessoes[i % workers]
        achados = {}
        for mes, ano in competencias:
            linhas = sess.consultar_nome(info["nome"], mes, ano)
            if not linhas:
                continue
            for row in linhas:
                if normalizar(row.get("nome", "")) != nn:
                    continue
                if not _cargo_comissionado(row.get("cargo", "")):
                    continue
                adm_ano = _ano(row.get("admissao", ""))
                if not adm_ano or adm_ano < _ADM_MIN:
                    continue
                achados[row.get("matricula", "?")] = row
        return nn, info, achados

    con = _db.conectar(db_path)
    agora = datetime.now(timezone.utc).isoformat()
    n_pessoas = n_reg = feitos = 0
    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
          for nn, info, achados in ex.map(tarefa, enumerate(itens)):
            if achados:
                n_pessoas += 1
            for _mat, row in achados.items():
                con.execute(
                    """INSERT OR REPLACE INTO pcrj_comissionado_candidato
                       (nome_norm,nome_pcrj,cargo_pcrj,orgao_pcrj,admissao,exoneracao,matricula,
                        cand_cidade,cand_ano,cand_cargo,coletado_em)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (nn, row.get("nome"), row.get("cargo"), row.get("lotacao"),
                     row.get("admissao"), row.get("exoneracao"), row.get("matricula"),
                     info["cidade"], info["ano"], info["cargo"], agora))
                n_reg += 1
            feitos += 1
            if feitos % 200 == 0:
                con.commit()
                print(f"  ...{feitos}/{len(itens)} verificados · {n_pessoas} comissionados-candidatos",
                      flush=True)
        con.commit()
    finally:
        con.close()
    return {"candidatos_verificados": len(itens), "comissionados_candidatos": n_pessoas,
            "registros": n_reg, "municipio": apenas_municipio}


def pessoas_tse_por_nome(cache_dir=None) -> dict[str, int]:
    """nome normalizado → quantas PESSOAS distintas (CPF; título quando o CPF falta, como em 2024) se
    candidataram no RJ com esse nome, pelos CSVs do TSE em cache. É a camada que o TSE permite: separar
    homônimos ENTRE candidatos. Só a contagem sai daqui — CPF nunca. Sem cache → {} (sem dado)."""
    import glob
    from pathlib import Path
    d = Path(cache_dir) if cache_dir else _db.DB_PATH.parent / "tse_cache"
    docs: dict[str, set] = {}
    for f in glob.glob(str(d / "consulta_cand_*_RJ.csv")):
        with open(f, encoding="latin-1", newline="") as fh:
            r = csv.reader(fh, delimiter=";")
            h = next(r, None) or []
            try:
                i_nome, i_cpf = h.index("NM_CANDIDATO"), h.index("NR_CPF_CANDIDATO")
                i_tit = h.index("NR_TITULO_ELEITORAL_CANDIDATO")
            except ValueError:
                continue
            for row in r:
                if len(row) <= max(i_nome, i_cpf, i_tit):
                    continue
                cpf = re.sub(r"\D", "", row[i_cpf])
                doc = ("c" + cpf) if len(cpf) == 11 and cpf != "0" * 11 else ("t" + re.sub(r"\D", "", row[i_tit]))
                if len(doc) > 1:
                    docs.setdefault(normalizar(row[i_nome]), set()).add(doc)
    # CPF e título da mesma pessoa contam uma vez quando o nome só tem um de cada tipo
    return {n: max(sum(1 for x in v if x[0] == "c"), sum(1 for x in v if x[0] == "t")) for n, v in docs.items()}


IDENTIDADE_FALTA = ("a folha da Prefeitura não publica CPF (só matrícula) e o TSE não publica matrícula — "
                    "não há documento comum; só o nome liga as bases")


def agrupar_por_pessoa(rows: list[dict], pessoas_tse: dict[str, int] | None = None) -> list[dict]:
    """Agrega as linhas brutas de pcrj_comissionado_candidato em 1 entrada por PESSOA
    (nome_norm), com histórico de postos e candidaturas — fonte única do padrão usado
    pela rota /api/pcrj/comissionados_candidatos e pelo PDF (intel_relatorio). A tabela
    tem 1 linha por (pessoa, órgão, cargo, admissão) e a variação textual de orgao_pcrj
    entre coletas mensais duplicava o mesmo vínculo (achado 2026-07-21)."""
    pessoas: dict[str, dict] = {}
    for r in rows:
        pz = pessoas.setdefault(r["nome_norm"], {
            "nome_norm": r["nome_norm"], "nome_pcrj": r["nome_pcrj"],
            "_postos": {}, "_cands": set(), "_cidades": set(),
        })
        # dedupe de posto por matrícula quando existe (mesmo vínculo mesmo com
        # orgao_pcrj variando textualmente entre coletas); senão cai no órgão mesmo
        chave = (r["matricula"], r["admissao"], r["exoneracao"], r["cargo_pcrj"]) if r["matricula"] \
            else (r["orgao_pcrj"], r["admissao"], r["exoneracao"], r["cargo_pcrj"])
        pz["_postos"].setdefault(chave, {
            "cargo": r["cargo_pcrj"], "orgao": r["orgao_pcrj"], "admissao": r["admissao"],
            "exoneracao": r["exoneracao"], "matricula": r["matricula"]})
        pz["_cands"].add((r["cand_ano"], r["cand_cargo"], r["cand_cidade"]))
        if r["cand_cidade"]:
            pz["_cidades"].add(r["cand_cidade"])
    out = []
    for pz in pessoas.values():
        postos = sorted(pz["_postos"].values(), key=lambda p: p["admissao"] or "")
        cands = sorted(({"ano": a, "cargo": c, "cidade": ci} for a, c, ci in pz["_cands"]),
                       key=lambda c: c["ano"] or 0)
        # Identidade (19/11/2026, régua identidade_pessoa): sem documento comum é INDETERMINADO. O que os
        # dados permitem é EXPOR o homônimo: o TSE separa candidatos por CPF/título e a folha por matrícula.
        n_tse = (pessoas_tse or {}).get(pz["nome_norm"])
        n_pcrj = len({p["matricula"] for p in postos if p["matricula"]}) or None
        # várias matrículas podem ser a MESMA pessoa (readmissão): entram no motivo, não marcam homônimo
        homon = len(pz["_cidades"]) >= 3 or (n_tse or 0) >= 2
        motivo = IDENTIDADE_FALTA
        if (n_tse or 0) >= 2:
            motivo += f"; {n_tse} candidatos DIFERENTES (CPF/título distintos) têm este nome no TSE"
        if (n_pcrj or 0) >= 2:
            motivo += f"; {n_pcrj} matrículas com este nome na Prefeitura (readmissão ou homônimo)"
        out.append({
            "nome_norm": pz["nome_norm"], "nome_pcrj": pz["nome_pcrj"],
            "postos": postos, "n_postos": len(postos), "candidaturas": cands,
            "homonimo_provavel": homon,
            "identidade": "INDETERMINADO", "identidade_motivo": motivo,
            "pessoas_tse_com_o_nome": n_tse, "matriculas_com_o_nome": n_pcrj,
            "cand_ano_recente": max((c["ano"] for c in cands if c["ano"]), default=None),
        })
    out.sort(key=lambda p: (-(p["cand_ano_recente"] or 0), p["nome_pcrj"] or ""))
    return out


def competencias_mensais(ini_mes: int = 1, ini_ano: int = 2021,
                         fim: tuple[int, int] | None = None) -> list[tuple[int, int]]:
    """Todas as competências (mês,ano) de ini→fim (default: até a mais recente com dados)."""
    from compliance_agent.pcrj.cruzamento import competencia_mais_recente
    fm, fa = fim or competencia_mais_recente()
    out = []
    m, a = ini_mes, ini_ano
    while (a, m) <= (fa, fm):
        out.append((m, a))
        m += 1
        if m > 12:
            m, a = 1, a + 1
    return out


def coletar_mensal(anos: list[int] | None = None,
                   apenas_municipio: str | None = "RIO DE JANEIRO",
                   ini: tuple[int, int] = (1, 2021), workers: int = 2,
                   pausa: float = 0.4, db_path=None,
                   budget_s: float | None = None) -> dict:
    """Varre a folha da Prefeitura MÊS A MÊS (2021→hoje) atrás de candidatos que viraram
    comissionados. RESUMÍVEL: um checkpoint (data/pcrj_comiss_mensal.done) guarda as
    competências já concluídas — reiniciar retoma de onde parou. Throttle seguro (workers=2,
    pausa=0.4 = 0 bloqueios). Loop competência-externo p/ o checkpoint fazer sentido.
    ``budget_s``: para LIMPO antes do TimeoutStartSec do systemd (a competência em curso
    termina, a próxima não começa) — o unit deixa de morrer 'failed' no meio."""
    import json
    from pathlib import Path

    from compliance_agent.pcrj import db as _db2
    anos = anos or ANOS_MUNICIPAIS
    _db.inicializar(db_path)
    ckpt = (Path(db_path).parent if db_path else _db2.DB_PATH.parent) / "pcrj_comiss_mensal.done"
    feitas = set()
    if ckpt.exists():
        feitas = {tuple(x) for x in json.loads(ckpt.read_text() or "[]")}
    print("Baixando candidatos do TSE (RJ)…", flush=True)
    cands = _candidatos(anos, apenas_municipio)
    itens = list(cands.items())
    todas = [c for c in competencias_mensais(*ini) if tuple(c) not in feitas]
    print(f"{len(cands)} candidatos × {len(todas)} competências pendentes "
          f"({len(feitas)} já feitas)", flush=True)

    sessoes = [Sessao(pausa=pausa) for _ in range(workers)]
    agora = datetime.now(timezone.utc).isoformat()
    total_reg = abertas = 0
    t0 = time.monotonic()
    for (mes, ano) in todas:
        if budget_s and time.monotonic() - t0 > budget_s:
            print(f"orçamento de tempo esgotado ({budget_s:.0f}s) — parada limpa; "
                  f"{len(feitas)} competências no checkpoint, retomo na próxima rodada", flush=True)
            break
        def tarefa(i_item, mm=mes, aa=ano):
            i, (nn, info) = i_item
            sess = sessoes[i % workers]
            achados = {}
            consulta = sess.consultar_nome(info["nome"], mm, aa)
            if consulta is None:                 # a fonte não respondeu: não é «não encontrado»
                return nn, info, None
            for row in consulta:
                if normalizar(row.get("nome", "")) != nn:
                    continue
                if not _cargo_comissionado(row.get("cargo", "")):
                    continue
                adm_ano = _ano(row.get("admissao", ""))
                if not adm_ano or adm_ano < _ADM_MIN:
                    continue
                achados[row.get("matricula", "?")] = row
            return nn, info, achados

        # FASE 1 (lenta, HTTP): coleta TUDO sem tocar no DB (não segura lock durante os ~13 min)
        linhas = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            respostas = list(ex.map(tarefa, enumerate(itens)))
            if sem := [(i, itens[i]) for i, r in enumerate(respostas) if r[2] is None]:
                respostas = [r for r in respostas if r[2] is not None] + list(ex.map(tarefa, sem))
            sem_resposta = sum(r[2] is None for r in respostas)
            for nn, info, achados in respostas:
                for _mat, row in (achados or {}).items():
                    linhas.append((nn, row.get("nome"), row.get("cargo"), row.get("lotacao"),
                                   row.get("admissao"), row.get("exoneracao"), row.get("matricula"),
                                   info["cidade"], info["ano"], info["cargo"], agora))
        # FASE 2 (rápida): escreve numa transação CURTA, com retry se o banco estiver ocupado
        reg = 0
        for tentativa in range(6):
            try:
                con = _db.conectar(db_path)
                try:
                    con.executemany(
                        """INSERT OR REPLACE INTO pcrj_comissionado_candidato
                           (nome_norm,nome_pcrj,cargo_pcrj,orgao_pcrj,admissao,exoneracao,
                            matricula,cand_cidade,cand_ano,cand_cargo,coletado_em)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""", linhas)
                    con.commit()
                    reg = len(linhas)
                finally:
                    con.close()
                break
            except sqlite3.OperationalError as e:
                if "locked" in str(e).lower() and tentativa < 5:
                    time.sleep(10 * (tentativa + 1))   # backoff; NÃO marca a competência como feita
                    continue
                raise
        total_reg += reg
        # 30/12/2026: outubro a dezembro entraram como feitos com 0 registros — a fonte falhou, ou a folha não tinha saído
        if sem_resposta or not reg:
            abertas += 1
            print(f"  {mes:02d}/{ano}: {reg} registros, {sem_resposta} consulta(s) sem resposta — mês fica em aberto", flush=True)
            continue
        feitas.add((mes, ano))
        ckpt.write_text(json.dumps([list(c) for c in sorted(feitas)]))
        print(f"  {mes:02d}/{ano}: {reg} registros (total {total_reg})", flush=True)
    return {"competencias": len(todas), "registros": total_reg, "em_aberto": abertas}


if __name__ == "__main__":
    import sys
    if "--mensal" in sys.argv:
        print(coletar_mensal())
    else:
        print(coletar())
