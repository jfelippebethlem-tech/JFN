# -*- coding: utf-8 -*-
"""Cruza os servidores da Câmara/Prefeitura com CANDIDATURAS eleitorais (TSE dados abertos).

ESCOPO (decisão do dono): SOMENTE o **estado do Rio de Janeiro e seus 92 municípios** —
nunca outros estados. Por isso usamos exclusivamente o CSV do estado (`*_RJ.csv`), jamais
o `*_BRASIL.csv`, e ainda filtramos `SG_UF == 'RJ'` por segurança. O arquivo do RJ traz
TODOS os candidatos em qualquer MUNICÍPIO fluminense — cobrindo o caso "foi candidato em
OUTRA cidade" (Niterói, Belford Roxo, São Gonçalo...) dentro do RJ. O CPF vem mascarado
nos dados abertos → o casamento é por NOME normalizado (indício, não prova).

Colunas mapeadas por CABEÇALHO (não posição): o layout do TSE MUDA entre anos
(2016 usa códigos numéricos onde 2024 traz descrições) — mapear por nome é robusto.
Capturamos, além do município/cargo/partido: SG_UF_NASCIMENTO (naturalidade — "de onde a
pessoa é", preenchido ~99% mesmo em 2024; título/CPF vêm redigidos por LGPD) e
DS_SIT_TOT_TURNO (resultado: ELEITO/SUPLENTE/NÃO ELEITO → sinal forte "eleito em outra cidade").

Flag `outra_cidade` = município da candidatura ≠ RIO DE JANEIRO.
"""
from __future__ import annotations

import csv
import io
import sqlite3
import time
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
import urllib3

from compliance_agent.collectors.arquivos import gravar_atomico
from compliance_agent.pcrj import db as _db
from compliance_agent.pcrj.nomes import normalizar
from compliance_agent.pcrj.origem import uf_do_titulo

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_URL = "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_{ano}.zip"
# Municipais (NM_UE = município → habilita "outra cidade") + gerais (candidatura em si).
# Municipais do Rio: 2012, 2016, 2020, 2024 · gerais: 2014, 2018, 2022. O dono pediu "as
# eleições anteriores se possível" — a série vai a 2012, que é o limite em que o layout do TSE
# ainda traz `NM_UE` como município no arquivo estadual.
ANOS_PADRAO = [2026, 2024, 2022, 2020, 2018, 2016, 2014, 2012]   # 2026: eleição geral em curso
_RIO = "RIO DE JANEIRO"

# valores "vazios/redigidos" do TSE que não devem virar dado
_NULOS = {"", "#NULO", "#NE", "-1", "-3", "-4", "NÃO DIVULGÁVEL", "NAO DIVULGAVEL",
          "NÃO INFORMADO", "#NULO#"}


def _limpo(v: str) -> str:
    v = (v or "").strip()
    return "" if v.upper() in _NULOS else v


def _idx(header: list[str]) -> dict:
    """Mapa nome-da-coluna → índice (robusto entre anos)."""
    return {c.strip().upper(): i for i, c in enumerate(header)}


def _nomes_servidores(con, *, com_prefeitura: bool = True) -> set[str]:
    """Nomes normalizados do universo de 'nomeados': Câmara **e** folha da Prefeitura.

    A Câmara sozinha dá ~5 mil nomes e explicava as 142 candidaturas casadas até 2026-08-05. A
    folha da Prefeitura (`pcrj_folha_pref`, 12,1 mi de linhas · **263.989 pessoas distintas**,
    competências 2020-12 a 2026-05) é o universo que o dono pediu — exatamente a janela das
    gestões Eduardo Paes / Eduardo Cavaliere.

    O casamento é por NOME normalizado e continua sendo INDÍCIO, não prova: o CPF vem mascarado
    nos dados abertos do TSE e a folha da Prefeitura não traz CPF nenhum. Homônimo é frequente em
    base desse tamanho — quem decide a certeza é a análise, com as travas já usadas na perícia de
    benefícios (município, janela de vínculo, fragmento de CPF quando existir).
    """
    alvos = {r[0] for r in con.execute(
        "SELECT DISTINCT nome_norm FROM pcrj_camara_servidores WHERE nome_norm<>''")}
    if com_prefeitura:
        try:
            alvos |= {r[0] for r in con.execute(
                "SELECT DISTINCT nome_norm FROM pcrj_folha_pref WHERE nome_norm<>''")}
        except sqlite3.Error as exc:   # base sem a tabela da folha ainda: segue só com a Câmara
            print(f"  [alvos] folha da Prefeitura indisponível ({str(exc)[:70]})", flush=True)
    return alvos


