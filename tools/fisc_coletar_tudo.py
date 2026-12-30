#!/usr/bin/env python3
"""Orquestrador único da coleta de fiscalização — emendas + PCRJ, 2021→hoje.

Roda TUDO em ordem, sob o lock de coleta (1 escritor por vez → nunca 'database
is locked'), com checkpoint retomável em cada etapa. VM-safe: httpx puro, PNCP
por semestre, ContasRio em streaming.

Uso: .venv/bin/python tools/fisc_coletar_tudo.py [--desde 2021] [--pausa 0.9] [--incremental]
Etapas (pule com --pular emendas,pix,favorecidos,pcrj_csv,pncp):
  1. roster Câmara + emendas <desde>..ano-atual (recortes RJ)
  2. planos das emendas PIX (Transferegov, UF=RJ)
  3. favorecidos finais das emendas
  4. ContasRio: despesa por credor <desde>..hoje + contratos <desde>..2023 (limite da fonte)
  5. PNCP: contratos + licitações municipais, por semestre, 2023→hoje

--incremental (p/ timer semanal): só o ano corrente nas emendas (reseta o
checkpoint do ano p/ pegar emendas novas), PIX completo (barato), favorecidos
pendentes, PNCP só o semestre corrente; ContasRio só a despesa de 2024 em diante (o arquivo de ano
fechado ainda muda: 2024 e 2025 seguiam sendo regravados na fonte em 28/12/2026). Interrompida, a
rodada seguinte continua da etapa em que parou (`Rodada`).

--sem-prefeitura: deixa de fora o que é só da Prefeitura (ContasRio, contratos e aditivos dela). A
lista de licitações do PNCP fica: é por município e traz também Estado, TJ, MP e TCE.
"""
import argparse
import asyncio
import json
import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from compliance_agent.coleta_lock import coleta_lock  # noqa: E402
from compliance_agent.collectors import pncp  # noqa: E402
from compliance_agent.emendas import camara, coletor, favorecidos, transferegov  # noqa: E402
from compliance_agent.emendas import db as edb  # noqa: E402
from compliance_agent.pcrj import contasrio, gastos_db  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pcrj_gastos_coletar import gravar_contratos, gravar_licitacoes  # noqa: E402

CONTASRIO_ULTIMO_ANO = 2023   # contratos: o arquivo aberto anual para em 2023 (depois: `contasrio_ingest` e PNCP)
PRIMEIRO_ANO_EMENDAS = 2019
RODADA = Path(__file__).resolve().parent.parent / "data" / "fisc_coletar_tudo.rodada.json"
VALIDADE_RODADA_D = 5         # mais velha que isto, a semana já é outra: recomeça


class Rodada:
    """Etapas já feitas da rodada em curso. 28–30/12/2026: três reinícios do supervisor, e em cada um a coleta refez 3.700 páginas
    de emendas e todos os órgãos do PNCP."""

    def __init__(self, arq: Path, modo: str, hoje: date | None = None):
        self.arq, hoje = arq, hoje or date.today()
        try:
            d = json.loads(arq.read_text("utf-8"))
            vale = d["modo"] == modo and 0 <= (hoje - date.fromisoformat(d["inicio"])).days <= VALIDADE_RODADA_D
        except (OSError, ValueError, KeyError, TypeError):
            vale = False
        self.retomada = vale
        self.d = d if vale else {"inicio": hoje.isoformat(), "modo": modo, "feitas": []}

    def feita(self, etapa: str) -> bool:
        return etapa in self.d["feitas"]

    def marcar(self, etapa: str) -> None:
        if not self.feita(etapa):
            self.d["feitas"].append(etapa)
        self._gravar(self.d)

    def encerrar(self) -> None:
        self._gravar({})

    def _gravar(self, d: dict) -> None:
        tmp = self.arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), "utf-8")
        tmp.replace(self.arq)


def _log(msg):
    print(msg, flush=True)


def _semestres(desde: int, ate: date):
    """[(AAAAMMDD, AAAAMMDD)] por semestre, de <desde> até hoje."""
    janelas = []
    for ano in range(desde, ate.year + 1):
        for ini, fim in (("0101", "0630"), ("0701", "1231")):
            di = date(ano, int(ini[:2]), int(ini[2:]))
            if di > ate:
                continue
            df = min(date(ano, int(fim[:2]), int(fim[2:])), ate)
            janelas.append((f"{ano}{ini}", df.strftime("%Y%m%d")))
    return janelas


def _insistir(con, passo, vezes: int = 10, pausa_s: float = 60):
    """Banco ocupado além da espera não derruba a rodada: 29/12/2026, 6 quedas assim, cada uma refazendo tudo desde 2019 (até 4h50).
    Os passos retomam do que já gravaram."""
    for n in range(vezes):
        try:
            return passo()
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) or n == vezes - 1:
                raise
            con.rollback()
            _log(f"  banco ocupado: espero {pausa_s:.0f} s e retomo ({n + 1}/{vezes - 1})")
            time.sleep(pausa_s)


