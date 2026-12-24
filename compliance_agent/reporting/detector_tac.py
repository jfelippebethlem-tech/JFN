# -*- coding: utf-8 -*-
"""
Detector determinístico RF-TAC — pagamento FORA de contrato regular por TERMO DE AJUSTE DE CONTAS /
INDENIZAÇÃO / RECONHECIMENTO DE DÍVIDA.

O achado central do caso IDESI/FSERJ codificado como PADRÃO: parte relevante do valor pago a um CNPJ (ou
sistemicamente por uma UG) não sai de um contrato regular licitado, mas de "Termo de Ajuste de Contas" (TAC),
"indenização" ou "reconhecimento de dívida" — instrumentos de regularização *a posteriori* (art. 59, par. único,
Lei 8.666/93; art. 149 Lei 14.133/21) que, quando recorrentes e em alto valor, indicam contratação informal/
emergencial perpetuada e fuga ao dever de licitar.

Função PURA e testável (recebe linhas (valor, observacao) ou um DB path). HONESTO: o % é um indício
quantitativo, não acusação; INDISPONÍVEL (sem `observacao`) ≠ 0%. A regex casa o texto livre da OB.

FONTE (21/11/2026, revisão crítica D4): VALOR = OB PAGA do SIAFE (`ob_orcamentaria_siafe`, régua única
`cruzamentos_intel._ob_paga`); a OBSERVAÇÃO — onde o marcador de TAC vive, e que o SIAFE não traz — é lida da
MESMA OB no espelho TFE (número + UG), como em `tools/tac_ranking_ugs.py`. OB paga sem par no espelho conta como
sem observação. Até esta data o detector somava `ordens_bancarias.valor` (espelho) como "pago". Exercício fora da
cobertura do SIAFE vai em `cobertura_siafe` (INDISPONÍVEL/PARCIAL) — o % é do que foi lido, nunca do espelho.

Quem consome:
  • `/relatorio` (reporting/inteligencia._red_flags) → RF-TAC por CNPJ.
  • Lex §II-E (via rede_fachada) → entra no pacote de sinais e na investigação DD.
"""
from __future__ import annotations

import os
import re
import logging
import sqlite3
from functools import lru_cache
from pathlib import Path

from compliance_agent.reporting.intel_base import SQL_CREDOR_PJ_SIAFE, SQL_CREDOR_TERCEIRO_SIAFE, reais as _moeda, so_digitos as _digitos
from compliance_agent.ugs import nome_canonico

logger = logging.getLogger(__name__)

# Regex (pedido do dono): casa os instrumentos de regularização fora de contrato regular no texto livre da OB.
# "RECONHEC...DIVIDA" tolera "RECONHECIMENTO DE DÍVIDA" (a frase natural) — janela de até 12 chars.
_RX_TAC = re.compile(r"AJUSTE DE CONTAS|INDENIZ|RECONHEC.{0,12}D[IÍ]VIDA", re.IGNORECASE)

# 24/12/2026: quem digita a OB também escreve «Ajustes de Contas», «Ajuste Contratual de Contas» ou só a sigla; a régua acima não via
# nada disso. Sozinha, a sigla engana: é também Ajustamento de CONDUTA (metrô, CSN, recursos do FUNDRHI) e abreviação de Termo de
# Colaboração (entidades da Assistência Social). Lidas 52 OBs que entravam, as 22 maiores e 30 sorteadas, para separar.
_RX_TAC_ESCRITO = re.compile(r"AJUSTES?(?: CONTRATUA(?:L|IS))? DE CONTAS|(?:SEM|AUS[ÊE]NCIA DE)(?: A| PR[ÉE]VIA| DEVIDA)* COBERTURA CONTRAT|"
                             r"FORA DO PER[ÍI]ODO (?:VIGENTE|DE VIG[ÊE]NCIA)", re.IGNORECASE)
_RX_SIGLA = re.compile(r"\bTAC\b", re.IGNORECASE)
_RX_SIGLA_DE_OUTRA_COISA = re.compile(r"CONDUTA|VISTORIA (?:T[ÉE]CNICA |PARA )|FUNDRHI|COMPENSA[ÇC][ÃA]O AMBIENTAL|TERMO DE COLABORA|TOMOGRAF",
                                      re.IGNORECASE)

