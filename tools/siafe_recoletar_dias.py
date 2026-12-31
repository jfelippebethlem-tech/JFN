# -*- coding: utf-8 -*-
"""
siafe_recoletar_dias — automelhoria de DADO: recoleta os dias do SIAFE parados no platô do teto de consulta.

POR QUE EXISTE. Em 24/10/2026 o verificador do diário nunca tinha disparado (contava linhas do DOM) e 8 dias
de 2026 estavam parados em 981–997 OBs — a assinatura do teto. Recoletados à mão: 21/10 foi de 992 para 1.719.
Isto vira laço automático: `suspeitos()` acha os dias no platô, `--auto` os recoleta com `coletar_por_data`
(que agora decide o estouro pelo colhido e subdivide), e o dia recoletado entra em
`data/siafe_dias_verificados.json` — para o sensor de dados do loop de automelhoria não insistir nele.

Uso:
  python tools/siafe_recoletar_dias.py --listar            # dias suspeitos (só SQL)
  python tools/siafe_recoletar_dias.py --auto [--max 3]    # recoleta os suspeitos ainda não verificados
  python tools/siafe_recoletar_dias.py --tfe [--auto]      # dias em que o espelho TFE tem OB que o SIAFE não tem
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median
from compliance_agent.siafe_adf import numa_sessao

_REPO = Path(__file__).resolve().parent.parent
DB = _REPO / "data" / "compliance.db"
VERIFICADOS = _REPO / "data" / "siafe_dias_verificados.json"
PLATO = (975, 1000)          # [min, max): faixa em que a colheita bate no teto (platô medido 980–997)


REGRA = 2       # 25/12/2026: até a regra 1 a colheita por dia perdia a OB de número repetido em outra UG, e o dia era dado por
                # conferido (17/03: 879 colhidas «estáveis» com 998 na base). Conferência antiga não vale: o dia volta à fila.


def verificados() -> dict:
    try:
        d = json.loads(VERIFICADOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if v.get("regra") == REGRA}


INCONCLUSIVOS = _REPO / "data" / "siafe_dias_inconclusivos.json"
try:
    _ULT_INCONCLUSIVO: dict = json.loads(INCONCLUSIVOS.read_text(encoding="utf-8"))
except (OSError, ValueError):
    _ULT_INCONCLUSIVO = {}


def _salvar_inconclusivos() -> None:
    INCONCLUSIVOS.write_text(json.dumps(_ULT_INCONCLUSIVO, ensure_ascii=False, indent=1), encoding="utf-8")


def _contar(dia: str, exercicio: int, db: Path = DB) -> int:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute("SELECT COUNT(*) FROM ob_orcamentaria_siafe WHERE exercicio=? AND data_emissao=?",
                           (exercicio, dia)).fetchone()[0]
    finally:
        con.close()


def _por_dia(ano: int, db: Path) -> list[tuple[str, int]]:
    """OB colhidas em cada dia (completude da coleta, não pagamento: contam em qualquer situação)."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute("SELECT data_emissao, COUNT(*) FROM ob_orcamentaria_siafe WHERE exercicio=? "
                           "GROUP BY data_emissao", (ano,)).fetchall()
    finally:
        con.close()


def suspeitos(exercicio: int | None = None, db: Path = DB) -> list[tuple[str, int]]:
    """Dias do exercício ainda não verificados com contagem no platô, ou úteis com menos de 1/4 da mediana (16/11/2026: 101 OBs
    de 6 UGs, dia mal visitado que o espelho TFE, parado em 01/10, não acusava). `data_emissao` é TEXTO DD/MM/AAAA."""
    ano = exercicio or datetime.now().year
    rows = _por_dia(ano, db)
    ok = verificados()
    uteis = {d: n for d, n in rows if _data(d).weekday() < 5}
    ralo = median(uteis.values()) / 4 if len(uteis) >= 20 else 0
    return sorted(((d, n) for d, n in rows if d not in ok and (PLATO[0] <= n < PLATO[1] or uteis.get(d, ralo) < ralo)),
                  key=lambda x: _data(x[0]), reverse=True)


