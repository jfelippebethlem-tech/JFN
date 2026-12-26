# -*- coding: utf-8 -*-
"""folha_estado — folha do Executivo do Estado do RJ (GESPERJ): ativos, inativos e pensionistas.

22/12/2026 — COLETA POR ÓRGÃO, 100% DO MÊS EM ~70–80 s. A API publica o contrato em `/v3/api-docs` e aceita
`empCodigo`+`subempCodigo` (lista em `/hades/empresas`, 84 pares). Filtrada por órgão ela entrega a consulta INTEIRA de
qualquer tamanho (SEPM ativos: 86.084 linhas, 86.084 distintas); sem o órgão, acima de 1.000 linhas troca linhas por
cópias (cargo 418: 25.396 linhas, 4.756 distintas; o mesmo cargo COM o órgão: 25.395 distintas). Medido em 2026-09 e
2020-01: a soma dos órgãos é igual ao total do mês. As ~70–110 linhas idênticas que restam por mês são contracheques
reais com `numCcSigrh` próprio (44 de 44 conferidas) e são gravadas. O que segue abaixo é o histórico de 9/12.

9/12/2026 — A PAGINAÇÃO JSON DA API É QUEBRADA e a coleta passou a ser pelo CSV. Medido: a página 1 repete 49 das
50 linhas da página 0 (sem filtro, por cargo, em 2020 e 2026; `sort` ignorado); no cargo 1 de 2020-01 a paginação
inteira trouxe 51 linhas distintas de 83. Por isso `registros_folha` tinha 19–66 % do total (2026-09: 324.051 de
493.865). Agora: `/remuneracoes/csv` por PARTIÇÃO (cargo; vínculo para quem não tem cargo) traz o conjunto inteiro
(o do mês inteiro dá 504). O CSV repete linhas idênticas por artefato do servidor (1.000 em dobro e 349 em triplo no
vínculo 3; a consulta por matrícula de cada uma devolve 1 linha) e o `totalElements` conta as repetições — por isso
a conferência é a SOMA DAS LINHAS BRUTAS das partições contra o total, e o que se grava é a linha distinta. O CSV não
traz CPF: vem do que a base já sabe por (ID funcional, nome) e, faltando, da consulta `?matricula=` (1 pedido).
O histórico abaixo descreve a coleta antiga pela paginação, mantido como registro do que já se mediu.

A SPA https://www.rj.gov.br/remuneracao/ consome uma API REST aberta (descoberta no bundle
2026-07-17): ``/remuneracao/api/rest/remuneracoes?page=&size=&ano=&mes=``, com órgão, nome,
CPF mascarado (middle-6), cargo, vínculo e valores.
Regras da API: ``size`` ∈ [10, 50]; export CSV dá 504 (inviável); portanto paginação com pausa.

TAMANHO REAL (medido 31/07/26, competência 2026-06): ``totalElements = 909.916`` em 18.199 páginas
de 50 — e não os "~482 mil" que este docstring afirmava. O número importa porque define o quanto
fica de fora.

TETO DE JANELA (medido no mesmo dia): a partir da página **10.000** a API devolve HTTP 200 com a
MESMA fatia de 50 registros, indefinidamente. Numa varredura global isso limita a 10.000 × 50 =
500.000 de 909.916 (**55%**), e `size` não contorna (>50 → HTTP 400).

PARTIÇÃO POR CARGO (medido 01/08/26) — é o que derruba os 55%, mas NÃO leva a 100%. O que estava
escrito como limite de FONTE era limite do PARÂMETRO testado: `orgao`, `orgaoId`, `vinculo`,
`funcaoCargo`, `cargo`, `lotacao` e `folhaRef` são de fato ignorados (total continua 909.916), mas
**`codCargo` filtra** — `codCargo=403` devolve 17.000 registros em 340 páginas, só daquele cargo.
Como toda partição cabe muito abaixo das 10.000 páginas, a janela nunca é atingida. Os códigos vêm
de ``/remuneracoes/cargos`` (1.136 únicos na competência 2026-06) e a coleta varre cargo a cargo.

ALCANCE MEDIDO cargo a cargo (soma dos 1.136 `totalElements`): **681.876 de 909.916 = 74,9%**.
Os 228.040 que faltam **não têm cargo**: são pensionistas (orgao "RIOPREVIDENCIA PENSÕES", vínculo
PENSÃO, folhaRef "Pensionistas", `funcaoCargo: null`) e não existe balde de cargo nulo — `codCargo=0`
devolve `totalElements: 0` e valor inválido é ignorado (volta 909.916). Eles só aparecem na listagem
GLOBAL, e ali vale a janela de 10.000 páginas: amostra de 40 páginas uniformes (2.000 registros) deu
19,4% sem cargo → ≈96.750 dentro da janela, ou seja **~42% dos pensionistas seriam recuperáveis** por
uma passada global complementar (custo: 10.000 páginas). Os outros ~131 mil (14,4% do universo)
estão fora dos dois eixos. Enquanto essa passada não existir, a folha é de QUEM TEM CARGO — dizer
"folha do Estado" sem essa ressalva é dizer 75% chamando de 100%.

Coleta RESUMÍVEL: progresso em data/folha_estado_progresso.json ({competencia, cargo, pagina,
completa}); cada run continua do cargo e da página onde parou (teto ``paginas_por_run`` p/ caber no
cron do orquestrador). Só o ÚLTIMO cargo esgotado marca `completa` — parar por guarda de janela ou
por banco ocupado nunca marca. Grava em ``registros_folha`` (fonte=gesperj_estado), dedup por
(nome, cargo, orgao, matrícula) na competência.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx
from compliance_agent.collectors.arquivos import abrir_banco, dir_dados, gravar_atomico

_BASE = "https://www.rj.gov.br/remuneracao/api/rest"
_H = {"User-Agent": "Mozilla/5.0 (X11; Linux) JFN-Compliance/2.0"}
_FONTE = "gesperj_estado"
# lock de instância única, como constante para o teste não disputar o flock de um run em curso
_LOCK = dir_dados() / "folha_estado.lock"
# {competência: totalElements da API quando a varredura TERMINOU} — 4/12/2026: o progresso marcava «completa» e o
# coletor nunca mais olhava a competência; a API publica aos poucos (2026-11 varrida com 2.611 de 438.680; 2026-10
# abandonada com 1 de 495.154). Agora a competência é revarrida quando o total da API mudou desde a varredura.
_VARRIDAS = dir_dados() / "folha_estado_varridas_orgao.json"   # 22/12: nome novo = revarrer pelo método por órgão
_JANELA_COMPETENCIAS = 3          # as N mais recentes com dado são conferidas, da mais antiga para a mais nova
_SIZE = 50  # máximo aceito pela API (validação rejeita >50 e <10)
# TETO DE JANELA DO BACKEND. Medido em 31/07/26: a partir da página 10.000 a API devolve HTTP 200
# com a MESMA fatia de 50 registros (páginas 12825, 12826, 12840, 12864 e 17000 têm overlap 50/50),
# enquanto 2000/4000/6000/8000/9000 trazem conteúdo distinto. Não é erro — é sucesso repetido, que é
# pior: o coletor caminhava, o dedup descartava tudo (medido: 2.000 registros, 0 novos) e ao chegar
# em totalPages=18.199 marcaria a competência como COMPLETA com 575 de 909.916 linhas (0,06%).
# Na faixa válida o mesmo teste rendeu 458 novos em 2.000. `size` não contorna (>50 dá HTTP 400).
# Desde 22/12/2026 a leitura é por órgão, inteira, e não chega nessa página.

# Esperas pelo banco antes de desistir do lote: 15+30+...+90 s ≈ 5,5 min. A varredura completa
# leva horas e cruza com o `sweep_sei` (cron */30) escrevendo no mesmo compliance.db.
_ESPERAS_BANCO = 6


def _get(client: httpx.Client, params: dict) -> dict | None:
    for tent in range(4):
        try:
            r = client.get(f"{_BASE}/remuneracoes", params=params, headers=_H)
        except httpx.HTTPError:
            time.sleep(2 * (tent + 1))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code in (429, 502, 503, 504):
            time.sleep(4 * (tent + 1))
            continue
        return None
    return None


def contracheque(ano: int, mes: int, matricula: str, nome: str, client: httpx.Client | None = None) -> list[dict] | None:
    """As verbas de TODAS as folhas da pessoa no mês (`/remuneracoes/detalhe`): [{folha, vantagens, descontos}]. None = não deu para
    consultar por inteiro (fonte fora, sem matrícula, pessoa não achada): quem chama não conclui nada."""
    if not _id(matricula):
        return None
    with (client or httpx.Client(timeout=40)) as c:
        j = _get(c, {"page": 0, "size": _SIZE, "ano": ano, "mes": mes, "matricula": _id(matricula)})
        out = []
        for r in (j or {}).get("remuneracoes") or []:
            if r.get("nomeServidor") != nome:
                continue
            try:
                d = c.get(f"{_BASE}/remuneracoes/detalhe", headers=_H,
                          params={"numCcSigrh": r["numCcSigrh"], "sistemaOrigem": r["sistemaOrigem"]})
                v = d.json() if d.status_code == 200 else {}
            except (httpx.HTTPError, ValueError):
                return None
            if not v.get("vantagens"):
                return None
            out.append({"folha": r.get("folhaRef") or "", "vantagens": v["vantagens"], "descontos": v.get("descontos") or {}})
    return out or None


def ultima_competencia(client: httpx.Client) -> tuple[int, int] | None:
    """Competência mais recente com dado (a publicação atrasa alguns meses)."""
    a, m = date.today().year, date.today().month
    for _ in range(10):
        j = _get(client, {"page": 0, "size": 10, "ano": a, "mes": m})
        if j and j.get("totalElements"):
            return a, m
        a, m = (a - 1, 12) if m == 1 else (a, m - 1)
    return None


def _cpf_middle6(masc: str) -> str:
    """"***.889.157-**" → "XX889157XXX" (reusa o parser middle-6 canônico do projeto)."""
    from compliance_agent.resolucao_cpf import middle6
    m = middle6(masc)
    return f"XX{m}XXX" if m else ""


_STAGE = "folha_estado_stage"            # linhas da competência em coleta; viram registros_folha só no fim, juntas
_STAGE_PART = "folha_estado_stage_part"  # partições já lidas (é o progresso: retomada sem arquivo à parte)


_CSV_MAX = 70_000        # acima disto a consulta é partida por vínculo: a SEEDUC inteira (145 mil) estoura o proxy (504)
_CSV_TETO = 150_000       # maior CSV que ainda cabe nos 60 s do proxy (SEEDUC efetivos, 2020-01: 152 mil em 62 s)


def _json(client: httpx.Client, caminho: str) -> list:
    try:
        r = client.get(f"{_BASE}{caminho}", headers=_H, timeout=60)
        v = r.json() if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError):     # rede ou corpo não-JSON
        return []
    return v if isinstance(v, list) else []


def _contar(client: httpx.Client, ano: int, mes: int, filtro: dict) -> int | None:
    """`totalElements` da consulta; None = a API não respondeu (diferente de 0)."""
    j = _get(client, {"page": 0, "size": 10, "ano": ano, "mes": mes, **filtro})
    return None if j is None or j.get("totalElements") is None else int(j["totalElements"])


def particoes(client: httpx.Client, ano: int, mes: int) -> dict[str, tuple[dict, int]] | None:
    """{chave: (filtro, total)} das consultas que cobrem o mês INTEIRO: um órgão por consulta e, no órgão grande, um
    vínculo. None = não dá para provar que cobre tudo (lista ausente, consulta sem resposta ou soma ≠ total do mês)."""
    try:
        orgaos = [(int(e["id"]["empCodigo"]), int(e["id"]["subempCodigo"])) for e in _json(client, "/hades/empresas")]
        vinculos = sorted(int(v["codigo"]) for v in _json(client, "/remuneracoes/vinculos"))
    except (KeyError, TypeError, ValueError):
        return None
    total = _contar(client, ano, mes, {})
    if not orgaos or not vinculos or not total:
        return None
    out: dict[str, tuple[dict, int]] = {}
    for a, b in orgaos:
        f = {"empCodigo": a, "subempCodigo": b}
        n = _contar(client, ano, mes, f)
        if n is None:
            return None
        if n <= _CSV_MAX:
            out[f"e{a}/{b}"] = (f, n)
            continue
        for v in vinculos:
            fv = {**f, "codTipoVinculo": v}
            nv = _contar(client, ano, mes, fv)
            if nv is None:
                return None
            out[f"e{a}/{b}/v{v}"] = (fv, nv)
    out = {k: v for k, v in out.items() if v[1]}
    return out if sum(n for _, n in out.values()) == total else None


def ler(client: httpx.Client, ano: int, mes: int, filtro: dict, total: int, mapa: dict) -> list[list[str]] | None:
    """As linhas da partição (no formato do CSV), só se vierem INTEIRAS; senão None. CSV primeiro; o JSON paginado entra
    quando o CSV estoura o proxy (junho/2022, folha dobrada: 265.771 linhas) ou quando faltam em `mapa` mais CPFs do que
    a partição tem páginas (50 por pedido em vez de 1 pessoa por pedido), e preenche `mapa` com eles."""
    linhas = None if total > _CSV_TETO else _csv(client, ano, mes, filtro)
    if linhas is not None and not _inteira(client, ano, mes, filtro, linhas, total):
        linhas = None
    if linhas is None or len({(_id(x[3]), x[4]) for x in linhas} - mapa.keys()) > -(-total // _SIZE):
        paginadas = _paginado(client, ano, mes, filtro, total, mapa)
        linhas = linhas if linhas is not None else paginadas
    return linhas


def _inteira(client: httpx.Client, ano: int, mes: int, filtro: dict, linhas: list, total: int) -> bool:
    """Tantas linhas quantas o total, e cada linha repetida provada como contracheque próprio (`numCcSigrh` distintos)."""
    repetidas = {k: n for k, n in Counter(tuple(x) for x in linhas).items() if n > 1}
    if len(linhas) != total or len(repetidas) > max(20, total // 100):   # cópia em massa = defeito da consulta sem órgão
        return False
    for x, n in repetidas.items():
        j = _get(client, {"page": 0, "size": _SIZE, "ano": ano, "mes": mes, "matricula": _id(x[3]), **filtro})
        ids = {r.get("numCcSigrh") for r in (j or {}).get("remuneracoes") or []
               if r.get("nomeServidor") == x[4] and abs((r.get("valorLiquido") or 0) - _num(x[14])) < 0.01}
        if len(ids) < n:
            return False
    return True


def _paginado(client: httpx.Client, ano: int, mes: int, filtro: dict, total: int, mapa: dict) -> list[list[str]] | None:
    """A partição pelo JSON (com o órgão no filtro a paginação é estável). Inteira = `numCcSigrh` distintos == total."""
    def pagina(p: int):
        return (_get(client, {"page": p, "size": _SIZE, "ano": ano, "mes": mes, **filtro}) or {}).get("remuneracoes")
    regs: dict = {}
    with ThreadPoolExecutor(4) as ex:
        for rs in ex.map(pagina, range(-(-total // _SIZE))):
            for r in rs or []:
                regs[r["numCcSigrh"]] = r
    out = []
    for r in regs.values():
        mat, nome, cpf = (r.get("matriculaServidor") or "").strip(), r.get("nomeServidor") or "", _cpf_middle6(r.get("cpf") or "")
        if cpf:
            mapa.setdefault((_id(mat), nome), (cpf, mat))
        v = [f"{r.get(k) or 0:.2f}".replace(".", ",") for k in ("totalVantagens", "totalDescontos", "valorLiquido")]
        out.append([f"{mes:02d}/{ano}", r.get("folhaRef") or "", r.get("orgao") or "", mat, nome, r.get("vinculo") or "",
                    r.get("funcaoCargo") or "", "", "", "", r.get("cargaHoraria") or "", "", *v, r.get("lotacao") or ""])
    return out if len(out) == total else None


def _csv(client: httpx.Client, ano: int, mes: int, filtro: dict) -> list[list[str]] | None:
    """Linhas BRUTAS (com as repetições do servidor) do CSV da partição, sem o cabeçalho. None = não veio."""
    for tent in range(4):
        try:
            r = client.get(f"{_BASE}/remuneracoes/csv", params={"ano": ano, "mes": mes, **filtro}, headers=_H,
                           timeout=300)
        except httpx.HTTPError:
            time.sleep(2 * (tent + 1))
            continue
        if r.status_code == 200:
            linhas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
            if not linhas or linhas[0][:5] != _CABECALHO[:5]:
                return None                  # corpo que não é o CSV esperado (página de erro com 200)
            return [x for x in linhas[1:] if len(x) >= len(_CABECALHO)]
        if r.status_code in (429, 502, 503, 504):
            time.sleep(4 * (tent + 1))
            continue
        return None
    return None


_CABECALHO = ["Competência", "Folha", "Órgão", "ID Funcional do Servidor", "Nome do Servidor", "Vínculo", "Cargo",
              "Regime Jurídico", "Data de Exercício", "Data de Aposentadoria", "Carga Horária", "Data de Exoneração",
              "Total Vantagens", "Total Descontos", "Remuneração Líquida", "Lotação"]


def _num(v: str) -> float:
    """"19.681,33" → 19681.33 (vazio → 0)."""
    return float(v.replace(".", "").replace(",", ".")) if v.strip() else 0.0


def _id(matricula: str) -> str:
    """ID funcional do CSV ↔ matrícula da API sem o dígito ("50959204-2" → "50959204"), sem zeros à esquerda."""
    return (matricula or "").split("-")[0].strip().lstrip("0")


def _mapa_cpf(con) -> dict[tuple[str, str], tuple[str, str]]:
    """(ID, nome) → (cpf middle-6, matrícula com dígito) do que a base já tem. Por (ID, nome) e não só ID: medido em
    9/12, 297 IDs da base têm mais de uma pessoa (um deles, centenas) — ID sozinho trocaria o CPF de gente."""
    m: dict[tuple[str, str], tuple[str, str]] = {}
    for mat, nome, cpf in con.execute("SELECT matricula, nome, cpf FROM registros_folha WHERE fonte=? "
                                      "AND coalesce(cpf,'')<>'' AND coalesce(matricula,'')<>''", (_FONTE,)):
        m.setdefault((_id(mat), nome), (cpf, mat))
    return m


def _cpf_api(client: httpx.Client, ano: int, mes: int, ident: str, nome: str) -> tuple[str, str] | None:
    """CPF (middle-6) e matrícula pela consulta `?matricula=` (page 0 — só a paginação é quebrada). None = a API não
    respondeu (tentar de novo depois); ("", ident) = respondeu e não há a pessoa com esse nome."""
    j = _get(client, {"page": 0, "size": _SIZE, "ano": ano, "mes": mes, "matricula": ident})
    if j is None:
        return None
    for r in j.get("remuneracoes") or []:
        if r.get("nomeServidor") == nome and _id(r.get("matriculaServidor") or "") == ident:
            return _cpf_middle6(r.get("cpf") or ""), (r.get("matriculaServidor") or ident).strip()
    return "", ident


def _total_api(client: httpx.Client, ano: int, mes: int) -> int:
    j = _get(client, {"page": 0, "size": 10, "ano": ano, "mes": mes}) or {}
    return int(j.get("totalElements") or 0)


def _varridas() -> dict:
    try:
        v = json.loads(_VARRIDAS.read_text())
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):           # ausente ou corrompido: nada varrido
        return {}


def _alvo(client: httpx.Client, con, ultima: tuple[int, int]) -> tuple[str, int] | None:
    """A competência mais ANTIGA (entre as `_JANELA_COMPETENCIAS` mais recentes) que falta: não varrida até o fim com
    o total ATUAL da API (a API publica aos poucos). None = todas em dia. Não compara com a contagem do banco: o
    total da API conta as linhas repetidas do servidor, a base guarda as distintas."""
    a, m = ultima
    comps = []
    for _ in range(_JANELA_COMPETENCIAS):
        comps.append((a, m))
        a, m = (a - 1, 12) if m == 1 else (a, m - 1)
    feitas = _varridas()
    for a, m in reversed(comps):
        comp = f"{a:04d}-{m:02d}"
        api = _total_api(client, a, m)
        if api and feitas.get(comp) != api:
            return comp, api
    return None


def _preparar(con) -> None:
    cols = {r[1] for r in con.execute("PRAGMA table_info(registros_folha)")}
    if "matricula" not in cols:   # matrícula desambigua homônimos (2 "JOSE DA SILVA" PROFESSOR no mesmo órgão)
        con.execute("ALTER TABLE registros_folha ADD COLUMN matricula VARCHAR(30)")
    con.execute(f"CREATE TABLE IF NOT EXISTS {_STAGE} (competencia TEXT, particao TEXT, cpf TEXT, nome TEXT, "
                "orgao_nome TEXT, cargo TEXT, vinculo TEXT, bruta REAL, liquida REAL, descontos REAL, matricula TEXT)")
    con.execute(f"CREATE TABLE IF NOT EXISTS {_STAGE_PART} (competencia TEXT, particao TEXT, brutas INTEGER, "
                "distintas INTEGER, PRIMARY KEY (competencia, particao))")
    # progresso do método antigo (partição por cargo/vínculo, até 22/12/2026) não se mistura com o de agora
    for tab in (_STAGE, _STAGE_PART):
        con.execute(f"DELETE FROM {tab} WHERE particao NOT LIKE 'e%'")
    con.commit()


def _escrever(con, fn) -> bool:
    """Transação com espera pelo banco (o `sweep_sei` escreve no mesmo compliance.db). False = ocupado demais."""
    for tent in range(_ESPERAS_BANCO):
        try:
            with con:
                fn()
            return True
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() and "busy" not in str(e).lower():
                raise
            time.sleep(15 * (tent + 1))
    return False


def coletar(segundos: float = 600, pausa: float = 0.35, db_path: str | None = None) -> dict:
    """Coleta a competência-alvo partição a partição pelo CSV, dentro de `segundos`; retoma de onde parou (as
    partições lidas ficam em `_STAGE_PART`). Quando todas foram lidas, a competência inteira SUBSTITUI a anterior em
    `registros_folha` numa só transação — o banco nunca fica com mês pela metade. Lock de instância única."""
    import fcntl
    inicio = time.monotonic()
    lock = open(_LOCK, "w")  # noqa: SIM115 — vive até o fim do run
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return {"fonte": _FONTE, "erro": "já em execução (lock)", "particoes": 0, "novos": 0}
    con = abrir_banco(db_path)
    con.execute("PRAGMA busy_timeout=60000")
    tot = {"fonte": _FONTE, "particoes": 0, "linhas": 0, "sem_cpf": 0, "erros": 0}
    try:
        _preparar(con)
        with httpx.Client(timeout=60) as client:
            em_curso = con.execute(f"SELECT competencia FROM {_STAGE_PART} ORDER BY competencia LIMIT 1").fetchone()
            if em_curso:                       # terminar a começada antes de pular para outra
                comp = em_curso[0]
            else:
                ult = ultima_competencia(client)
                if not ult:
                    return {**tot, "erro": "nenhuma competência com dado (API fora?)"}
                alvo = _alvo(client, con, ult)
                if alvo is None:            # nada a coletar: o tempo vai para os CPFs pendentes
                    return {**tot, "competencia": f"{ult[0]:04d}-{ult[1]:02d}", "completa": True,
                            **_completar_cpf(client, con, inicio + segundos, pausa)}
                comp = alvo[0]
            ano, mes = int(comp[:4]), int(comp[5:7])
            tot["competencia"] = comp
            partes = particoes(client, ano, mes)
            if not partes:
                return {**tot, "erro": "partições por órgão não somam o total do mês (ou API sem resposta) — não coleta"}
            feitas = {r[0] for r in con.execute(f"SELECT particao FROM {_STAGE_PART} WHERE competencia=?", (comp,))}
            mapa = _mapa_cpf(con)
            for part, (filtro, n_api) in partes.items():
                if part in feitas:
                    continue
                if time.monotonic() - inicio > segundos:
                    break
                brutas = ler(client, ano, mes, filtro, n_api, mapa)
                if brutas is None:
                    tot["erros"] += 1
                    break
                linhas = []
                for x in brutas:
                    ident, nome = _id(x[3]), x[4]
                    cpf, mat = mapa.get((ident, nome), ("", ident))   # sem CPF conhecido: pendente, `_completar_cpf`
                    tot["sem_cpf"] += not cpf
                    linhas.append((comp, part, cpf, nome, x[2], x[6], x[5][:50], _num(x[12]), _num(x[14]),
                                   _num(x[13]), mat))

                def _gravar_part(linhas=linhas, n=len(brutas), part=part):
                    con.execute(f"DELETE FROM {_STAGE} WHERE competencia=? AND particao=?", (comp, part))
                    con.executemany(f"INSERT INTO {_STAGE} VALUES (?,?,?,?,?,?,?,?,?,?,?)", linhas)
                    con.execute(f"INSERT OR REPLACE INTO {_STAGE_PART} VALUES (?,?,?,?)", (comp, part, n, n))   # `ler` só devolve inteira
                if not _escrever(con, _gravar_part):
                    tot["erro"] = "banco ocupado por outro processo — run encerrado sem perder lugar"
                    return tot
                feitas.add(part)
                tot["particoes"] += 1
                tot["linhas"] += len(linhas)
                time.sleep(pausa)
            tot.update(particoes_total=len(partes), particoes_feitas=len(feitas & partes.keys()))
            tot["completa"] = partes.keys() <= feitas
            if tot["completa"]:
                tot.update(_fechar(client, con, comp, ano, mes))
            tot.update(_completar_cpf(client, con, inicio + segundos, pausa))
    finally:
        con.close()
        lock.close()  # solta o flock
    return tot


def _completar_cpf(client: httpx.Client, con, prazo: float, pausa: float) -> dict:
    """Preenche o CPF das linhas que entraram sem ele (pessoa que a base ainda não conhecia — medido 9/12: os ~100 mil
    pensionistas por mês, que a paginação nunca trouxe), da competência mais recente para trás, até `prazo`
    (time.monotonic). Uma consulta `?matricula=` por pessoa vale para TODAS as competências dela (mesmo ID e nome)."""
    r = {"cpf_consultados": 0, "cpf_preenchidos": 0}
    pend = con.execute("SELECT matricula, nome, max(competencia) FROM registros_folha WHERE fonte=? AND "
                       "coalesce(cpf,'')='' AND coalesce(matricula,'')<>'' AND instr(matricula,'-')=0 "
                       "GROUP BY matricula, nome ORDER BY 3 DESC", (_FONTE,)).fetchall()
    r["cpf_pendentes"] = len(pend)
    for ident, nome, comp in pend:
        if time.monotonic() > prazo:
            break
        cm = _cpf_api(client, int(comp[:4]), int(comp[5:7]), ident, nome)
        r["cpf_consultados"] += 1
        if cm is None:
            break                                # API sem resposta: o resto fica para o próximo run
        cpf, mat = cm
        # não achada (cpf "") vira matrícula com "-?" para não ser consultada todo dia; o CPF segue vazio (PENDENTE)
        mat = mat if cpf else f"{ident}-?"
        if not _escrever(con, lambda: con.execute(
                "UPDATE registros_folha SET cpf=?, matricula=? WHERE fonte=? AND matricula=? AND nome=? "
                "AND coalesce(cpf,'')=''", (cpf, mat, _FONTE, ident, nome))):
            break
        r["cpf_preenchidos"] += bool(cpf)
        time.sleep(pausa)
    return r


def _fechar(client: httpx.Client, con, comp: str, ano: int, mes: int) -> dict:
    """Todas as partições lidas: ACRESCENTA a `registros_folha` as linhas que a base ainda não tem (chave nome, cargo,
    órgão, valor) numa transação. Não substitui: a coleta antiga tem linhas reais (a API republica o mês e uma pessoa pode
    sair dele); apagar o que já se viu publicado seria perder registro."""
    api = _total_api(client, ano, mes)
    soma, parts, completas = con.execute(
        f"SELECT coalesce(sum(brutas),0), count(*), coalesce(sum(brutas=distintas),0) FROM {_STAGE_PART} "
        "WHERE competencia=?", (comp,)).fetchone()
    antes = con.execute("SELECT count(*) FROM registros_folha WHERE fonte=? AND competencia=?",
                        (_FONTE, comp)).fetchone()[0]
    r = {"total_api": api, "soma_brutas": soma, "diferenca_api": api - soma, "antes": antes,
         "particoes_completas": completas, "particoes_incompletas": parts - completas}
    if not api:
        return {**r, "erro": "total da API indisponível no fechamento — tenta de novo"}
    # chave com o valor bruto: a mesma pessoa tem uma linha por folha (Mensal, 13º, OPERACOES SEGOV…) — a coleta antiga
    # guardava uma só; sem o valor na chave, a folha extra de quem já estava na base nunca entraria
    tem = {(n, c or "", o or "", round(b or 0, 2)) for n, c, o, b in con.execute(
        "SELECT nome, cargo, orgao_nome, remuneracao_bruta FROM registros_folha WHERE fonte=? AND competencia=?",
        (_FONTE, comp))}
    novas = [x for x in con.execute(f"SELECT cpf,nome,orgao_nome,cargo,vinculo,competencia,bruta,liquida,descontos,"
                                    f"matricula FROM {_STAGE} WHERE competencia=?", (comp,))
             if (x[1], x[3] or "", x[2] or "", round(x[6] or 0, 2)) not in tem]

    def _acrescentar():
        con.executemany("INSERT INTO registros_folha (cpf,nome,orgao_codigo,orgao_nome,cargo,vinculo,competencia,"
                        "remuneracao_bruta,remuneracao_liquida,abonos,descontos,matricula,fonte,created_at) "
                        f"VALUES (?,?,'',?,?,?,?,?,?,0,?,?,'{_FONTE}',datetime('now'))", novas)
        con.execute(f"DELETE FROM {_STAGE} WHERE competencia=?", (comp,))
        con.execute(f"DELETE FROM {_STAGE_PART} WHERE competencia=?", (comp,))
    if not _escrever(con, _acrescentar):
        return {**r, "erro": "banco ocupado no fechamento — as partições ficam, o fechamento é refeito no próximo run"}
    v = _varridas()
    v[comp] = api
    gravar_atomico(_VARRIDAS, json.dumps(v))
    # conferida só com TODA partição completa e a soma batendo; senão a lacuna fica DECLARADA no retorno, nunca 0
    return {**r, "acrescentadas": len(novas), "depois": antes + len(novas),
            "conferida": completas == parts and soma == api}


if __name__ == "__main__":
    import sys
    seg = float(sys.argv[1]) if len(sys.argv) > 1 else 600
    print(json.dumps(coletar(segundos=seg), ensure_ascii=False), flush=True)