# «Indenização» também é o nome de despesa que nada tem com serviço prestado sem contrato (24/12/2026, lidas as OBs que casavam só por
# INDENIZ): R$ 1,5 bi dos ativos da CEDAE, R$ 426 mi do acordo de fim da concessão das barcas, benfeitoria, férias, sentença, seguro.
# Quem traz marca própria de TAC fica, mesmo citando uma dessas palavras.
_RX_TAC_FIRME = re.compile(r"AJUSTES? DE CONTAS|RECONHEC.{0,12}D[IÍ]VIDA|\bTAC\b|COBERTURA CONTRATUAL", re.IGNORECASE)
_RX_OUTRA_INDENIZACAO = re.compile(
    r"DESAPROPRIA|N[ÃA]O AMORTIZAD|TERMO DE ACORDO|\bCONCESS[ÃA]O D[OE]|BENFEITORIA|REALOCA[ÇC]|INTERVEN[ÇC][ÕO]ES F[ÍI]SICAS|"
    r"F[ÉE]RIAS.{0,60}N[ÃA]O (?:GOZAD|USUFRU)|INDENIZ\w*[ :–-]*(?:DE |DA DOBRA DE |POR )?F[ÉE]RIAS|LICEN[ÇC]AS?.{0,3}(?:PR[ÊE]MIO|MATERNIDADE)|PEC[ÚU]NIA|"
    r"P[ÓO]S.?MORTE|BENEF[ÍI]CIO.{0,24}INDENIZ|41\.505|[ÓO]BITO|FALECI|TRABALHIST|CONTRAT\w+ DE TRABALHO|AVISO PR[ÉE]VIO|DI[ÁA]RIAS? DE VIAGEM|"
    r"SENTEN[ÇC]A|(?<!RECUPERA[ÇC][ÃA]O )JUDICIA|PRECAT[ÓO]RIO|SEGURO (?:TOTAL|PATRIMONIAL)|AP[ÓO]LICE|RESTITUI[ÇC]|INADIMPLEMENTO DA EMPRESA|"
    r"EX.?SERVIDOR|EXONERA|GESTANTE|TERMO DE APOSTIL", re.IGNORECASE)


def e_tac(obs: str | None) -> bool:
    """A observação da OB descreve serviço indenizado sem contrato? É a régua única: medição, lista por unidade e ranking."""
    t = obs or ""
    if _RX_TAC.search(t) and (_RX_TAC_FIRME.search(t) or not _RX_OUTRA_INDENIZACAO.search(t)):
        return True
    if _RX_TAC_ESCRITO.search(t):
        return True
    return bool(_RX_SIGLA.search(t)) and not (_RX_SIGLA_DE_OUTRA_COISA.search(t) or _RX_OUTRA_INDENIZACAO.search(t))


# Faixas de severidade por % do valor pago via TAC/indenização (sobre o universo COM observação preenchida).
# Conservador: < limiar mínimo não vira red flag (ruído); faixas crescentes = severidade crescente.
_FAIXA_MIN = 10.0  # abaixo disto não dispara (presunção de regularidade; pode ser ajuste pontual legítimo)


def _root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolver_db(db_path=None) -> Path:
    """DB efetivo: arg > JFN_DB > JFN_DATA_DIR/compliance.db (mesma convenção do inteligencia.py)."""
    if db_path:
        return Path(db_path)
    env = os.environ.get("JFN_DB")
    if env:
        return Path(env)
    data = Path(os.environ.get("JFN_DATA_DIR", _root() / "data"))
    return data / "compliance.db"


def _severidade(pct: float, total_tac: float) -> tuple[str, str]:
    """(grau, nivel) por faixa de % — e o valor absoluto reforça (R$100M+ em TAC é grave mesmo a %médio)."""
    if pct >= 50 or (pct >= 30 and total_tac >= 100_000_000):
        return "🔴", "ALTO"
    if pct >= 30 or (pct >= _FAIXA_MIN and total_tac >= 50_000_000):
        return "🟡", "MEDIO"
    return "🟡", "BAIXO"