def _gravavel(r: dict) -> bool:
    """Completo ou PARCIAL: o que veio é dado real (upsert). INDISPONÍVEL não grava nada."""
    return bool(r.get("verificado") or r.get("parcial"))


def _rotulo(r: dict) -> str:
    """Sufixo do log: vazio quando completo; o parcial e o indisponível se declaram (laudo 13/11/2026)."""
    if r.get("verificado"):
        return ""
    if r.get("parcial"):
        return f" [PARCIAL: {r.get('motivo')}]"
    return f" [INDISPONÍVEL: {r.get('motivo')}]"


def _no_escopo(con, cnpj: str, esferas: tuple[str, ...] = ("estado", "prefeitura")) -> bool:
    from compliance_agent.collectors.pncp_resultados import classificar_esfera, esferas_por_ente
    nome = con.execute("select max(orgao_nome) from pcrj_licitacoes where orgao_cnpj=?", (cnpj,)).fetchone()[0]
    return classificar_esfera({"orgao_cnpj": cnpj, "orgao_nome": nome}, esferas_por_ente(con)) in esferas


async def _pncp(con, desde: int, rodada: Rodada, prefeitura: bool = True):
    hoje = date.today()
    pncp_desde = max(desde, 2023)   # PNCP só tem cobertura densa a partir de 2023
    total_c = total_l = 0
    incompletas = 0                 # janelas parciais ou indisponíveis — o resumo não pode calar
    for di, df in _semestres(pncp_desde, hoje):
        if rodada.feita(f"pncp:{di}"):
            continue
        rc = await pncp.coletar_contratos_pcrj(di, df) if prefeitura else {"verificado": True, "itens": []}
        if _gravavel(rc):
            total_c += _insistir(con, lambda itens=rc["itens"]: gravar_contratos(con, itens))
        rl = await pncp.coletar_contratacoes_municipio_rio(di, df)
        if _gravavel(rl):
            total_l += _insistir(con, lambda itens=rl["itens"]: gravar_licitacoes(con, itens))
        incompletas += (not rc.get("verificado")) + (not rl.get("verificado"))
        _log(f"  PNCP {di[:6]}: +{len(rc.get('itens', []))} contratos{_rotulo(rc)}, "
             f"+{len(rl.get('itens', []))} licitações{_rotulo(rl)}")
        if rc.get("verificado") and rl.get("verificado"):
            rodada.marcar(f"pncp:{di}")
    # órgãos municipais descobertos → contratos de cada um
    outros = [r[0] for r in con.execute(
        "select distinct orgao_cnpj from pcrj_licitacoes "
        "where orgao_cnpj is not null and orgao_cnpj != ?", (pncp.CNPJ_PCRJ,))
        if _no_escopo(con, r[0], ("estado", "prefeitura") if prefeitura else ("estado",))]      # Estado e Prefeitura do Rio (dono 19/11): 91 mil contratos federais vinham toda semana
    for cnpj in outros:
        if rodada.feita(f"pncp:{cnpj}"):
            continue
        inteiro = True
        for di, df in _semestres(pncp_desde, hoje):
            rc = await pncp.coletar_contratos_pcrj(di, df, cnpj_orgao=cnpj)
            incompletas += not rc.get("verificado")
            inteiro = inteiro and bool(rc.get("verificado"))
            if _gravavel(rc) and rc["itens"]:
                total_c += _insistir(con, lambda itens=rc["itens"]: gravar_contratos(con, itens))
        if inteiro:
            rodada.marcar(f"pncp:{cnpj}")
    # termos aditivos da Prefeitura (D11): sem esta fase o D11 municipal era cego — o feed nunca
    # atualiza o global e nenhum termo era coletado (2026-11-19). Resumível, só o que falta.
    if prefeitura:
        rt = await pncp.coletar_termos_municipio(con, limite=600)
        _log(f"  PNCP termos PCRJ: {rt['consultados']} contratos consultados, {rt['com_termo']} com "
             f"termo ({rt['termos']} termos)"
             + (f" — {rt['falhas']} falha(s) de leitura: ficam pendentes" if rt["falhas"] else ""))
    _log(f"  PNCP total: {total_c} contratos, {total_l} licitações "
         f"({len(outros)} órgãos municipais extras)"
         + (f" — {incompletas} janela(s) PARCIAL/INDISPONÍVEL: total incompleto" if incompletas else ""))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", type=int, default=2021)
    ap.add_argument("--pausa", type=float, default=0.9)
    ap.add_argument("--incremental", action="store_true")
    ap.add_argument("--pular", default="", help="csv: emendas,pix,favorecidos,pcrj_csv,pncp")
    ap.add_argument("--sem-prefeitura", action="store_true", help="fora: ContasRio, contratos e aditivos da Prefeitura")
    args = ap.parse_args()
    pular = {p.strip() for p in args.pular.split(",") if p.strip()}
    ano_atual = date.today().year
    if args.incremental:
        # emenda antiga continua sendo paga (restos a pagar): todos os anos da base são relidos, não só o corrente
        # — 2019 a 2025 estavam congelados em 10/07/2026
        anos = list(range(PRIMEIRO_ANO_EMENDAS, ano_atual + 1))
    else:
        anos = list(range(args.desde, ano_atual + 1))
    rodada = Rodada(RODADA, " ".join(sys.argv[1:]))
    if rodada.retomada:
        _log(f"retomo a rodada de {rodada.d['inicio']}: {len(rodada.d['feitas'])} etapa(s) já feitas")
    elif args.incremental:
        coletor._ckpt_save({})           # reanda cada ano do zero (upsert só atualiza/insere)
        rodada.marcar("emendas:zeradas")

    with coleta_lock():          # 1 escritor por vez — fim do 'database is locked'
        con = edb.conectar()
        # o timer de segunda 05:40 convive com escritores matinais longos (cerebro_sync 06:25,
        # metacognição 06:50); 60s de busy_timeout não seguram — 5 min seguram (falha real 2026-07-20)
        con.execute("PRAGMA busy_timeout=300000")
        edb.init_schema(con)
        gastos_db.init_schema(con)

        if "emendas" not in pular:
            r = camara.listar_deputados_rj()
            if r["verificado"]:
                _log(f"[1/5] roster: {camara.gravar_roster(con, r['deputados'])} deputados")
            else:
                # roster é só refresh; se já houver roster no DB, a coleta segue
                n_roster = con.execute("select count(*) from deputados_federais_rj").fetchone()[0]
                if n_roster == 0:
                    _log(f"INDISPONÍVEL roster e DB vazio: {r['motivo']}")
                    sys.exit(2)
                _log(f"[1/5] roster: refresh falhou ({r['motivo']}) — usando {n_roster} já no DB")
            for ano in anos:
                res = _insistir(con, lambda a=ano: coletor.coletar_ano(con, a, pausa=args.pausa))
                _log(f"  emendas {ano}: {res}")

        if "pix" not in pular and not rodada.feita("pix"):
            rpix = _insistir(con, lambda: transferegov.coletar_planos_rj(con))
            _log(f"[2/5] emendas PIX (Transferegov): {rpix}")
            if rpix.get("verificado"):
                rodada.marcar("pix")

        if "favorecidos" not in pular:
            # 3h de teto: sobra folga p/ ContasRio+PNCP dentro do TimeoutStartSec=4h do systemd
            rf = _insistir(con, lambda: favorecidos.coletar_favorecidos(con, pausa=args.pausa, orcamento_s=3 * 3600))
            _log(f"[3/5] favorecidos: {rf}")

        if "pcrj_csv" not in pular and not args.sem_prefeitura:
            anos_desp = [a for a in anos if not args.incremental or a >= contasrio.PRIMEIRO_ANO_EMP]
            rc = contasrio.coletar_exercicios(con, anos_desp, familias=("Empenhos",))
            _log(f"[4/5] ContasRio, despesa: {rc.get('resultado', rc)}")
            if not args.incremental:
                rc = contasrio.coletar_exercicios(con, [a for a in anos if a <= CONTASRIO_ULTIMO_ANO], familias=("Contratos",))
                _log(f"[4/5] ContasRio, contratos: {rc.get('resultado', rc)}")

        if "pncp" not in pular:
            _log("[5/5] PNCP municipal por semestre…")
            # 90 dias atrás: em janeiro o que foi publicado no fim de dezembro ainda entra
            desde_pncp = (date.today() - timedelta(days=90)).year if args.incremental else args.desde
            await _pncp(con, desde_pncp, rodada, prefeitura=not args.sem_prefeitura)

    _log("coleta 2021→hoje concluída.")
    # SENTINELA DE SUCESSO para o SLO (config/pipelines.yaml → pcrj-fisc-refresh). Só é escrita aqui, no
    # fim de uma rodada que chegou ao fim — `sys.exit(2)` acima não a toca. O SLO media MAX(emendas.coletado_em),
    # que só anda quando ENTRA emenda nova: em 19/10/2026 a rodada saiu certa com 558 emendas já conhecidas e o
    # alarme acusou 296 h de atraso. Semana sem emenda nova é fato, não defeito.
    (Path(__file__).resolve().parent.parent / "data" / "fisc_coletar_tudo.ok").write_text(
        date.today().isoformat() + "\n", encoding="utf-8")
    rodada.encerrar()


if __name__ == "__main__":
    asyncio.run(main())