def _vencido(ano: int, cache) -> bool:
    """O TSE regera o arquivo (o de 29/09/2026 não tinha o resultado da eleição): cópia de mais de 7 dias confere a data de lá."""
    feito = cache.stat().st_mtime
    if time.time() - feito < 7 * 86400:
        return False
    try:
        r = requests.head(_URL.format(ano=ano), verify=False, timeout=60)
        r.raise_for_status()
        return parsedate_to_datetime(r.headers["Last-Modified"]).timestamp() > feito
    except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
        print(f"  [{ano}] não deu para conferir a data no TSE ({exc}); segue a cópia local", flush=True)
        return False


def _com_cpf(bruto: bytes) -> int:
    linhas = csv.DictReader(io.StringIO(bruto.decode("latin-1")), delimiter=";")
    return sum(1 for r in linhas if len(c := (r.get("NR_CPF_CANDIDATO") or "").strip()) == 11 and c.isdigit())


def _pior(novo: bytes, velho: bytes) -> bool:
    """O arquivo novo perdeu linhas ou o CPF (como o de 2024): a cópia local continua valendo."""
    return novo.count(b"\n") < 0.9 * velho.count(b"\n") or _com_cpf(novo) < 0.9 * _com_cpf(velho)


def _csv_do_ano(ano: int, uf_arquivo: str = "RJ") -> bytes | None:
    """Bytes do CSV do estado: a cópia local, renovada quando o TSE publica outra; sem cópia, baixa e guarda."""
    from compliance_agent.pcrj.comissionados_candidatos import _cache_path
    cache = _cache_path(ano) if uf_arquivo == "RJ" else None
    local = cache.read_bytes() if cache is not None and cache.exists() else None
    if local is not None and not _vencido(ano, cache):
        print(f"  [{ano}] usando CACHE local ({cache.name})", flush=True)
        return local
    try:
        r = requests.get(_URL.format(ano=ano), verify=False, timeout=300)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            suf = f"_{uf_arquivo}.csv".lower()
            alvo_csv = next((nm for nm in z.namelist() if nm.lower().endswith(suf)), None)
            if not alvo_csv:
                print(f"  [{ano}] sem CSV _{uf_arquivo}", flush=True)
                return local
            bruto = z.read(alvo_csv)
    except (requests.RequestException, zipfile.BadZipFile) as exc:
        print(f"  [{ano}] ERRO download: {exc} — {'segue a cópia' if local else 'sem cache'} local", flush=True)
        return local
    if local is not None and _pior(bruto, local):
        print(f"  [{ano}] o arquivo novo do TSE veio com menos linhas ou menos CPF: mantida a cópia local", flush=True)
        return local
    if cache is not None:
        gravar_atomico(cache, bruto)
    return bruto