def buracos(ano: int, db: Path = DB) -> Counter:
    """Por dia, quantos números de OB faltam entre duas OB da MESMA UG emitidas nele. Só ordena a releitura, não acusa: a OB não
    orçamentária usa a mesma numeração (25/12/2026: 13% nos dias provados completos, 31% nos demais)."""
    por_ug: dict[str, dict[int, str]] = defaultdict(dict)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        # ob-qualquer-status: a OB cancelada também ocupa um número; aqui se mede a coleta, não o pagamento
        for ug, num, dia in con.execute("SELECT ug_emitente, numero_ob, data_emissao FROM ob_orcamentaria_siafe WHERE exercicio = ?", (ano,)):
            n = str(num or "").partition("OB")[2]
            if n.isdigit() and dia:
                por_ug[ug][int(n)] = dia
    finally:
        con.close()
    out: Counter = Counter()
    for m in por_ug.values():
        nums = sorted(m)
        for a, b in zip(nums, nums[1:]):
            if m[a] == m[b]:
                out[m[a]] += b - a - 1
    return out


def nunca_conferidos(exercicio: int | None = None, db: Path = DB) -> list[tuple[str, int]]:
    """Os outros dias do exercício sem conferência pela regra em vigor: mais buracos na numeração primeiro; empate, o mais novo."""
    ano = exercicio or datetime.now().year
    rows = _por_dia(ano, db)
    fora = set(verificados()) | {d for d, _ in suspeitos(ano, db)}
    falta = buracos(ano, db)
    return sorted(((d, n) for d, n in rows if d not in fora), key=lambda x: (falta[x[0]], _data(x[0])), reverse=True)


def _data(d: str) -> datetime:
    return datetime.strptime(d, "%d/%m/%Y")