# ───────────────────────── núcleo PURO (sobre linhas, sem DB) ─────────────────────────

def medir_tac(linhas) -> dict:
    """Mede o % do valor pago via TAC/indenização sobre um conjunto de linhas (valor, observacao).

    Args:
      linhas: iterável de tuplas/dicts com `valor` (float) e `observacao` (str|None).
              Aceita (valor, obs) ou {"valor":, "observacao":}.

    Retorna {n, n_tac, total, total_tac, pct, n_sem_obs, cobertura}.
      • total/pct são sobre TODAS as linhas (denominador = tudo que a entidade recebeu).
      • cobertura distingue "verificado" de INDISPONÍVEL (sem nenhuma observação preenchida).
    HONESTO: se 100% das linhas não têm observação, pct=0 mas cobertura=INDISPONIVEL (≠ "limpo").
    """
    n = n_tac = n_sem_obs = 0
    total = total_tac = 0.0
    for ln in linhas:
        if isinstance(ln, dict):
            v = ln.get("valor")
            obs = ln.get("observacao")
        else:
            v, obs = ln[0], ln[1]
        try:
            v = float(v or 0.0)
        except (TypeError, ValueError):
            v = 0.0
        n += 1
        total += v
        if not (obs or "").strip():
            n_sem_obs += 1
            continue
        if e_tac(obs):
            n_tac += 1
            total_tac += v
    pct = (100.0 * total_tac / total) if total else 0.0
    if n == 0:
        cobertura = "INDISPONIVEL (sem pagamentos)"
    elif n_sem_obs == n:
        cobertura = "INDISPONIVEL (nenhuma OB com observação preenchida)"
    elif n_sem_obs:
        cobertura = f"verificado ({n - n_sem_obs}/{n} OBs com observação; {n_sem_obs} sem texto)"
    else:
        cobertura = f"verificado ({n} OBs)"
    return {"n": n, "n_tac": n_tac, "total": round(total, 2), "total_tac": round(total_tac, 2),
            "pct": round(pct, 1), "n_sem_obs": n_sem_obs, "cobertura": cobertura}


