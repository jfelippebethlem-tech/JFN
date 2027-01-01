# -*- coding: utf-8 -*-
"""Trabalhos leves EM CORRENTE: um processo atende muitos jobs seguidos do mesmo tipo (23/12/2026).

O supervisor abre dois processos Python por job (rodar e conferir). No texto (E4) isso custa ~11 s para uma leitura de décimos
de segundo: 3 a 6 mil por hora diante de 537 mil na fila. Aqui a reserva, a ficha, a conferência do efeito e a conclusão são as
MESMAS da fila — só não se abre um interpretador por documento. O supervisor segue atendendo o mesmo tipo em paralelo; a
reserva é atômica, ninguém pega o job do outro.

    python -m compliance_agent.fluxo.corrente --tipo texto --no itcampo --minutos 13 --paralelo 3

Nó «contido» ⇒ espera (a medida é a do supervisor, em `nos.psi`). Documento que prende o processo por mais de PRESO_S: o
processo é morto, o lease vence e o job volta à fila pelo caminho normal, onde tem limite de tempo próprio.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import multiprocessing
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from compliance_agent import sinal_de_vida
from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente, estagio_de
from compliance_agent.fluxo import fila
from compliance_agent.fluxo.executar import _conexao_caiu
from compliance_agent.sei.ocr_docs import liberar_memoria_pdf

# sem cota, sem teto por fonte e sem montante. `ocr` (28/12/2026): documento de 1 página levava 17 a 42 s para 1 a 2 s de
# placa, que ficava a 0% com 62 mil na fila; o resto era abrir dois Python por documento
TIPOS = ("texto", "arquivar", "ocr", "confirmar_ocr")
PRAZO_S = 600.0
PRESO_S = 420.0
LONGOS = {"ocr": 7200.0, "confirmar_ocr": 3600.0}     # documento de centenas de páginas não está preso
# 29/12/2026: com a máquina cheia, um catálogo de 197 páginas passava de 7 min, era morto e recomeçava, cinco vezes, até a
# quarentena. O limite do texto é o do próprio estágio (`timeout_s` do E4).
PRESO_DO_TIPO = {**LONGOS, "texto": 1860.0}
LOTE_LONGO = 3                                        # quem espera atrás de um documento longo volta logo à fila dos outros
LOTE_ARQUIVAR = 100                                   # a maioria já está guardada e fecha de uma vez (`arquivar_guardados`)
RENOVAR_S = 60.0
ALEM_DO_FIM_S = 9000.0     # até quando os outros trabalhadores seguem enquanto um termina o documento longo
LONGO_S = 180.0            # documento pego depois do fim da rodada só conta como longo a partir daqui


class Codigo:
    """O código da árvore mudou desde que este trabalhador abriu? 29/12/2026: correntes de até 3 h seguiam com o leitor antigo
    na memória depois da publicação, e o PDF que o novo lê voltou à quarentena."""

    def __init__(self, cada_s: float = 60.0):
        self.cada_s, self.visto, self.inicial = cada_s, time.time(), self.atual()

    @staticmethod
    def atual() -> str | None:
        try:
            r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout.strip() or None

    def mudou(self) -> bool:
        if self.inicial is None or time.time() - self.visto < self.cada_s:
            return False
        self.visto = time.time()
        return self.atual() not in (None, self.inicial)


def _pulso(con, sinal, fichas: list[int]):
    """O que `sinal_de_vida.pulsar()` faz aqui: diz que o trabalhador não está preso e renova o lease."""
    renovado = [time.monotonic()]

    def pulso() -> None:
        if sinal is not None:
            sinal.value = time.time()
        if time.monotonic() - renovado[0] > RENOVAR_S:
            fila.heartbeats(con, fichas, PRAZO_S)
            renovado[0] = time.monotonic()
    return pulso


def _colega_no_longo(turma, eu: int, ate: float) -> bool:
    """Outro trabalhador ainda está num documento que começou antes do fim da rodada, ou num pego depois que já se mostrou
    longo. 29/12/2026: a rodada seguinte só abre quando o último acaba, e três dos quatro da conferência ficaram 24 min parados à
    espera de um PDF, com 25 mil na fila; em 30/12 repetiu-se com um pego 4 min depois do fim. O documento curto pego depois do
    fim não segura ninguém: a corrente não se estende sozinha."""
    agora = time.time()
    return turma is not None and agora < ate + ALEM_DO_FIM_S and any(
        t > 0 and (t < ate or agora - t > LONGO_S) for i, t in enumerate(turma) if i != eu)


def um(con, job: fila.Job, no: str, dsn: str | None = None, esquema: str | None = None) -> str | None:
    """Roda, confere e conclui UM job, com os mesmos desfechos do supervisor (`_colher`).

    A conexão pode ter caído enquanto o documento longo rodava: o desfecho é gravado numa nova. 29/12/2026: gravava na morta, o
    trabalhador quebrava e a rodada inteira contava como falha, com até 67 documentos feitos."""
    import psycopg

    def gravar(operacao, *a):
        try:
            return operacao(con, *a)
        except psycopg.OperationalError as e:
            if not _conexao_caiu(e) and not con.closed:
                raise
        nova = fila.conectar(dsn, esquema)
        try:
            return operacao(nova, *a)           # a ficha impede gravar duas vezes
        finally:
            nova.close()
    estagio = estagio_de(job.tipo)
    ctx = Contexto(no=no, tipo=job.tipo, chave=job.chave, ficha=job.ficha, tentativa=job.tentativas,
                   correlation_id=job.correlation_id)
    try:
        r = estagio.handler(job.payload or {}, ctx)
        ok = bool(estagio.efeito(job.payload or {}, ctx, r))
    except ErroPermanente as e:
        return gravar(fila.falhar, job.ficha, str(e), False, "permanente")
    except fila.Adiado as e:
        return gravar(fila.adiar, job.ficha, f"{type(e).__name__}: {e}", e.reabre_em, e.no)
    except Exception as e:                    # noqa: BLE001 — um documento não derruba a corrente: o erro vai ao job
        if isinstance(e, psycopg.OperationalError) and _conexao_caiu(e):
            return gravar(fila.adiar, job.ficha, f"infra: conexão com o PostgreSQL caiu ({str(e)[:160]})")
        return gravar(fila.falhar, job.ficha, f"{type(e).__name__}: {e}", True, "erro")
    r = fila.Resultado(efeito=r.efeito, efeito_conferido=ok, eventos=r.eventos)
    motivo = None if ok else "efeito não conferido: " + json.dumps(r.efeito.get("conferencia"), ensure_ascii=False, default=str)
    return gravar(fila.concluir, job.ficha, r, motivo)


@contextmanager
def posse(fichas: list[int], dsn: str | None, esquema: str | None):
    """Renova o lease do documento longo enquanto ele roda (o laço só renova entre um e outro). Conexão própria: a do laço está
    ocupada. Banco fora: o lease vence e o job volta à fila, como em qualquer queda."""
    import psycopg
    fim = threading.Event()

    def renovar() -> None:
        while not fim.wait(RENOVAR_S):
            try:
                c = fila.conectar(dsn, esquema)
                try:
                    fila.heartbeats(c, fichas, PRAZO_S)
                finally:
                    c.close()
            except (psycopg.Error, OSError) as e:     # a próxima volta tenta de novo
                print(f"corrente: lease não renovado: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr)
    t = threading.Thread(target=renovar, daemon=True)
    t.start()
    try:
        yield
    finally:
        fim.set()
        t.join(timeout=30)


def _viva(con, dsn: str | None, esquema: str | None):
    """A mesma conexão, ou outra se ela caiu: sem isto o documento seguinte do lote quebrava o trabalhador."""
    import psycopg
    try:
        con.execute("SELECT 1")
        return con
    except psycopg.OperationalError:
        con.close()
        return fila.conectar(dsn, esquema)


def contido(con, no: str) -> bool:
    """`JFN_CORRENTE_SOB_CPU=1` (VMs, 28/12/2026): só CPU ocupada não a para, porque roda em prioridade mínima e usa a sobra;
    memória e disco apertados param sempre. Na VM-3 o OCR segurava a CPU e a leitura passava dois terços do tempo esperando."""
    r = con.execute("SELECT psi->>'estado', psi->'motivos' FROM nos WHERE no = %s", (no,)).fetchone()
    if not r or r[0] != "contido":
        return False
    so_cpu = bool(r[1]) and all(str(m).startswith("cpu some") for m in r[1])
    return not (so_cpu and os.environ.get("JFN_CORRENTE_SOB_CPU") == "1")


def trabalhar(tipo: str, no: str, ate: float, sinal=None, dsn: str | None = None, esquema: str | None = None,
              esperar_s: float = 15.0, pacote: int = 0, max_pacotes: int = 0, turma=None, eu: int = 0) -> dict:
    """Laço de um trabalhador até `ate` (time.time). Fila vazia encerra. `pacote` = quantos `arquivar` saem juntos num tar
    (`estagios.arquivar_pacote`); `max_pacotes` encerra depois de tantos (ensaio)."""
    conta: dict[str, int] = {}
    recursos = estagio_de(tipo).recursos          # TODOS: a conferência do OCR pede dois e, só com o 1º, a reserva vinha vazia
    con, codigo = fila.conectar(dsn, esquema), Codigo()
    try:
        while (no_prazo := time.time() < ate) or _colega_no_longo(turma, eu, ate):
            if sinal is not None:
                sinal.value = time.time()
            if codigo.mudou():
                conta["codigo_novo"] = 1
                break
            if contido(con, no):
                conta["espera"] = conta.get("espera", 0) + 1
                time.sleep(esperar_s)
                continue
            n = pacote or (LOTE_LONGO if tipo in LONGOS else LOTE_ARQUIVAR if tipo == "arquivar" else fila.LOTE_MAX) if no_prazo else 1
            jobs = fila.reservar_lote(con, no, dict.fromkeys(recursos, n), PRAZO_S, tipos=[tipo], liberacao=True, maximo=n)
            if not jobs:
                break
            if pacote:
                for k, v in _em_pacote(con, jobs, no, sinal).items():
                    conta[k] = conta.get(k, 0) + v
                if max_pacotes and conta.get("pacotes", 0) >= max_pacotes:
                    break
                continue
            if tipo == "arquivar":
                from compliance_agent.aplicacao.estagios import arquivar_guardados
                feitos, jobs = arquivar_guardados.fechar(con, jobs, no)
                if feitos:
                    conta["feito"] = conta.get("feito", 0) + feitos
            renovado, minhas = time.monotonic(), {j.ficha for j in jobs}
            for i, job in enumerate(jobs):
                if time.monotonic() - renovado > RENOVAR_S:
                    minhas, renovado = fila.heartbeats(con, [j.ficha for j in jobs[i:]], PRAZO_S), time.monotonic()
                if job.ficha not in minhas:
                    estado = "lease perdido"
                else:
                    if sinal is not None:
                        sinal.value = time.time()
                    if turma is not None:
                        turma[eu] = time.time()
                    sinal_de_vida.PULSO = _pulso(con, sinal, [j.ficha for j in jobs[i:]])
                    with posse([j.ficha for j in jobs[i:]], dsn, esquema):
                        estado = um(con, job, no, dsn, esquema) or "recusado"
                    if turma is not None:
                        turma[eu] = 0.0
                    con = _viva(con, dsn, esquema)
                    if tipo in LONGOS:
                        liberar_memoria_pdf()
                conta[estado] = conta.get(estado, 0) + 1
    finally:
        sinal_de_vida.PULSO = None
        con.close()
    return conta


def _em_pacote(con, jobs: list[fila.Job], no: str, sinal) -> dict:
    from compliance_agent.aplicacao.estagios import arquivar_pacote as P
    renovado = [time.monotonic()]

    def pulso() -> None:
        if sinal is not None:
            sinal.value = time.time()
        if time.monotonic() - renovado[0] > RENOVAR_S:
            fila.heartbeats(con, [j.ficha for j in jobs], PRAZO_S)
            renovado[0] = time.monotonic()
    return P.atender(con, jobs, no, lambda job: um(con, job, no), pulso)


def devolver_memoria() -> None:
    """Bloco acima de 1 MB (imagem de página) volta ao sistema assim que é solto. 29/12/2026, it-campo: a glibc sobe esse limite
    sozinha até 32 MB, e cada trabalhador do OCR segurava um bloco de 700 a 940 MB de imagens já soltas."""
    import ctypes
    if ajusta := getattr(ctypes.CDLL(None), "mallopt", None):        # só a glibc tem
        ajusta(-3, 1 << 20)                                          # M_MMAP_THRESHOLD


def _filho(tipo: str, no: str, ate: float, sinal, saida, pacote: int, max_pacotes: int, turma=None,
           eu: int = 0) -> None:
    from compliance_agent.aplicacao.estagios.arvore import reaproveitar_conexoes
    from compliance_agent.aplicacao.estagios.texto import manter_canal_aberto
    reaproveitar_conexoes()
    manter_canal_aberto()
    devolver_memoria()
    saida.put(trabalhar(tipo, no, ate, sinal, pacote=pacote, max_pacotes=max_pacotes, turma=turma, eu=eu))


def correr(tipo: str, no: str, minutos: float, paralelo: int, pacote: int = 0, max_pacotes: int = 0) -> dict:
    ctx = multiprocessing.get_context("spawn")
    ate, saida, total = time.time() + minutos * 60, ctx.Queue(), {"presos": 0, "quebrados": 0}
    turma = ctx.Array("d", paralelo) if tipo in LONGOS else None

    def abrir(eu: int):
        s = ctx.Value("d", time.time())
        p = ctx.Process(target=_filho, args=(tipo, no, ate, s, saida, pacote, max_pacotes, turma, eu), daemon=True)
        p.start()
        return p, s
    filhos = [abrir(eu) for eu in range(paralelo)]
    while any(f is not None for f in filhos):
        for eu, f in enumerate(filhos):
            if f is None:
                continue
            p, s = f
            if p.is_alive():
                if time.time() - s.value > PRESO_DO_TIPO.get(tipo, PRESO_S):
                    p.kill()
                    if turma is not None:          # morto no meio do documento: os outros não o esperam
                        turma[eu] = 0.0
                    total["presos"] += 1
                    p.join()
                    total["quebrados"] += 1
                    filhos[eu] = None
                continue
            p.join()
            filhos[eu] = None
            if p.exitcode != 0:
                total["quebrados"] += 1
                continue
            conta = saida.get(timeout=30)          # de quem for: a soma é da rodada, e só quem saiu bem escreve
            for k, n in conta.items():
                total[k] = total.get(k, 0) + n
            # 30/12/2026: cada publicação esvaziava a rodada até o documento longo do colega acabar (58 min, placa parada). O
            # substituto é um Python novo: já nasce com o código publicado.
            if total.get("codigo_novo", 0) > total.get("repostos", 0) and (
                    time.time() < ate or _colega_no_longo(turma, eu, ate)):
                total["repostos"] = total.get("repostos", 0) + 1
                filhos[eu] = abrir(eu)
        time.sleep(1)
    return total


def unica(tipo: str, no: str, pasta: Path | None = None):
    """Trava de uma corrente por tipo e máquina; None se já há outra. A trava da rotina só vale para quem o motor lança: em
    29/12/2026 duas correntes iniciadas à mão dobraram os leitores e encheram a memória do it-campo (12% livre, nenhum texto lá)."""
    pasta = pasta or Path(__file__).resolve().parents[2] / "data" / "locks"
    pasta.mkdir(parents=True, exist_ok=True)
    f = open(pasta / f"corrente_unica_{tipo}_{no}.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tipo", choices=TIPOS, default="texto")
    ap.add_argument("--no", required=True)
    ap.add_argument("--minutos", type=float, default=13)
    ap.add_argument("--paralelo", type=int, default=3)
    ap.add_argument("--pacote", type=int, default=0, help="só `arquivar`: até N originais por tar (300 MB); 0 = um a um")
    ap.add_argument("--max-pacotes", type=int, default=0, help="encerra depois de N pacotes (ensaio); 0 = até o tempo acabar")
    a = ap.parse_args(argv)
    if a.pacote and a.tipo != "arquivar":
        ap.error("--pacote só vale para --tipo arquivar")
    trava = unica(a.tipo, a.no)
    if trava is None:
        print(json.dumps({"recusada": f"já há corrente de {a.tipo} em {a.no}"}, ensure_ascii=False))
        return 0
    if os.environ.get("JFN_CORRENTE_SOB_CPU") == "1":
        os.nice(15)                          # os filhos herdam
    t = correr(a.tipo, a.no, a.minutos, a.paralelo, a.pacote, a.max_pacotes)
    print(json.dumps(t, ensure_ascii=False))
    return 1 if t["quebrados"] == a.paralelo else 0


if __name__ == "__main__":
    sys.exit(main())