def marcar_se_provado(dia: str, r: dict, base: int | None = None) -> bool:
    """Dia conferido por outra rotina (releitura de status): só com a colheita igual ao total que a tela declara, ou com o dia
    subdividido até o fim (`estouro` com ok)."""
    if _data(dia).date() >= datetime.now().date():      # 30/12/2026: o dia em curso saía «conferido» às 18h32 e não voltava à fila
        return False
    if not r.get("ok") or not (r.get("estouro") or (r.get("declaradas") and r.get("colhidas") == r["declaradas"])):
        return False
    ok = verificados()
    ok[dia] = {"quando": datetime.now().isoformat(timespec="seconds"), "estouro": r.get("estouro"), "ingeridas": r.get("ingeridas"),
               "base": base, "regra": REGRA, "nota": "releitura de status"}
    VERIFICADOS.write_text(json.dumps(ok, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


PRIMEIRO_ANO = 2023          # o SIAFE 2 não oferece exercício anterior (medido em 11/11/2026)


def proximos(maximo: int, exercicio: int | None = None, db: Path = DB) -> tuple[int, list[str]]:
    """O exercício e os dias a reler: o ano corrente inteiro antes do anterior, até o primeiro que o SIAFE 2 oferece."""
    corrente = datetime.now().year
    for ano in ([exercicio] if exercicio else range(corrente, PRIMEIRO_ANO - 1, -1)):
        if fila := (suspeitos(ano, db) + nunca_conferidos(ano, db))[:maximo]:
            return ano, [d for d, _ in fila]
    return exercicio or corrente, []


ESPERA_SESSAO_CAIDA_S = 900.0


@numa_sessao
async def recoletar(dias: list[str], exercicio: int, minutos: float | None = None) -> dict:
    """`minutos`: depois disso não COMEÇA outro dia (um dia cheio leva ~10 min; o que está em curso termina)."""
    from playwright.async_api import Error as PWError

    from compliance_agent import siafe_ob_orcamentaria as M
    ok, out, inicio, quedas = verificados(), {}, time.monotonic(), 0
    for d in dias:
        if minutos and time.monotonic() - inicio > minutos * 60:
            print(f"[{datetime.now():%F %T}] {minutos:g} min gastos: {len(dias) - len(out)} dia(s) ficam para a próxima passada", flush=True)
            break
        antes = _contar(d, exercicio)
        try:
            r = await M.coletar_por_data(exercicio, d)
        except TimeoutError as exc:      # só a espera pela vaga única do SIAFE sobe assim (28/12/2026)
            print(f"[{datetime.now():%F %T}] SIAFE em uso por outra coleta ({exc}): {len(dias) - len(out)} dia(s) ficam para a próxima "
                  "passada", flush=True)
            break
        except PWError as exc:      # 25/12/2026: a tela navegou no meio de um dia e a passada inteira caía com ele
            quedas += 1
            r = {"ok": False, "erro": "tela", "detail": str(exc)[:160]}
        out[d] = {k: r.get(k) for k in ("ok", "estouro", "colhidas", "declaradas", "ingeridas", "erro", "detail")} | {
            "antes": antes, "depois": _contar(d, exercicio)}
        if not r.get("ok"):         # login, menu ou filtro: o motivo volta em `etapa`/`ultimo`, não em `erro`
            out[d] |= {k: r[k] for k in ("etapa", "tentativas", "ultimo", "erros") if r.get(k)}
        quedas += r.get("etapa") == "login_nav"      # 29/12/2026: três logins por dia, dia após dia, trouxeram o aviso da SEFAZ
        # VERIFICADO SÓ COM PROVA: subdividiu (estouro) OU a colheita viu ao menos o que a base já tem.
        # Medido em 24/10/2026 no 17/03: colheu 879 com 998 na base — a rolagem parou antes do fim; marcar
        # como verificado seria declarar cura sem efeito. Fica inconclusivo, o sensor insiste e escala.
        # …OU PROVADO: colheu tudo o que a tela do SIAFE declara (`declaradas`, 25/12/2026).
        # …OU ESTÁVEL: duas colheitas independentes, abaixo do teto, com o MESMO número provam que a visão por
        # data está completa. Medido em 24/10/2026: 17/03 deu 879 duas vezes (passo e espera diferentes) com
        # 998 na base — as 119 a mais vêm de outras coletas (dreno por UG), não de truncamento.
        n = r.get("ingeridas") or 0
        estavel = bool(r.get("ok")) and n < 980 and _ULT_INCONCLUSIVO.get(d) == n
        provado = bool(r.get("declaradas")) and r.get("colhidas") == r["declaradas"]
        em_curso = _data(d).date() >= datetime.now().date()         # o dia ainda não acabou: colhe, mas não dá por conferido
        if r.get("ok") and not em_curso and (r.get("estouro") or n >= antes or provado or estavel):
            ok[d] = {"quando": datetime.now().isoformat(timespec="seconds"), "estouro": r.get("estouro"),
                     "ingeridas": n, "base": antes, "regra": REGRA, "base_depois": _contar(d, exercicio),
                     "nota": "colheita estável em 2 rodadas; a base tem OBs de outras coletas" if estavel and n < antes
                     else ""}
            VERIFICADOS.write_text(json.dumps(ok, ensure_ascii=False, indent=1), encoding="utf-8")
            _ULT_INCONCLUSIVO.pop(d, None)
        elif r.get("ok") and not em_curso:
            _ULT_INCONCLUSIVO[d] = n
        _salvar_inconclusivos()
        print(f"[{datetime.now():%F %T}] dia {d}: {out[d]}", flush=True)
        if {r.get("erro"), (r.get("ultimo") or {}).get("erro")} & set(M.SEM_ENTRAR):      # 28/12/2026: insistir dia a dia prolonga o aviso
            print(f"[{datetime.now():%F %T}] aviso da SEFAZ ou teto de logins: {len(dias) - len(out)} dia(s) ficam para a próxima passada", flush=True)
            break
        if quedas >= 2:
            print(f"[{datetime.now():%F %T}] a tela ou o login caiu 2 vezes: {len(dias) - len(out)} dia(s) ficam para a próxima passada", flush=True)
            break
        # 29/12/2026: a sessão que caiu continua aberta no servidor; entrar de novo em seguida trouxe o aviso da SEFAZ e fechou a
        # porta por 1 h justo para a coleta diária.
        if r.get("erro") == "tela" and d != dias[-1]:
            await asyncio.sleep(ESPERA_SESSAO_CAIDA_S)
    return out


# ─────────── lacunas apontadas pelo TFE (gabarito) ───────────
# Pedido do dono em 30/10/2026. O platô só vê dia que BATEU no teto; dia que a coleta mal visitou passa calado.
# Medido no mesmo dia: 01/09/2026 com 318 OBs no SIAFE e 1.271 no espelho TFE; agosto–setembro somavam 10,7 mil
# OBs (R$ 2,4 bi) que o espelho publica e a fonte canônica não tem. O espelho NÃO é fonte de valor — só diz QUAL
# DIA recolher; o número continua vindo do SIAFE.
TFE_VERIFICADOS = _REPO / "data" / "siafe_dias_tfe_verificados.json"
MIN_LACUNA_DIA = 30
# 31/12/2026: contando só OBs por dia, o sensor dizia «zero» em 2026 com 677 fora e R$ 613,6 milhões: a UG 316100 perdia
# 1 ou 2 por dia, de até R$ 146,5 milhões cada. A falta conta também pelo VALOR, e a UG que cabe numa consulta vai inteira.
VALOR_LACUNA = 1_000_000
TETO_UG = 900                 # OBs da UG no ano, pelo espelho: abaixo do teto de 1.000 linhas da tela


def _tfe_verificados() -> dict:
    try:
        return json.loads(TFE_VERIFICADOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _faltas_tfe(exercicio: int, db: Path = DB, dia: str | None = None) -> dict[str, int]:
    """{DD/MM/AAAA: OBs do espelho TFE daquele dia ausentes do SIAFE (mesmo número E mesma UG)}."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    filtro, args = "", [str(exercicio)]
    if dia:
        filtro, args = " AND o.data_emissao = ?", args + ["-".join(reversed(dia.split("/")))]
    try:
        rows = con.execute(
            "SELECT o.data_emissao, COUNT(*) FROM ordens_bancarias o WHERE o.categoria = 'tfe_ob' "
            "AND o.exercicio = ?" + filtro + " AND NOT EXISTS (SELECT 1 FROM ob_orcamentaria_siafe s "
            "WHERE s.numero_ob = o.numero_ob AND s.ug_emitente = o.ug_codigo) GROUP BY 1", args).fetchall()
    finally:
        con.close()
    return {"/".join(reversed(d.split("-"))): n for d, n in rows if d}


_FALTA = ("o.categoria = 'tfe_ob' AND o.exercicio = ? AND NOT EXISTS (SELECT 1 FROM ob_orcamentaria_siafe s "
          "WHERE s.numero_ob = o.numero_ob AND s.ug_emitente = o.ug_codigo)")


def _consulta(db: Path, sql: str, args: tuple) -> list[tuple]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def lacunas_ug(exercicio: int, db: Path = DB) -> list[tuple[str, int, float]]:
    """(UG, OBs que faltam, R$ que falta), maior valor primeiro: só a UG pequena o bastante para uma consulta por UG."""
    vistos = _tfe_verificados()
    linhas = _consulta(db, f"SELECT o.ug_codigo, COUNT(*), SUM(o.valor) FROM ordens_bancarias o WHERE {_FALTA} GROUP BY 1 "
                           "HAVING SUM(o.valor) >= ? ORDER BY 3 DESC", (str(exercicio), VALOR_LACUNA))
    return [(ug, n, v) for ug, n, v in linhas if n > vistos.get(f"{ug}@{exercicio}", {}).get("falta_depois", -1) and _consulta(
        db, "SELECT COUNT(*) FROM ordens_bancarias WHERE categoria = 'tfe_ob' AND exercicio = ? AND ug_codigo = ?",
        (str(exercicio), ug))[0][0] <= TETO_UG]


def proximos_tfe(ano: int, maximo: int, db: Path = DB) -> tuple[int, list[str], int]:
    """(exercício, alvos desta passada, tamanho da fila): UGs e depois dias. Sem falta no ano, olha os dois anteriores: em
    janeiro o que sobrou de dezembro sairia da vista. Um exercício por passada, porque trocar de exercício é outro login."""
    for a in (ano, ano - 1, ano - 2):
        ugs, dias = [ug for ug, _, _ in lacunas_ug(a, db)], [d for d, _ in lacunas_tfe(a, db)]
        if ugs or dias:                  # a consulta de uma UG pequena leva 1 a 2 min; a de um dia, 5 a 12
            return a, ugs[:3 * maximo] or dias[:maximo], len(ugs) + len(dias)
    return ano, [], 0


def _falta(exercicio: int, alvo: str) -> int:
    """Quantas OBs do espelho ainda faltam no alvo: um dia (DD/MM/AAAA) ou uma UG."""
    if "/" in alvo:
        return _faltas_tfe(exercicio, dia=alvo).get(alvo, 0)
    return _consulta(DB, f"SELECT COUNT(*) FROM ordens_bancarias o WHERE {_FALTA} AND o.ug_codigo = ?", (str(exercicio), alvo))[0][0]


def lacunas_tfe(exercicio: int | None = None, db: Path = DB, minimo: int = MIN_LACUNA_DIA) -> list[tuple[str, int]]:
    """Dias com `minimo`+ OBs do espelho fora do SIAFE, ou com `VALOR_LACUNA`+ em reais, maior lacuna primeiro. Dia já recolhido só volta se a
    lacuna CRESCEU desde então (espelho novo): o resíduo que sobra é OB cuja emissão caiu noutro dia, e insistir
    nele seria trabalho que parece progresso."""
    ano = exercicio or datetime.now().year
    vistos = _tfe_verificados()
    caros = {"/".join(reversed(d.split("-"))) for (d,) in _consulta(
        db, f"SELECT o.data_emissao FROM ordens_bancarias o WHERE {_FALTA} AND o.data_emissao IS NOT NULL GROUP BY 1 "
            "HAVING SUM(o.valor) >= ?", (str(ano), VALOR_LACUNA))}
    out = [(d, n) for d, n in _faltas_tfe(ano, db).items()
           if (n >= minimo or d in caros) and n > vistos.get(d, {}).get("falta_depois", -1)]
    return sorted(out, key=lambda x: -x[1])


@numa_sessao
async def recoletar_tfe(dias: list[str], exercicio: int, prazo: float | None = None, batimento=None,
                        _relogio=time.time) -> dict:
    """`dias`: datas DD/MM/AAAA ou UGs (`lacunas_ug`). `prazo` (epoch) é conferido ENTRE dias; `batimento` renova o lock do runner. Login que falha para a passada:
    cada dia é um login novo, e insistir pediria MFA de novo ao dono."""
    from compliance_agent import siafe_ob_orcamentaria as M
    from compliance_agent.siafe_status_ob import _falha_de_login
    vistos, out = _tfe_verificados(), {}
    for d in dias:
        if prazo is not None and _relogio() >= prazo:
            break
        if batimento:
            batimento()
        antes = _falta(exercicio, d)
        try:
            r = await (M.coletar_por_data if "/" in d else M.coletar_por_ug)(exercicio, d)
        except TimeoutError as exc:
            print(f"[{datetime.now():%F %T}] SIAFE em uso por outra coleta ({exc}): passada encerrada", flush=True)
            break
        depois = _falta(exercicio, d)
        out[d] = {k: r.get(k) for k in ("ok", "estouro", "ingeridas", "erro")} | {"falta_antes": antes,
                                                                                 "falta_depois": depois}
        n = r.get("ingeridas") or 0
        # colheita que parou no PLATÔ sem estourar não é visita: o dia foi cortado (18/09/2026: 979 colhidas, 2.074
        # no espelho). Fica fora do registro para o sensor insistir — com o limiar do coletor já corrigido.
        no_plato = not r.get("estouro") and PLATO[0] <= n < PLATO[1]
        if r.get("ok") and not no_plato:   # só colheita completa conta como visita; erro de login não fecha o dia
            vistos[d if "/" in d else f"{d}@{exercicio}"] = {"quando": datetime.now().isoformat(timespec="seconds"), "falta_antes": antes,
                         "falta_depois": depois, "ingeridas": r.get("ingeridas")}
            TFE_VERIFICADOS.write_text(json.dumps(vistos, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[{datetime.now():%F %T}] {d} (lacuna TFE): {out[d]}", flush=True)
        if not r.get("ok") and _falha_de_login(r):
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--max", type=int, default=3)
    ap.add_argument("--exercicio", type=int, default=None)
    ap.add_argument("--minutos", type=float, default=None, help="não começa outro dia depois deste tempo")
    ap.add_argument("--tfe", action="store_true", help="dias que o espelho TFE aponta como lacuna do SIAFE")
    a = ap.parse_args()
    ano = a.exercicio or datetime.now().year
    if a.tfe:
        ano, alvos, _ = proximos_tfe(ano, a.max)
        if a.listar or not a.auto:
            print(json.dumps({"exercicio": ano, "ugs": lacunas_ug(ano), "dias": lacunas_tfe(ano)}, ensure_ascii=False))
        elif alvos:
            asyncio.run(recoletar_tfe(alvos, ano))
        else:
            print(f"[{datetime.now():%F %T}] nenhuma lacuna do TFE por recolher em {ano}")
        return 0
    if a.listar or not a.auto:
        print(json.dumps(suspeitos(ano), ensure_ascii=False))
        return 0
    ano, dias = proximos(a.max, a.exercicio)
    if dias:
        asyncio.run(recoletar(dias, ano, a.minutos))
    else:
        print(f"[{datetime.now():%F %T}] todos os dias já conferidos pela regra {REGRA}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(_REPO))
    sys.exit(main())