def _sql_ob_paga_com_obs(con, filtro: str) -> str:
    """SELECT (valor, observacao, credor, nome_credor, ug) da OB PAGA do SIAFE no `filtro` (colunas do SIAFE, sem
    alias); a observação vem da MESMA OB no espelho TFE (número + UG) — texto, nunca valor."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    return ("SELECT s.valor valor, (SELECT t.observacao FROM ordens_bancarias t WHERE t.numero_ob=s.numero_ob "
            "AND t.ug_codigo=s.ug_emitente LIMIT 1) observacao, s.credor credor, s.nome_credor nome_credor, "
            f"s.ug_emitente ug FROM ob_orcamentaria_siafe s WHERE {_ob_paga(con, 's')} AND {filtro}")


def _cobertura_siafe(con, db: Path, **recorte) -> dict:
    """Lacunas de cobertura do SIAFE no recorte (INDISPONÍVEL/PARCIAL por UG×ano) — `cobertura_siafe` do resultado."""
    from compliance_agent.reporting.cobertura_siafe import lacunas_do_recorte, resumo_lacunas
    try:
        lac = lacunas_do_recorte(con, db=db, **recorte)
    except sqlite3.Error:
        return {"estado": "INDISPONÍVEL", "texto": "cobertura do SIAFE não medida", "lacunas": []}
    return {"lacunas": lac, **resumo_lacunas(lac)}


def _ro_conn(db: Path) -> sqlite3.Connection | None:
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=15)
        con.execute("PRAGMA busy_timeout=15000")
        return con
    except Exception:  # noqa: BLE001
        return None


# ───────────────────────── por CNPJ ─────────────────────────

def tac_por_cnpj(cnpj: str, *, db_path=None) -> dict:
    """% do valor pago a UM CNPJ (matriz+filiais pela raiz de 8 díg) via TAC/indenização.

    Retorna o dict de `medir_tac` + {cnpj, raiz}. Degrada honesto (DB ausente → cobertura INDISPONIVEL).
    """
    raiz = _digitos(cnpj)[:8]
    db = _resolver_db(db_path)
    con = _ro_conn(db)
    if not con or not raiz:
        out = medir_tac([])
        out.update({"cnpj": _digitos(cnpj), "raiz": raiz})
        return out
    try:
        try:
            linhas = [r[:2] for r in con.execute(_sql_ob_paga_com_obs(con, "s.credor GLOB ?"), (f"{raiz}*",))]
        except sqlite3.OperationalError:
            linhas = []
        cob = _cobertura_siafe(con, db, credor_raiz=raiz)
    finally:
        con.close()
    out = medir_tac(linhas)
    out.update({"cnpj": _digitos(cnpj), "raiz": raiz, "cobertura_siafe": cob,
                "fonte_valor": "SIAFE (régua _ob_paga); observação do espelho TFE pela mesma OB"})
    return out


# ───────────────────────── por UG (o sistêmico) ─────────────────────────

@lru_cache(maxsize=4)
def _mapa_cnpj_ug(caminho: str) -> dict:
    """Mapa `CNPJ → UG onde ele mais recebeu`, montado numa VARREDURA ÚNICA.

    "Onde mais recebeu" = OB PAGA do SIAFE (régua `_ob_paga`), nunca o espelho TFE (21/11/2026).
    Histórico: `replace(replace(replace(favorecido_cpf,…)))` no espelho não usava índice: cada consulta por
    CNPJ lia 1,16 milhão de OBs e custava **8,45 segundos**. Medido em 2026-08-04, na mesma sessão em que esta
    consulta foi introduzida: a reavaliação do acervo caiu de 0,8 s para 3,3 s por processo, e um
    cache por CNPJ não resolveria — com ~1.000 fornecedores distintos, seriam horas só nas
    primeiras chamadas.

    Uma passada monta tudo. O dicionário é pequeno (um par por CNPJ) e vale por execução.
    """
    mapa: dict[str, tuple[float, str]] = {}
    try:
        from compliance_agent.cruzamentos_intel import _ob_paga
        con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
        try:
            for cpf, ug, v in con.execute(
                    f"SELECT credor, ug_emitente, SUM(valor) FROM ob_orcamentaria_siafe WHERE {_ob_paga(con)} "
                    "GROUP BY 1, 2"):
                if not cpf or not ug:
                    continue
                valor = float(v or 0)
                if valor > mapa.get(str(cpf), (0.0, ""))[0]:
                    mapa[str(cpf)] = (valor, str(ug))
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return {k: v[1] for k, v in mapa.items()}


def tac_da_unidade_do_cnpj(cnpj: str, *, db_path=None) -> dict:
    """Taxa de TAC da UNIDADE onde este fornecedor mais recebeu — a base de comparação.

    POR QUE ISTO EXISTE. O C9 dispara com limiar ABSOLUTO (30% do valor via TAC). Medido em
    2026-08-04: **24 dos 41 disparos do acervo** eram de fornecedores a menos de 2× a taxa da
    própria unidade, e nove deles marcavam **29,8% numa unidade que paga 27,0%** — 1,1×, ou seja,
    indistinguível da norma local. Acusar o contratado ali é apontar para o lado errado: a
    docstring do próprio C9 diz que o vício é do ÓRGÃO, com o fornecedor como beneficiário.

    A leitura barata: o ranking por unidade já é calculado pelo cron
    (`tools/tac_ranking_ugs.py` → `data/tac_ranking_ugs.json`), então aqui é um dicionário. Sem o
    arquivo, calcula na hora — e sem dado nenhum devolve `{}`, que o detector trata como
    "sem base de comparação" e mantém o comportamento antigo.
    """
    import json

    d = _digitos(cnpj)
    if len(d) < 14:
        return {}
    caminho = _resolver_db(db_path)
    if not caminho.exists():
        return {}
    ug = _mapa_cnpj_ug(str(caminho)).get(d, "")
    if not ug:
        return {}

    pronto = _root() / "data" / "tac_ranking_ugs.json"
    try:
        for u in json.loads(pronto.read_text(encoding="utf-8")).get("unidades") or []:
            if str(u.get("ug")) == ug:
                return {"ug": ug, "ug_nome": u.get("nome") or "", "pct": u.get("pct"),
                        "fonte": "ranking pré-calculado"}
    except (OSError, ValueError) as e:
        # ranking pré-calculado ausente ou ilegível NÃO é ausência de base: mede-se na hora, mais
        # caro. Calar aqui esconderia que o cron do `tac_ranking_ugs` parou de rodar.
        logger.debug("ranking de TAC por unidade indisponível (%s) — medindo na hora", str(e)[:80])
    medida = tac_por_ug(ug, db_path=db_path)
    if not medida or not medida.get("n"):
        return {}
    return {"ug": ug, "ug_nome": medida.get("ug_nome") or "", "pct": medida.get("pct"),
            "fonte": "medido na hora"}


def tac_por_ug(ug_codigo: str, *, db_path=None) -> dict:
    """% do valor pago por UMA UG pagadora via TAC/indenização (o sinal sistêmico: FSERJ/294200).

    Retorna o dict de `medir_tac` + {ug_codigo, ug_nome}.
    """
    ug = str(ug_codigo or "").strip()
    db = _resolver_db(db_path)
    con = _ro_conn(db)
    if not con or not ug:
        out = medir_tac([])
        out.update({"ug_codigo": ug, "ug_nome": ""})
        return out
    nome = ""
    try:
        try:
            # credor TERCEIRO (CNPJ/CPF): repasse entre unidades e folha não diluem a taxa (cf. tac_ranking_ugs)
            linhas = [r[:2] for r in con.execute(
                _sql_ob_paga_com_obs(con, "s.ug_emitente=? AND " + SQL_CREDOR_TERCEIRO_SIAFE), (ug,))]
            r = con.execute(
                "SELECT ug_nome FROM ordens_bancarias WHERE ug_codigo=? AND ug_nome IS NOT NULL LIMIT 1",
                (ug,)).fetchone()
            nome = nome_canonico(ug, (r[0] if r else "") or "")
        except sqlite3.OperationalError:
            linhas = []
        cob = _cobertura_siafe(con, db, ug=ug)
    finally:
        con.close()
    out = medir_tac(linhas)
    out.update({"ug_codigo": ug, "ug_nome": nome, "cobertura_siafe": cob,
                "fonte_valor": "SIAFE (régua _ob_paga); observação do espelho TFE pela mesma OB"})
    return out


# ───────────────────────── worklist por UG (fornecedores com maior TAC%) ─────────────────────────

def worklist_tac_por_ug(ug_codigo: str, *, db_path=None, top_n: int = 12,
                        min_total: float = 1_000_000.0, min_pct: float = float(_FAIXA_MIN)) -> dict:
    """Lista os fornecedores de UMA UG com MAIOR % do valor pago via TAC/indenização (a "worklist" de
    co-suspeitos), cruzando cada um com a verificação de SEDE (`verificacao_sede`) p/ marcar quem tem
    indício de fachada (status INDICIO ou places_achou=0 — sem negócio no Google).

    HONESTO: % é indício quantitativo de prática de contratação fora de licitação por UG, NÃO acusação
    individual. INDISPONÍVEL (sem observação / sem verificação de sede) ≠ 0. Bounded por top_n.

    Retorna {ok, ug_codigo, ug_nome, n_fornecedores, fornecedores:[{cnpj, nome, total, total_tac, pct,
    n, n_tac, sede_status, sede_indicio, sem_google, sede_evidencia}]}.
    """
    ug = str(ug_codigo or "").strip()
    out = {"ok": False, "ug_codigo": ug, "ug_nome": "", "n_fornecedores": 0, "fornecedores": []}
    db = _resolver_db(db_path)
    con = _ro_conn(db)
    if not con or not ug:
        return out
    try:
        try:
            # valor = OB paga do SIAFE; observação da mesma OB no espelho (ver `_sql_ob_paga_com_obs`)
            con.create_function("e_tac", 1, e_tac, deterministic=True)
            rows = con.execute(
                "SELECT substr(credor,1,8) raiz, MAX(credor) cnpj, "
                "MAX(nome_credor) nome, COUNT(*) n, ROUND(SUM(valor),2) total, "
                "SUM(e_tac(observacao)) n_tac, "
                "ROUND(SUM(CASE WHEN e_tac(observacao) THEN valor ELSE 0 END),2) tac "
                f"FROM ({_sql_ob_paga_com_obs(con, 's.ug_emitente=? AND ' + SQL_CREDOR_PJ_SIAFE)}) "
                "GROUP BY raiz HAVING total >= ? ORDER BY tac DESC",
                (ug, min_total)).fetchall()
            rn = con.execute(
                "SELECT ug_nome FROM ordens_bancarias WHERE ug_codigo=? AND ug_nome IS NOT NULL LIMIT 1",
                (ug,)).fetchone()
            out["ug_nome"] = nome_canonico(ug, (rn[0] if rn else "") or "")
        except sqlite3.OperationalError:
            return out
        # candidatos: maior TAC% acima dos limiares (worklist de co-suspeitos)
        cands = []
        for r in rows:
            total = float(r[4] or 0.0)
            tac = float(r[6] or 0.0)
            pct = (100.0 * tac / total) if total else 0.0
            if tac <= 0 or pct < min_pct:
                continue
            cands.append({"cnpj": _digitos(r[1]), "nome": (r[2] or "—").strip(), "n": int(r[3] or 0),
                          "total": round(total, 2), "n_tac": int(r[5] or 0), "total_tac": round(tac, 2),
                          "pct": round(pct, 1)})
        # ordena por VALOR em TAC (materialidade) — a worklist de co-suspeitos do dono é "alto TAC% +
        # alto R$" (LEFE/AMC/VOOR…), não a cauda de 100% de valor pequeno. O pct é a manchete; o R$ pesa.
        cands.sort(key=lambda c: (c["total_tac"], c["pct"]), reverse=True)
        cands = cands[:max(1, top_n)]
        # cruzamento com verificação de sede (1 query) — marca indício de fachada
        if cands:
            qs = ",".join("?" * len(cands))
            sede: dict = {}
            try:
                for s in con.execute(
                    f"SELECT cnpj, status, nivel, places_achou, evidencia FROM verificacao_sede "  # noqa: S608
                    f"WHERE cnpj IN ({qs})", [c["cnpj"] for c in cands]):
                    sede[s[0]] = {"status": (s[1] or "").upper(), "nivel": s[2],
                                  "places_achou": s[3], "evidencia": (s[4] or "")[:140]}
            except sqlite3.OperationalError:
                sede = {}
            for c in cands:
                sv = sede.get(c["cnpj"])
                if not sv:
                    c["sede_status"] = "INDISPONIVEL"
                    c["sede_indicio"] = False
                    c["sem_google"] = None  # INDISPONÍVEL ≠ "tem Google"
                    c["sede_evidencia"] = ""
                else:
                    c["sede_status"] = sv["status"] or "INDISPONIVEL"
                    c["sem_google"] = (sv["places_achou"] == 0)
                    c["sede_indicio"] = (sv["status"] == "INDICIO") or (sv["places_achou"] == 0)
                    c["sede_evidencia"] = sv["evidencia"]
    finally:
        con.close()
    out["fornecedores"] = cands
    out["n_fornecedores"] = len(cands)
    out["ok"] = bool(cands)
    return out


# ───────────────────────── emergencial / dispensa (red flag irmã do TAC) ─────────────────────────

# Contratação emergencial / dispensa de licitação no texto livre da OB — red flag irmã do TAC (pedido do
# dono: "emergenciais e tac são red flag e precisam ser avaliados"). Padrão de fuga ao dever de licitar.
_RX_EMERG = re.compile(r"EMERGENC|DISPENSA", re.IGNORECASE)
_SQL_EMERG = "(observacao LIKE '%EMERGENC%' OR observacao LIKE '%DISPENSA%')"


def medir_emergencial(ug_codigo: str, *, db_path=None) -> dict:
    """Conta as OBs de UMA UG cuja observação cita EMERGENCIAL / DISPENSA — red flag irmã do TAC.

    Indício de contratação por dispensa/emergência (art. 75 IV/VIII Lei 14.133; art. 24 IV Lei 8.666),
    que recorrente sugere fuga ao dever de licitar. HONESTO: % sobre o universo COM observação; sem
    observação → INDISPONÍVEL (≠ 0).

    Retorna {ok, ug_codigo, n, n_emerg, total, total_emerg, pct, cobertura}.
    """
    ug = str(ug_codigo or "").strip()
    out = {"ok": False, "ug_codigo": ug, "n": 0, "n_emerg": 0, "total": 0.0, "total_emerg": 0.0,
           "pct": 0.0, "cobertura": "INDISPONIVEL"}
    db = _resolver_db(db_path)
    con = _ro_conn(db)
    if not con or not ug:
        return out
    try:
        try:
            r = con.execute(
                "SELECT COUNT(*) n, ROUND(SUM(valor),2) total, "
                "SUM(CASE WHEN " + _SQL_EMERG + " THEN 1 ELSE 0 END) n_emerg, "  # noqa: S608 (_SQL_EMERG fixo)
                "ROUND(SUM(CASE WHEN " + _SQL_EMERG + " THEN valor ELSE 0 END),2) total_emerg, "  # noqa: S608
                "SUM(CASE WHEN observacao IS NULL OR TRIM(observacao)='' THEN 1 ELSE 0 END) n_sem_obs "
                f"FROM ({_sql_ob_paga_com_obs(con, 's.ug_emitente=? AND ' + SQL_CREDOR_TERCEIRO_SIAFE)})",
                (ug,)).fetchone()
        except sqlite3.OperationalError:
            return out
    finally:
        con.close()
    if not r:
        return out
    n = int(r[0] or 0)
    total = float(r[1] or 0.0)
    n_emerg = int(r[2] or 0)
    total_emerg = float(r[3] or 0.0)
    n_sem_obs = int(r[4] or 0)
    pct = (100.0 * total_emerg / total) if total else 0.0
    if n == 0:
        cob = "INDISPONIVEL (sem pagamentos)"
    elif n_sem_obs == n:
        cob = "INDISPONIVEL (nenhuma OB com observação preenchida)"
    elif n_sem_obs:
        cob = f"verificado ({n - n_sem_obs}/{n} OBs com observação; {n_sem_obs} sem texto)"
    else:
        cob = f"verificado ({n} OBs)"
    return {"ok": n_emerg > 0, "ug_codigo": ug, "n": n, "n_emerg": n_emerg, "total": round(total, 2),
            "total_emerg": round(total_emerg, 2), "pct": round(pct, 1), "cobertura": cob}


def _ugs_do_cnpj(cnpj: str, db: Path) -> list[tuple[str, str, float]]:
    """UGs pagadoras de um CNPJ (código, nome, total pago a ele por essa UG — OB paga do SIAFE), maior→menor."""
    raiz = _digitos(cnpj)[:8]
    con = _ro_conn(db)
    if not con or not raiz:
        return []
    try:
        try:
            from compliance_agent.cruzamentos_intel import _ob_paga
            rows = con.execute(
                "SELECT ug_emitente, '', SUM(valor) FROM ob_orcamentaria_siafe "
                f"WHERE credor GLOB ? AND {_ob_paga(con)} GROUP BY ug_emitente ORDER BY SUM(valor) DESC",
                (f"{raiz}*",)).fetchall()
        except sqlite3.OperationalError:
            rows = []
    finally:
        con.close()
    return [(str(r[0] or ""), str(r[1] or ""), float(r[2] or 0.0)) for r in rows]


# ───────────────────────── red flag pronta p/ render ─────────────────────────

def red_flag_tac(cnpj: str, *, db_path=None, com_ug: bool = True) -> dict | None:
    """Monta a RF-TAC pronta p/ o relatório (e p/ o pacote do Lex), ou None se não dispara.

    Combina o % por CNPJ com o contexto SISTÊMICO da(s) UG(s) pagadora(s) — "na FSERJ isso é X% de R$Y".

    Retorna {codigo, titulo, descricao, fundamento, status, nivel, grau, pct, total_tac, cnpj_metricas,
             ugs:[…]} ou None.
    """
    db = _resolver_db(db_path)
    m = tac_por_cnpj(cnpj, db_path=db)
    # contexto das UGs pagadoras (sistêmico)
    ugs_ctx: list[dict] = []
    if com_ug:
        for ug, _nm, _tot in _ugs_do_cnpj(cnpj, db)[:3]:
            if not ug:
                continue
            u = tac_por_ug(ug, db_path=db)
            if u.get("pct", 0) >= _FAIXA_MIN:
                ugs_ctx.append(u)
    # dispara se o CNPJ OU a sua UG pagadora têm TAC relevante
    cnpj_dispara = m.get("pct", 0) >= _FAIXA_MIN and m.get("total_tac", 0) > 0
    if not cnpj_dispara and not ugs_ctx:
        return None
    grau, nivel = _severidade(m.get("pct", 0.0), m.get("total_tac", 0.0))
    # se o CNPJ não dispara mas a UG sim, a severidade vem da UG (contexto sistêmico)
    if not cnpj_dispara and ugs_ctx:
        u0 = max(ugs_ctx, key=lambda x: x.get("pct", 0))
        grau, nivel = _severidade(u0.get("pct", 0.0), u0.get("total_tac", 0.0))

    partes = []
    if cnpj_dispara:
        partes.append(
            f"**{m['pct']:.0f}% de {_moeda(m['total'])}** pagos a este fornecedor saíram FORA de contrato "
            f"regular, via Termo de Ajuste de Contas / indenização / reconhecimento de dívida "
            f"({_moeda(m['total_tac'])} em {m['n_tac']} OB(s)).")
    for u in ugs_ctx:
        partes.append(
            f"Na UG pagadora **{u.get('ug_nome') or u.get('ug_codigo')}** ({u.get('ug_codigo')}) o padrão é "
            f"SISTÊMICO: **{u['pct']:.0f}%** de {_moeda(u['total'])} pagos por TAC/indenização "
            f"({_moeda(u['total_tac'])}).")
    desc = (" ".join(partes) + " Regularização *a posteriori* de despesa sem contrato regular, quando "
            "recorrente e vultosa, indica contratação informal/emergencial perpetuada e fuga ao dever de "
            "licitar — apurar a existência de contrato, a causa da 'dívida' e a regularidade dos pagamentos. "
            "(Indício quantitativo; INDISPONÍVEL ≠ 0% — depende da observação da OB. Valor = OB paga do SIAFE"
            + (f"; {(m.get('cobertura_siafe') or {}).get('texto')}" if (m.get("cobertura_siafe") or {}).get("texto")
               else "") + ".)")
    fund = ("Art. 59, par. único, Lei 8.666/93 (indenização por serviços executados sem contrato); "
            "art. 149 Lei 14.133/21; art. 37 CF/88 (dever de licitar); art. 10 Lei 8.429/92; "
            "ACFE — payments outside contract / off-contract spend.")
    return {
        "codigo": "RF-TAC", "titulo": "RF-TAC — Pagamento fora de contrato regular (TAC/indenização)",
        "descricao": desc, "fundamento": fund, "status": "CONFIRMADO", "nivel": nivel, "grau": grau,
        "pct": m.get("pct", 0.0), "total_tac": m.get("total_tac", 0.0), "total": m.get("total", 0.0),
        "n_tac": m.get("n_tac", 0), "cobertura": m.get("cobertura", ""),
        "cnpj_metricas": m, "ugs": ugs_ctx,
    }


# ───────────────────────── CLI ─────────────────────────

if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Detector RF-TAC (pagamento fora de contrato regular)")
    ap.add_argument("alvo", help="CNPJ (14/8 díg) ou, com --ug, código da UG")
    ap.add_argument("--ug", action="store_true", help="trata o alvo como código de UG")
    a = ap.parse_args()
    if a.ug:
        print(json.dumps(tac_por_ug(a.alvo), ensure_ascii=False, indent=2))
    else:
        rf = red_flag_tac(a.alvo)
        print(json.dumps(rf or {"rf_tac": None, "metricas": tac_por_cnpj(a.alvo)},
                         ensure_ascii=False, indent=2))