def _processar_ano(ano: int, alvos: set[str], con, uf_arquivo: str = "RJ") -> int:
    """Lê o CSV do estado do ano (cache local ou download), filtra pelos nomes-alvo e grava. Retorna nº.

    29/09/2026: o CDN do TSE recusa (403) os IPs de nuvem — o CSV do RJ passa a vir do cache
    `data/tse_cache/consulta_cand_{ano}_RJ.csv` (o mesmo de `comissionados_candidatos`), preenchido pelo
    download quando ele funciona ou por `tools/tse_importar.py` com o arquivo trazido de fora da nuvem."""
    bruto = _csv_do_ano(ano, uf_arquivo)
    if bruto is None:
        return 0
    n = 0
    agora = datetime.now(timezone.utc).isoformat()
    with io.BytesIO(bruto) as fh:
        texto = io.TextIOWrapper(fh, encoding="latin-1", newline="")
        leitor = csv.reader(texto, delimiter=";")
        header = next(leitor, None)
        if not header:
            return 0
        ix = _idx(header)
        c_uf = ix.get("SG_UF")
        c_nome = ix.get("NM_CANDIDATO")
        c_munic = ix.get("NM_UE")
        if c_uf is None or c_nome is None or c_munic is None:
            print(f"  [{ano}] cabeçalho inesperado — pulando", flush=True)
            return 0
        c_urna = ix.get("NM_URNA_CANDIDATO", ix.get("NM_URNA"))
        c_cargo = ix.get("DS_CARGO")
        c_part = ix.get("SG_PARTIDO")
        c_sit = ix.get("DS_SITUACAO_CANDIDATURA", ix.get("DS_SITUACAO"))
        c_nasc = ix.get("SG_UF_NASCIMENTO")
        c_munnasc = ix.get("NM_MUNICIPIO_NASCIMENTO")   # existe em anos antigos (2016)
        c_titulo = ix.get("NR_TITULO_ELEITORAL_CANDIDATO")  # anos que não redigem
        c_res = ix.get("DS_SIT_TOT_TURNO")
        c_anoele = ix.get("ANO_ELEICAO")

        def cell(row, i):
            return row[i] if (i is not None and i < len(row)) else ""

        for row in leitor:
            if len(row) <= c_munic or len(row) <= c_nome or len(row) <= c_uf:
                continue
            if (row[c_uf] or "").strip().upper() != "RJ":
                continue                    # fronteira RJ-only (defensivo; o arquivo já é do RJ)
            nn = normalizar(row[c_nome])
            if nn not in alvos:
                continue
            munic = (cell(row, c_munic) or "").strip().upper()
            resultado = _limpo(cell(row, c_res))
            ru = resultado.upper()
            eleito = 1 if ("ELEIT" in ru and "NÃO" not in ru and "NAO" not in ru) else 0
            try:
                ano_ele = int(cell(row, c_anoele) or ano)
            except ValueError:
                ano_ele = ano
            uf_alist = uf_do_titulo(cell(row, c_titulo))
            con.execute(
                """INSERT INTO tse_candidatura
                   (nome_norm,nome_tse,nome_urna,ano,cargo,municipio,uf,partido,
                    situacao,outra_cidade,uf_nascimento,resultado,eleito,
                    municipio_nascimento,uf_alistamento,coletado_em)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT DO UPDATE SET situacao=excluded.situacao, resultado=excluded.resultado,
                     eleito=excluded.eleito, coletado_em=excluded.coletado_em
                   WHERE excluded.resultado NOT IN ('', '2º TURNO') AND excluded.resultado IS NOT resultado""",
                (nn, cell(row, c_nome).strip(), cell(row, c_urna).strip(),
                 ano_ele, cell(row, c_cargo).strip(), munic, cell(row, c_uf).strip(),
                 cell(row, c_part).strip(), _limpo(cell(row, c_sit)),
                 1 if munic and munic != _RIO else 0,
                 _limpo(cell(row, c_nasc)), resultado, eleito,
                 _limpo(cell(row, c_munnasc)), uf_alist, agora))
            n += 1
    con.commit()
    return n


def coletar(anos: list[int] | None = None, db_path=None, *, com_prefeitura: bool = True) -> dict:
    _db.inicializar(db_path)
    con = _db.conectar(db_path)
    alvos = _nomes_servidores(con, com_prefeitura=com_prefeitura)
    total = 0
    try:
        for ano in (anos or ANOS_PADRAO):
            k = _processar_ano(ano, alvos, con)
            total += k
            print(f"  [{ano}] {k} candidaturas casadas", flush=True)
        distintos = con.execute(
            "SELECT COUNT(DISTINCT nome_norm) n FROM tse_candidatura").fetchone()["n"]
        outra = con.execute(
            "SELECT COUNT(DISTINCT nome_norm) n FROM tse_candidatura WHERE outra_cidade=1").fetchone()["n"]
        eleitos_fora = con.execute(
            "SELECT COUNT(DISTINCT nome_norm) n FROM tse_candidatura "
            "WHERE outra_cidade=1 AND eleito=1").fetchone()["n"]
    finally:
        con.close()
    return {"servidores_alvo": len(alvos), "candidaturas": total,
            "pessoas_candidatas": distintos, "candidatas_outra_cidade": outra,
            "eleitas_outra_cidade": eleitos_fora}


if __name__ == "__main__":
    print(coletar())
