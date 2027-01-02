# -*- coding: utf-8 -*-
"""Supervisor do motor de fluxo — um por máquina (`jfn-fluxo@<no>.service`; plano mestre v2 §3.3).

O laço SÓ ESCOLHE. Cada volta:
  1. mede a pressão (governador) e grava o heartbeat do nó em `nos`;
  2. se tiver a liderança (advisory lock 42), roda o planejador;
  3. colhe os filhos que terminaram: handler ok → filho de CONFERÊNCIA do efeito → concluir (feito/falhou_efeito,
     eventos na mesma transação) · erro → falhar (backoff/quarentena) · tempo estourado → mata e falha;
  4. renova o lease dos filhos vivos — lease perdido (outro nó assumiu) ⇒ mata o filho, o trabalho dele não vale;
  5. reserva jobs enquanto houver slot livre e lança cada um em SUBPROCESSO ISOLADO:
     `systemd-run --user --scope --slice=jfn-coletor.slice -p MemoryMax=… -p CPUWeight=…` + `timeout` (a fatia do
     egress da O0.4: deploy/seguranca/nftables-egress.nft casa por cgroup v2 — job sem rede interna), quando o
     systemd do usuário responde; senão subprocess com `prlimit` (RLIMIT_DATA), nice e `timeout`. Na reserva: só
     estágio LIBERADO (O9.0), slot transitório do yaml só para as rotinas dele (D1) e o ritmo da assinatura lido
     do PG (fluxo/ritmo.py; sem medição = porta fechada) somado ao guarda local.
Entre voltas espera `LISTEN jfn_jobs` (job novo acorda na hora), no máximo 60 s — 2 s com filho rodando.

Catraca (tests/test_fluxo_supervisor.py): este módulo não importa `compliance_agent.aplicacao` e o handler roda
num PID diferente do supervisor. Matar o supervisor no meio não perde o job: o lease vence e o planejador o
devolve à fila (o estágio é idempotente pela chave).
"""
from __future__ import annotations

import json
import logging
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from compliance_agent.evidencias import ENV_DSN, dsn_vigente
from compliance_agent.fluxo import fila, fonte_coleta, governador, interruptores, planejador, schema
from compliance_agent.fluxo import grafo as grafo_mod
from compliance_agent.fluxo.fila import Job, Resultado

log = logging.getLogger("jfn.fluxo.supervisor")
RAIZ = Path(__file__).resolve().parents[2]
MODULO_FILHO = "compliance_agent.fluxo.executar"

# teto por recurso: (MemoryMax, CPUWeight, tempo máximo em s). Job com vários recursos pega o mais folgado.
LIMITES: dict[str, tuple[str, int, int]] = {
    "cpu_leve": ("1G", 50, 900), "cpu_pesado": ("3G", 30, 3600), "navegador": ("3G", 50, 3600),
    "gpu": ("6G", 50, 7200), "llm": ("1G", 20, 1800), "materializar": ("1G", 200, 600), "disco": ("1G", 20, 3600),
    "remoto": ("3G", 30, 9000),       # 3G: sem a outra máquina, a rotina pode cair no cálculo local
}
LIMITE_CONFERIR = ("512M", 50, 120)
# teto de memória do filho SEM systemd: RLIMIT_DATA (heap + mmap anônimo ≈ memória de fato). NÃO RLIMIT_AS: o Chromium
# reserva dezenas de GB de espaço de endereço e morre ao abrir sob qualquer RLIMIT_AS (medido na VM-2 em 25/11 com 2 e
# 8 GB; com RLIMIT_DATA de 2 GB gera o PDF) — o E16 (PDF) e o navegador real do E2/E3 caíam em quarentena.
RLIMIT_FILHO = resource.RLIMIT_DATA
PLANEJAR_A_CADA_S = 10.0
ESPERA_OCIOSA_S = 60.0
ESPERA_COM_FILHO_S = 2.0
# 16/12/2026 (medido no PG, fila 204 mil): a reserva que NÃO acha job lê a fila inteira — 1,6–1,8 s — e roda sob a trava
# global (fila.CHAVE_RESERVA) que serializa as 4 máquinas. Cada volta (≤ 2 s com filho) terminava numa dessas; a trava
# vivia ocupada (3 nós esperando) e o motor inteiro reservava ~44 jobs/min, enquanto o it-campo tinha 4 vagas cpu_leve
# livres e 144 mil textos na fila. Busca vazia com as MESMAS vagas (ou menos) não se repete por REPETIR_FALTA_S: job
# novo para uma vaga que já estava livre espera no máximo isso; vaga que se libera reserva na hora.
REPETIR_FALTA_S = 15.0
RENOVAR_A_CADA_S = 30.0             # o lease é de `prazo_s` (120 s); renovar a cada volta era só gravação
PULSO_MAX_S = 1800.0                # laço preso além disso é defeito de verdade: o lease vence e outro nó assume
SAUDE_A_CADA_S = 60.0               # a saúde conta a tabela de jobs inteira (1,3 milhão): não a cada ciclo de 10 s


def causa_primeiro(texto: str, teto: int = 1500) -> str:
    """O fim do stderr com a EXCEÇÃO na frente. 21/12/2026: quem lista `erro_resumo` mostra o começo, e o começo era o
    aviso do `fitz` + «Traceback (most recent call last)» — a causa ficava escondida em todas as quarentenas."""
    fim = texto[-teto:]
    if "Traceback (most recent call last)" not in texto:
        return fim
    linhas = texto.splitlines()
    # depois do último quadro do rastro: a mensagem de várias linhas terminava em «rsync: … Broken pipe», lido como causa
    quadro = max((i for i, x in enumerate(linhas) if x.startswith('  File "')), default=-1)
    causa = next((x for x in linhas[quadro + 1:] if re.match(r"[A-Za-z_][\w.]*(:|$)", x)), "")
    return f"{causa[:400]}\n{fim}" if causa else fim


def falta_recente(falta: tuple[frozenset, float] | None, livres: Mapping[str, int], agora: float,
                  janela_s: float = REPETIR_FALTA_S) -> bool:
    """A última reserva vazia (vagas livres naquela hora, quando) ainda vale para estas vagas: nenhuma vaga nova e
    dentro da janela. Vaga a mais (um filho terminou) ⇒ False, reserva já."""
    if falta is None or janela_s <= 0:
        return False
    vagas, quando = falta
    return agora - quando < janela_s and frozenset(k for k, n in livres.items() if n > 0) <= vagas
# recarga suave (SIGUSR1): teto de espera pelos filhos antes de sair matando o que sobrou (o job volta à fila).
# Filho LONGO (rodando há mais de LONGO_S) não para o nó: enquanto houver um, o supervisor segue trabalhando com o
# código antigo; sem nenhum, para de reservar, espera os curtos (minutos) e sai. Medido 4/12/2026: o zelador da VM-2
# leva ~5 h — esperar com o nó parado custaria horas por deploy, e matá-lo fazia o disco ficar em 95%.
KEEPALIVE_LIDER = {"tcp_keepalives_idle": 60, "tcp_keepalives_interval": 15, "tcp_keepalives_count": 4}
RECARGA_MAX_S = 6 * 3600.0
LONGO_S = 600.0
# 21/12/2026: na recarga o it-campo parava de reservar e ficava com 22 vagas vazias à espera de 8 `confirmar_ocr` (15–35
# min cada), a cada deploy. Estágio do motor sem `llm` recomeça sem perda (idempotente, a parada não gasta tentativa):
# espera-se só isto por ele. O que gasta cota (`llm`) e as rotinas `legado:` seguem esperados como antes.
DRENO_S = 180.0


def recomeca_sem_perda(job: Job) -> bool:
    # 22/12/2026: a rotina `legado:` também traz `estagio` no payload (backup = E17) e morria 3 min depois de publicar
    # 29/12/2026: a corrente fecha documento por documento e a parada devolve os que estavam na mão (`fila.devolver_do_no`);
    # esperada como rotina, deixava o it-campo até 10 min com as vagas vazias a cada publicação
    if job.tipo.startswith("legado:") and "_corrente_" in job.tipo:
        return True
    return (bool((job.payload or {}).get("estagio")) and not job.tipo.startswith("legado:")
            and not gasta_cota(job))


def gasta_cota(job: Job) -> bool:
    """23/12/2026: a recarga da VM-2 matou 4 perícias de 10–21 min; refeitas, gastam a assinatura duas vezes. Espera-se.
    26/12/2026: menos a leitura de fatos, que grava cada parte lida e retoma dali: uma de 70 partes, começada depois do
    pedido, deixou a VM-1 mais de 35 min sem lançar nada, com 2 vagas livres e 414 processos na fila."""
    return job.tipo != "fatos" and ("llm" in job.recursos or bool((job.payload or {}).get("ritmo")))


def custa_horas(job: Job) -> bool:
    """Rotina `legado:` com prazo de 2 h ou mais (backup, SIAFE diário, zelador): morta no meio, recomeça do zero.
    22/12/2026: 5 publicações no mesmo dia mataram 5 backups do compliance.db (2 h 30 cada; 44 GB de cópia crua no disco)
    porque passavam por «recomeça sem perda» ou haviam começado depois do pedido de recarga. Ela segura a recarga em qualquer caso, até RECARGA_MAX_S."""
    # 28/12/2026: a corrente fecha documento por documento, não recomeça do zero. Com prazo de 2 h 30, a do OCR ficava de fora em
    # toda publicação enquanto o esvaziamento das nuvens segurava a recarga, e a placa parava com 60 mil na fila
    return (job.tipo.startswith("legado:") and "_corrente_" not in job.tipo
            and float((job.payload or {}).get("timeout_s") or 0) >= 7200)


RITMO_VALE_S = 20.0             # por quanto a resposta «a assinatura pode?» vale no laço
VERSAO_A_CADA_S = 60.0          # confere se a árvore andou (git rev-parse) — ver recarregar_se_codigo_mudou
SAIDAS_DE_SINAL = (-15, -9, 137, 143)
SAIDA_PERMANENTE = 3                  # = executar.SAIDA_PERMANENTE (sem importar o filho: catraca)
SAIDA_ADIADO = 4                      # = executar.SAIDA_ADIADO: espera conhecida, sem gastar tentativa
ESPERA_TEXTO_S = 6 * 3600      # E8 "esperando texto": reabre em 6 h (JFN_E8_ESPERA_TEXTO_S sobrepõe)


def _bytes(txt: str) -> int:
    mult = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30}
    return int(float(txt[:-1]) * mult[txt[-1]]) if txt[-1] in mult else int(txt)


TETO_MEMORIA_MAX = "4G"


def teto_seguinte(mem: str) -> str:
    """O dobro, até TETO_MEMORIA_MAX. 29/12/2026: dois `fatos` de processos grandes morreram 8 vezes em 24 h na VM-3 no mesmo
    1 GB, com 8 GB livres, e cada volta relia pela assinatura a parte perdida."""
    return f"{min(2 * _bytes(mem), _bytes(TETO_MEMORIA_MAX)) >> 20}M"


def limites_do_job(recursos: list[str], payload: Mapping | None = None) -> tuple[str, int, int]:
    escolhidos = [LIMITES.get(r, LIMITES["cpu_leve"]) for r in (recursos or ["cpu_leve"])]
    mem = max([m for m, _, _ in escolhidos] + [t for t in [(payload or {}).get("teto_memoria")] if t], key=_bytes)
    peso = min(p for _, p, _ in escolhidos)
    tempo = int((payload or {}).get("timeout_s") or max(t for _, _, t in escolhidos))
    return mem, peso, tempo


def montar_comando(fase: str, entrada: Path, saida: Path, limites: tuple[str, int, int], isolamento: str,
                   python: str = sys.executable, unidade: str | None = None) -> list[str]:
    """Função pura: o argv exato do filho. `isolamento` = 'systemd' ou 'subprocesso'."""
    mem, peso, tempo = limites
    base = [python, "-m", MODULO_FILHO, fase, str(entrada), str(saida)]
    if shutil.which("timeout"):
        base = ["timeout", "-k", "10", str(tempo)] + base
    if isolamento == "systemd":
        # Wants+After do jfn-egress: fatia que (re)nasce com este escopo só o executa depois de a regra nftables ser
        # recarregada para o ID novo do cgroup (medido 24/11: sem isso, ms de janela com egress aberto). Onde a unit
        # não existe (it-campo), Wants/After de unit ausente não bloqueiam.
        # --collect: o escopo que termina em falha sai da lista do systemd (21 restos de 18/12 viravam «serviço caído»)
        return ["systemd-run", "--user", "--scope", "--quiet", "--slice=jfn-coletor.slice", "--collect",
                "-p", "Wants=jfn-egress.service", "-p", "After=jfn-egress.service",
                "-p", f"MemoryMax={mem}", "-p", f"CPUWeight={peso}"] + ([f"--unit={unidade}"] if unidade else []) \
            + ["--"] + base
    return base


def _mudou_entre(de: str, para: str) -> list[str] | None:
    """Arquivos que mudaram entre dois commits; None = não deu para saber."""
    try:
        r = subprocess.run(["git", "diff", "--name-only", de, para, "--"], cwd=RAIZ, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.split("\n")[:-1] if r.returncode == 0 else None


def _carregado_aqui(arquivos: list[str]) -> bool:
    """Algum destes arquivos está em memória neste processo? O fluxo.yaml não conta (recarrega a quente); o propagacao.yaml conta."""
    meus = {str(Path(f).resolve()) for m in list(sys.modules.values()) if (f := getattr(m, "__file__", None))}
    return any(a == "config/propagacao.yaml" or a.startswith("compliance_agent/fluxo/") or str((Path(RAIZ) / a).resolve()) in meus
               for a in arquivos)


def _hash_yaml() -> str:
    import hashlib
    return hashlib.sha256(Path(grafo_mod.CAMINHO).read_bytes()).hexdigest()


LOG_VIDA_S = 300.0


def volta_com_movimento(r: dict) -> bool:
    """A volta fez algo (colheu, lançou, perdeu lease, planejou, recarregou o grafo)? 9/12/2026: a volta quieta ia ao
    log em INFO a cada ~0,5 s — o boot.log do it-campo chegou a 210 MB (~40 MB/dia no C:). Quieta vai em DEBUG."""
    return bool(any((r.get("colhidos") or {}).values()) or r.get("lancados") or r.get("leases_perdidos")
                or "grafo" in r or "planejador" in r)


def matar_escopo(unidade: str | None, rodar=None) -> bool:
    """Mata o escopo INTEIRO do job (25/11/2026: neto destacado sobrevivia ao `timeout`/killpg — o despachante antigo
    ficou órfão horas com 1 GB). Escopo já vazio/inexistente: nada a fazer. NUNCA levanta: em 22/12/2026 (17h52, 17h54 e
    17h58) o systemd do it-campo carregado passou dos 15 s e a faxina derrubou o supervisor com todos os filhos."""
    if not unidade:
        return True
    try:
        (rodar or subprocess.run)(["systemctl", "--user", "kill", "--signal=SIGKILL", f"{unidade}.scope"],
                                  capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("faxina do escopo %s não confirmada (%s): sigo trabalhando", unidade, type(exc).__name__)
        return False
    return True


def passou_do_teto(unidade: str | None, rodar=None) -> bool:
    """O kernel matou o job por passar do MemoryMax DELE? O systemd guarda isso no escopo (Result=oom-kill). 25/12/2026: a
    morte chegava como «rc=-15», igual à de um reinício, e as 11 da mesma rotina pareciam efeito do deploy."""
    if not unidade:
        return False
    try:
        r = (rodar or subprocess.run)(["systemctl", "--user", "show", "-p", "Result", "--value", f"{unidade}.scope"],
                                      capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if (r.stdout or "").strip() == "oom-kill":
        return True
    try:                    # com --collect o escopo morto some na hora e o `show` responde «success»: o diário guarda
        r = (rodar or subprocess.run)(["journalctl", "--user", "-o", "cat", "-n", "20", "--no-pager", "-u", f"{unidade}.scope"],
                                      capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "result 'oom-kill'" in (r.stdout or "")


def matar_escopos_orfaos(rodar=subprocess.run) -> list[str]:
    """Na PARTIDA (9/12/2026): o supervisor ainda não tem filho, logo todo escopo `jfn-job-*` ATIVO é do supervisor
    anterior — o escopo do `systemd-run --scope` vive fora do cgroup do serviço e sobrevive à queda dele. Congelado
    pelo governador (SIGSTOP leva o `timeout` junto), ficava para sempre segurando trava e vaga (VM-1 22 h, VM-2 7
    dias). A reserva dele no PG já não renova: o job volta à fila pelo lease. Mata o escopo inteiro."""
    try:
        r = rodar(["systemctl", "--user", "list-units", "--type=scope", "--no-legend", "--plain", "jfn-job-*"],
                  capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return []
    mortos = []
    for linha in (r.stdout or "").splitlines():
        partes = linha.split()
        if len(partes) >= 3 and partes[0].startswith("jfn-job-") and partes[0].endswith(".scope") \
                and partes[2] == "active":
            unidade = partes[0].removesuffix(".scope")
            if matar_escopo(unidade, rodar):
                mortos.append(unidade)
    return mortos


def systemd_disponivel() -> bool:
    """O systemd do usuário aceita escopo transitório? (cron sem barramento e contêiner não aceitam)."""
    if not shutil.which("systemd-run"):
        return False
    try:
        r = subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "true"], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def motivo_ritmo(tarefa: str) -> str | None:
    """O MESMO guarda de LLM do despachante antigo (`propagacao._motivo_ritmo`): `llm/contingencia.motivo_bloqueio`,
    que lê `llm/ritmo_assinatura` e o teto diário do motor. None = pode; leitura que falha = espera (nunca fura o
    teto). Atenção: o arquivo de medição mora na máquina que roda `ritmo_assinatura --medir` (VM-1)."""
    try:
        from compliance_agent.fluxo import ritmo as ritmo_pg
        return ritmo_pg.motivo_local(tarefa)         # contingência + a exceção do dono (só no escopo do ensaio)
    except (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return f"guarda de ritmo ilegível ({type(exc).__name__}: {exc})"[:300]


def _rss_kb(pid: int) -> int:
    try:
        for ln in Path(f"/proc/{pid}/status").read_text().splitlines():
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1])
    except (OSError, ValueError):
        pass
    return 0


def _rss_grupo_kb(pgid: int) -> int:
    """RSS somada do grupo de processos do job (o filho direto é só o invólucro `timeout`; o trabalho está nos netos)."""
    total = 0
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if os.getpgid(int(d.name)) == pgid:
                total += _rss_kb(int(d.name))
        except (OSError, ValueError):
            continue
    return total


@dataclass
class Filho:
    job: Job
    fase: str                                   # 'rodar' | 'conferir'
    proc: subprocess.Popen
    pasta: Path
    inicio: float
    tempo_max: float
    resultado: dict | None = None
    parado: bool = False                        # SIGSTOP do governador
    unidade: str | None = None                  # escopo systemd nomeado (morto inteiro ao encerrar)


def em_corrente(tipos_rodando) -> list[str]:
    """Os tipos que a corrente (`fluxo.corrente`) está lendo neste nó: rotina `legado:<tipo>_corrente_<nó>`. O avulso do mesmo
    tipo abre dois Python por documento: 17 deles tomavam metade da memória do it-campo e o governador matava OCR."""
    return sorted({t.removeprefix("legado:").split("_corrente_")[0] for t in tipos_rodando if "_corrente_" in t})


# 9/12/2026: o SIGSTOP congela o grupo inteiro, `timeout` junto — e o relógio dele é de parede: o job curto congelado
# estoura o prazo ao voltar sem ter rodado (observar: lançado 04:27, congelado 04:30, rc=124 às 04:43; 3–14 por dia).
# Só job com prazo longo é congelável; o curto acaba logo e libera a CPU sozinho.
SUSPENDER_MIN_S = 1800.0


def alvo_da_suspensao(filhos, rss: dict):
    """O filho a congelar sob pressão: o de maior RSS entre os não parados com prazo ≥ SUSPENDER_MIN_S (None se não
    houver). Job da assinatura (payload com `ritmo`) nunca: espera a rede, não a CPU, e a chamada paga vence congelada
    (MEDIDO 01/01/2027, 30 h: 201 leituras e 6 perícias congeladas na VM-2 e na VM-3)."""
    elegiveis = [f for f in filhos if not f.parado and f.tempo_max >= SUSPENDER_MIN_S and not (f.job.payload or {}).get("ritmo")]
    return max(elegiveis, key=lambda f: rss.get(id(f), 0), default=None)


# 27/11/2026 (dono: «use todo o poder de todas as máquinas»): leituras da assinatura simultâneas POR NÓ. As VMs
# (2 vCPU) seguem com 1; o it-campo vai a 4 (= slot `llm` dele). O total da conta segue no teto `assinatura_claude`.
VAGAS_CLAUDE = {"itcampo": 6, "vm2": 4, "vm1": 3, "vm3": 5}   # 4→2 em 28/11 (cota); 4/12 dono: «força máxima», assinatura até 85%


def vagas_do_no(slots: dict[str, int]) -> dict[str, int]:
    """As vagas do nó na porcentagem do interruptor `vagas_pct` (JFN_VAGAS_PCT); recurso que existe fica com ao menos 1. A do
    Claude não entra: tem interruptor próprio (`vagas_claude`), e cortar o disco cortava a perícia junto (26/12/2026)."""
    try:
        pct = float(os.environ.get("JFN_VAGAS_PCT") or 100)
    except ValueError:
        pct = 100.0
    if not 1 <= pct < 100:
        return dict(slots)
    return {r: n if r == "llm" else max(1, int(n * pct / 100)) if n else 0 for r, n in slots.items()}


@dataclass
class Supervisor:
    no: str
    dsn: str | None = None
    esquema: str | None = None
    slots: dict[str, int] | None = None
    grafo: Mapping[str, list] | None = None        # None = config/fluxo.yaml (grafo.carregar)
    contrato: Mapping[str, Mapping] | None = None
    tetos: Mapping[str, int] | None = None
    ritmos: set[str] | None = None
    ritmo: Callable[[str], str | None] | None = None   # None = PG (fluxo/ritmo.py) + guarda local (motivo_ritmo)
    restritos: Mapping[str, list[str]] | None = None   # slot transitório do nó → tipos que podem usá-lo (D1)
    terminais: Mapping[str, str] | None = None         # 'fonte/tipo' sem consumidor DECLARADO (grafo.terminais)
    dividas: Mapping[str, str] | None = None           # evento sem consumidor com motivo declarado (saúde)
    nos_esperados: tuple[str, ...] | None = None       # nós do yaml: fora = DEGRADADO na saúde do ciclo (1.15)
    prazo_s: float = 120.0
    isolamento: str = "auto"                    # auto | systemd | subprocesso
    chave_lideranca: int = planejador.CHAVE_LIDERANCA
    medir: Callable[[], governador.Medida] = governador.medir
    repetir_falta_s: float = REPETIR_FALTA_S
    renovar_a_cada_s: float = RENOVAR_A_CADA_S
    saude_a_cada_s: float = SAUDE_A_CADA_S
    filhos: list[Filho] = field(default_factory=list)

    def __post_init__(self):
        self.dsn = self.dsn or dsn_vigente()
        self.esquema = schema.validar_esquema(self.esquema or fila.esquema_vigente())
        slots_dados = self.slots is not None
        self.slots = dict(self.slots if slots_dados else governador.SLOTS_INICIAIS.get(self.no, {}))
        self._env_boot = interruptores.capturar_ambiente()   # drop-in/.env do nó: o degrau «ambiente» dos interruptores
        # nunca 0.0: `monotonic` conta desde o BOOT, e na máquina ligada há menos de RELER_S a 1ª leitura era pulada —
        # it-campo, 22/12/2026: 4 quedas seguidas do supervisor sem `vagas_claude` depois do `wsl --shutdown`
        self._interruptores_lidos_em = float("-inf")
        self._interruptores_publicados: dict | None = None
        self._volta_em = time.monotonic()            # início da volta corrente: o pulso vê por aqui o laço preso
        self._hash_grafo = None                      # só o grafo REAL (lido do yaml) se recarrega a quente
        self._teto_vivo: dict[str, int] = {}         # teto adaptativo vigente (fluxo.teto_adaptativo), relido a cada 60 s
        self._teto_lido_em = float("-inf")
        if self.grafo is None:                       # o grafo real: inválido ⇒ o supervisor não sobe (portão)
            self._hash_grafo = _hash_yaml()
            g = grafo_mod.carregar()
            if not slots_dados:                      # §3.4 + o transitório declarado no yaml (D1), nada além
                self.slots = g.slots_do_no(self.no)
            self.restritos = g.restritos_do_no(self.no) if self.restritos is None else self.restritos
            self.grafo = g.grafo_planejador()
            self.contrato = g.contrato() if self.contrato is None else self.contrato
            self.tetos = g.tetos() if self.tetos is None else self.tetos
            self.ritmos = g.ritmos() if self.ritmos is None else self.ritmos
            self.terminais = g.terminais() if self.terminais is None else self.terminais
            self.dividas = g.dividas() if self.dividas is None else self.dividas
            self.nos_esperados = tuple(g.nos) if self.nos_esperados is None else self.nos_esperados
        self.tetos = dict(self.tetos or {})
        self.terminais = dict(self.terminais or {})
        self.dividas = dict(self.dividas or {})
        self.nos_esperados = tuple(self.nos_esperados or ())
        self.ritmos = set(self.ritmos or ())
        if self.isolamento == "auto":
            self.isolamento = "systemd" if systemd_disponivel() else "subprocesso"
        self.restritos = dict(self.restritos or {})
        self.con = fila.conectar(self.dsn, self.esquema)
        if self.ritmo is None:
            self.ritmo = self._motivo_ritmo
        v = schema.verificar(self.con, self.esquema)
        # 15/12/2026 (§96): faltava só o REGISTRO da fluxo_006 (o índice já existia, criado à mão) e VM-2, it-campo e
        # VM-1 ficaram em laço de reinício por até 2h20. Se só faltam migrações, aplica as que faltam (as registradas não
        # rodam de novo; trava com tempo-limite) e confere de novo; qualquer outra falta segue recusando o boot.
        if not v["ok"] and all(f.startswith("migração ") for f in v["faltando"]):
            log.warning("schema %s sem %s: aplicando as migrações que faltam", self.esquema, v["faltando"])
            schema.aplicar(self.con, self.esquema)
            v = schema.verificar(self.con, self.esquema)
        if not v["ok"]:
            raise RuntimeError(f"schema {self.esquema} incompleto: {v['faltando']}")
        self.aplicar_interruptores()
        self._con_lider = None
        self._lider = False
        self._ultimo_plano = 0.0
        self._contido_seguidas = 0
        self._folga_seguidas, self._extra, self._adaptado_em = 0, {}, 0.0   # adaptação das vagas (governador.adaptar)
        self._renovado_em = float("-inf")
        self._falta: tuple[frozenset, float] | None = None   # última reserva vazia: (vagas livres, quando)
        self._parar = False
        self._recarga_ate: float | None = None     # SIGUSR1: recarga suave (sem job novo; sai quando os filhos acabam)
        self.versao = self._versao()
        self._ultima_versao = time.monotonic()

    # ── utilidades ──
    @staticmethod
    def _versao() -> str | None:
        try:
            r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=RAIZ, capture_output=True, text=True,
                               timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout.strip() or None

    def _ocupados(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.filhos:
            for r in f.job.recursos:
                out[r] = out.get(r, 0) + 1
        return out

    def _env_filho(self) -> dict:
        env = dict(os.environ)
        env[ENV_DSN] = self.dsn
        env[fila.ENV_ESQUEMA] = self.esquema
        env["JFN_NO"] = self.no                  # o filho sabe em que nó roda (lateral/captura fora da VM-2, 26/11/2026)
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(RAIZ), env.get("PYTHONPATH", "")) if p)
        return env

    # ── liderança ──
    def _ceder_lideranca(self) -> bool:
        """14/12/2026: com a recarga pendente (árvore nova, filho longo segurando) o nó seguia LÍDER com o planejador
        velho em memória — o conserto do deploy por commit (dc706622) só valeu depois de reiniciar os 3 supervisores à
        mão. Código velho cede a liderança se outro nó vivo já roda o commit desta árvore; sem esse nó, segue liderando
        (planejador velho é melhor que nenhum)."""
        nova = getattr(self, "_versao_nova", None)
        if self._recarga_ate is None or not nova:
            return False
        return bool(self.con.execute(
            "SELECT EXISTS (SELECT 1 FROM nos WHERE no <> %s AND versao_codigo = %s "
            "AND heartbeat_em > now() - make_interval(secs => %s))",
            (self.no, nova, planejador.NO_SEM_HEARTBEAT_S)).fetchone()[0])

    def _liderar(self) -> bool:
        if self._ceder_lideranca():
            if self._con_lider is not None and not self._con_lider.closed:
                if self._lider:
                    log.info("código velho (%s): cedo a liderança a nó já em %s", self.versao, self._versao_nova)
                self._con_lider.close()                 # o lock é de sessão (e reentrante): fechar solta todas as voltas
            self._lider = False
            return False
        if self._con_lider is None or self._con_lider.closed:
            self._con_lider = fila.conectar(self.dsn, self.esquema)
            # o lock 42 vive enquanto o PG acha a sessão viva: supervisor morto atrás do NAT do WSL/Tailscale não
            # manda FIN e, com o keepalive padrão (7200 s + 9×75 s), ninguém planejou por 1,5 h (5/12/2026).
            # Keepalive curto só nesta sessão: par morto cai em ~2 min e outro nó assume.
            for k, v in KEEPALIVE_LIDER.items():
                self._con_lider.execute(f"SET {k} = {int(v)}")
        self._lider = planejador.tentar_lideranca(self._con_lider, self.chave_lideranca)
        if not self._lider:
            # keepalive não pega nó congelado com a rede de pé (13/12/2026: 8 h sem agenda): quem espera depõe o mudo
            pid = planejador.depor_lider_mudo(self._con_lider, self.chave_lideranca)
            if pid:
                log.warning("líder mudo deposto (pid %s): a liderança volta a ser disputada", pid)
        return self._lider

    # ── filhos ──
    def _lancar(self, job: Job, fase: str, pasta: Path | None = None, resultado: dict | None = None) -> None:
        pasta = pasta or Path(tempfile.mkdtemp(prefix=f"jfn-fluxo-{job.id}-"))
        entrada, saida = pasta / f"{fase}.entrada.json", pasta / f"{fase}.saida.json"
        entrada.write_text(json.dumps({"tipo": job.tipo, "chave": job.chave, "ficha": job.ficha, "no": self.no,
                                       "tentativa": job.tentativas, "correlation_id": job.correlation_id,
                                       "payload": job.payload, "resultado": resultado}, default=str),
                           encoding="utf-8")
        lim = LIMITE_CONFERIR if fase == "conferir" else limites_do_job(job.recursos, job.payload)
        unidade = f"jfn-job-{job.id}-{job.ficha}-{fase}" if self.isolamento == "systemd" else None
        cmd = montar_comando(fase, entrada, saida, lim, self.isolamento, unidade=unidade)
        mem = _bytes(lim[0])

        def _teto():                                     # só no ramo sem systemd: prlimit + nice
            resource.setrlimit(RLIMIT_FILHO, (mem * 2, mem * 2))         # folga para o mapa do Python
            os.nice(10)
        with open(pasta / f"{fase}.stderr", "wb") as err:
            proc = subprocess.Popen(cmd, cwd=RAIZ, env=self._env_filho(), stdout=subprocess.DEVNULL, stderr=err,
                                    start_new_session=True,
                                    preexec_fn=_teto if self.isolamento != "systemd" else None)
        self.filhos.append(Filho(job=job, fase=fase, proc=proc, pasta=pasta, inicio=time.monotonic(),
                                 tempo_max=lim[2] + 15, resultado=resultado, unidade=unidade))
        log.info("lançou %s %s (ficha %s, pid %s)", fase, job.chave, job.ficha, proc.pid)

    @staticmethod
    def _matar(f: Filho) -> None:
        try:
            os.killpg(f.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        matar_escopo(f.unidade)
        f.proc.wait(timeout=30)

    def _encerrar(self, f: Filho) -> None:
        matar_escopo(f.unidade)                          # o que sobrou no escopo depois do job é órfão
        self.filhos.remove(f)
        shutil.rmtree(f.pasta, ignore_errors=True)

    def _stderr(self, f: Filho) -> str:
        try:
            return causa_primeiro((f.pasta / f"{f.fase}.stderr").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return ""

    def _colher(self) -> dict:
        r = {"feito": 0, "falhou_efeito": 0, "volta_efeito": 0, "falhou": 0, "adiado": 0, "esperando_texto": 0,
             "recusado": 0}
        for f in list(self.filhos):
            rc = f.proc.poll()
            if rc is None:
                if time.monotonic() - f.inicio > f.tempo_max:
                    self._matar(f)
                    self._contar(r, fila.falhar(self.con, f.job.ficha, f"tempo estourado na fase {f.fase}",
                                                True, "timeout"), "falhou")
                    self._encerrar(f)
                continue
            dados = self._saida(f)
            if rc == 0 and dados is None:
                # S4: saída 0 sem o JSON (ou corrompido) não é "efeito vazio" — é falha do filho, transitória
                self._contar(r, fila.falhar(self.con, f.job.ficha, f"fase {f.fase} saiu 0 sem {f.fase}.saida.json "
                                            f"legível {self._stderr(f)}", True, "saida"), "falhou")
            elif rc == 0 and f.fase == "rodar":
                matar_escopo(f.unidade)                  # o rodar acabou: neto que ficou no escopo é órfão
                self.filhos.remove(f)                    # a mesma pasta segue para a conferência
                self._lancar(f.job, "conferir", f.pasta, dados)
                continue
            elif rc == 0:
                conf = dados.get("conferencia")
                ok = bool(dados.get("conferido"))
                efeito = dict((f.resultado or {}).get("efeito") or {})
                if conf is not None:
                    efeito["conferencia"] = conf
                res = Resultado(efeito=efeito, efeito_conferido=ok, eventos=(f.resultado or {}).get("eventos") or [])
                motivo = None if ok else ("efeito não conferido: " + json.dumps(conf, ensure_ascii=False, default=str)
                                          if conf is not None else "efeito não conferido (a conferência não disse por quê)")
                if not ok and isinstance(conf, dict) and conf.get("esperando_texto"):
                    # ESPERANDO TEXTO (29/11/2026, dono): o estágio não leu porque o documento ainda não tem texto
                    # (OCR a conferir, captura incompleta). Não é falha nem gasta tentativa: volta à fila daqui a
                    # JFN_E8_ESPERA_TEXTO_S (padrão 6 h) com o motivo; antes ia a falhou_efeito depois de 5 voltas.
                    from datetime import datetime, timedelta, timezone
                    espera = int(os.environ.get("JFN_E8_ESPERA_TEXTO_S", ESPERA_TEXTO_S))
                    self._contar(r, fila.adiar(self.con, f.job.ficha, "esperando texto: " + motivo,
                                               datetime.now(timezone.utc) + timedelta(seconds=espera)),
                                 "esperando_texto")
                elif not ok and isinstance(conf, dict) and conf.get("continua"):
                    # parcial COM progresso nesta posse (estágio por janela, ex. E3 em lotes de 40): continua já,
                    # sem gastar tentativa — 26/11/2026: processo grande ia à quarentena avançando a cada volta
                    from datetime import datetime, timedelta, timezone
                    self._contar(r, fila.adiar(self.con, f.job.ficha, "parcial com progresso: " + motivo,
                                               datetime.now(timezone.utc) + timedelta(seconds=fila.ADIADO_MIN_S)),
                                 "adiado")
                else:
                    estado = fila.concluir(self.con, f.job.ficha, res, motivo)
                    self._contar(r, estado, {"fila": "volta_efeito"}.get(estado or "", estado or "recusado"))
            elif rc == SAIDA_ADIADO:
                d = dados or {}
                self._contar(r, fila.adiar(self.con, f.job.ficha, d.get("adiado") or self._stderr(f),
                                           d.get("reabre_em"), d.get("no")), "adiado")
            elif rc == SAIDA_PERMANENTE:
                self._contar(r, fila.falhar(self.con, f.job.ficha, (dados or {}).get("erro") or self._stderr(f),
                                            False, "permanente"), "falhou")
            elif rc in SAIDAS_DE_SINAL and passou_do_teto(f.unidade):
                teto = LIMITE_CONFERIR[0] if f.fase == "conferir" else limites_do_job(f.job.recursos, f.job.payload)[0]
                if f.fase == "rodar":
                    fila.subir_teto_memoria(self.con, f.job.ficha, teto_seguinte(teto))
                self._contar(r, fila.falhar(self.con, f.job.ficha, f"sem memória: o job passou do próprio teto de {teto} "
                                            f"na fase {f.fase} {self._stderr(f)}", True, "memoria"), "falhou")
            else:
                self._contar(r, fila.falhar(self.con, f.job.ficha, f"rc={rc} {self._stderr(f)}", True,
                                            "conferencia" if f.fase == "conferir" else "erro"), "falhou")
            self._encerrar(f)
        return r

    @staticmethod
    def _saida(f: Filho) -> dict | None:
        """O JSON de saída do filho; None = ausente, ilegível ou não é objeto."""
        try:
            d = json.loads((f.pasta / f"{f.fase}.saida.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) else None

    @staticmethod
    def _contar(r: dict, estado: str | None, chave: str) -> None:
        r["recusado" if estado is None else chave] += 1

    def _renovar(self) -> int:
        perdidos = 0
        if not self.filhos or time.monotonic() - self._renovado_em < self.renovar_a_cada_s:
            return 0
        self._renovado_em = time.monotonic()
        fichas = {f.job.ficha for f in self.filhos}
        minhas = fila.heartbeats(self.con, fichas, self.prazo_s)
        if fora := fichas - minhas:
            voltaram = fila.retomar(self.con, self.no, fora, self.prazo_s)
            if voltaram:
                log.warning("posse vencida e retomada (ninguém pegou): %d de %d filho(s)", len(voltaram), len(fora))
            minhas |= voltaram
        for f in list(self.filhos):
            if f.job.ficha not in minhas:
                log.warning("lease perdido: %s (ficha %s) — filho morto", f.job.chave, f.job.ficha)
                self._matar(f)
                self._encerrar(f)
                perdidos += 1
        return perdidos

    def _pulso(self, fim: threading.Event) -> None:
        """Renova os prazos quando o LAÇO está preso, em conexão e linha próprias, e registra ONDE ele prendeu.
        23/12/2026, it-campo: o laço parou 108 s numa espera; só ele renovava o lease (120 s) e 31 jobs VIVOS foram
        mortos de uma vez, 13 deles perícias. Não mata nem encerra filho: isso segue só com o laço."""
        laco, avisado = threading.main_thread().ident, None
        passo = max(0.05, self.renovar_a_cada_s / 2)
        con = None
        while not fim.wait(passo):
            volta, parado = self._volta_em, time.monotonic() - self._volta_em
            if not self.filhos or parado < self.renovar_a_cada_s or parado > PULSO_MAX_S:
                continue
            try:
                if avisado != volta:
                    avisado = volta
                    quadro = sys._current_frames().get(laco)
                    log.warning("laço preso há %.0f s; o pulso renova os prazos. Onde: %s", parado,
                                " < ".join(f"{Path(q.filename).name}:{q.lineno} {q.name}" for q in
                                           reversed(traceback.extract_stack(quadro)[-8:])) if quadro else "?")
                if con is None or con.closed:
                    con = fila.conectar(self.dsn, self.esquema)
                fila.heartbeats(con, [f.job.ficha for f in list(self.filhos)], self.prazo_s)
            except Exception as e:          # noqa: BLE001 — o pulso não pode morrer: registra e tenta no próximo passo
                log.warning("pulso não renovou: %s: %s", type(e).__name__, str(e)[:200])
                if con is not None:
                    con.close()
                    con = None
        if con is not None:
            con.close()

    def _aplicar_acao(self, d: governador.Decisao) -> None:
        if d.acao in ("matar", "suspender") and self.filhos:
            rss = {id(f): _rss_grupo_kb(f.proc.pid) for f in self.filhos if not f.parado}
            alvo = max((f for f in self.filhos if not f.parado), key=lambda f: rss[id(f)], default=None)
            if alvo and d.acao == "matar" and not governador.vale_matar(rss[id(alvo)]):
                log.warning("governador: pressão de memória (%s) sem job que pese ≥ %d MB aqui — nada a matar "
                            "(maior: %s, %d MB)", d.motivos, governador.MATAR_MIN_KB // 1024, alvo.job.chave,
                            rss[id(alvo)] // 1024)
            elif alvo and d.acao == "matar":
                log.warning("governador: SIGKILL em %s (%s)", alvo.job.chave, d.motivos)
                self._matar(alvo)
                fila.adiar_morte(self.con, alvo.job.ficha, f"morto pelo governador: {d.motivos}")
                self._encerrar(alvo)
            elif d.acao == "suspender" and not any(f.parado for f in self.filhos):     # um suspenso por vez
                if (susp := alvo_da_suspensao(self.filhos, rss)) is not None:
                    log.warning("governador: SIGSTOP em %s (%s)", susp.job.chave, d.motivos)
                    os.killpg(susp.proc.pid, signal.SIGSTOP)
                    susp.parado = True
        elif d.estado == "folga":
            for f in self.filhos:
                if f.parado:
                    os.killpg(f.proc.pid, signal.SIGCONT)
                    f.parado = False

    # ── a volta ──
    def _registrar_no(self, m: governador.Medida, d: governador.Decisao) -> None:
        self.con.execute(
            "INSERT INTO nos(no, capacidades, slots, psi, versao_codigo, heartbeat_em) VALUES (%s, %s, %s, %s, %s, "
            "now()) ON CONFLICT (no) DO UPDATE SET capacidades = EXCLUDED.capacidades, slots = EXCLUDED.slots, "
            "psi = EXCLUDED.psi, versao_codigo = EXCLUDED.versao_codigo, heartbeat_em = now()",
            (self.no, json.dumps({"isolamento": self.isolamento, "lider": self._lider}),
             json.dumps({**vagas_do_no(self.slots), **fonte_coleta.capacidades(self.no)}),        # vagas + presença (o planejador lê)
             json.dumps({**m.como_dict(), "estado": d.estado, "motivos": d.motivos, "livres": d.livres,
                         "adaptado": self._extra}),                                  # vagas extras da adaptação
             self.versao))

    def aplicar_interruptores(self) -> dict | None:
        """Dono 4/12/2026 («crie interruptores pros nossos setups»): relê `interruptores` no PG a cada
        `interruptores.RELER_S` e põe o valor efetivo no ambiente deste processo — os filhos herdam (_env_filho).
        PG ilegível ⇒ vale o ambiente do boot (drop-in) e a origem diz que não leu. Publica em `metricas` o que aplicou
        quando muda (o `interruptor status` mostra por nó)."""
        if time.monotonic() - self._interruptores_lidos_em < interruptores.RELER_S:
            return None
        import psycopg
        self._interruptores_lidos_em = time.monotonic()
        efetivos = interruptores.aplicar(self.no, self._env_boot, con=self.con)
        # vagas do `claude` neste nó: o env vale para os filhos (claude_motor.vagas_claude lê o mesmo número)
        try:
            self.vagas_claude = max(1, int(os.environ.get("JFN_CLAUDE_VAGAS") or VAGAS_CLAUDE.get(self.no, 1)))
        except ValueError:
            self.vagas_claude = VAGAS_CLAUDE.get(self.no, 1)
        os.environ["JFN_CLAUDE_VAGAS"] = str(self.vagas_claude)
        efetivos["vagas_claude"]["valor"] = str(self.vagas_claude)
        if efetivos != self._interruptores_publicados:
            log.info("interruptores aplicados em %s: %s", self.no, efetivos)
            try:
                interruptores.publicar(self.con, self.no, efetivos)
                self._interruptores_publicados = efetivos
            except psycopg.Error as exc:             # publicar é registro; não derruba o laço
                log.warning("interruptores: não publiquei o que apliquei (%s)", type(exc).__name__)
        return efetivos

    def _motivo_ritmo(self, tarefa: str) -> str | None:
        """O ritmo publicado no PG (vale em qualquer nó; ausente/velho = porta fechada) E o guarda local da
        contingência (limite da conta, teto diário do motor — arquivos da VM-1). Qualquer um fechando, fecha."""
        from compliance_agent.fluxo import ritmo as ritmo_pg
        if tarefa == "pericia_integral" and os.environ.get("JFN_PERICIA_SO_API", "").strip():
            return None          # dono 17/12: perícia só pela API paga — o ritmo da ASSINATURA não é dela
        # 23/12/2026: uma ida ao PG por tarefa a CADA volta; no it-campo era a maior espera do laço (12 de 45 amostras), e
        # com ele parado nada se lança. A medição muda a cada 10 min; ordem de parar vale em até RITMO_VALE_S.
        cache = self.__dict__.setdefault("_ritmo_visto", {})
        visto = cache.get(tarefa)
        if visto is None or time.monotonic() - visto[0] >= RITMO_VALE_S:
            visto = cache[tarefa] = (time.monotonic(), ritmo_pg.motivo(self.con, tarefa) or motivo_ritmo(tarefa))
        return visto[1]

    def _bloqueio_da_reserva(self, bloqueados: list[str]) -> list[str]:
        """UM job da assinatura (payload com `ritmo`) por nó: o `claude_motor` roda um `claude` por vez na máquina
        (flock em data/claude_motor.lock, espera 90 s). Um 2º job de LLM no mesmo nó esperava a trava, desistia
        ("ocupado"), adiava e RELIA o texto ao voltar — passada r3 de 25/11: 36% de leitura repetida no E8/E11.
        Com um rodando aqui, todas as tarefas de ritmo ficam fora desta reserva (outro nó pode pegá-las)."""
        # 27/11/2026: N vagas por nó (VAGAS_CLAUDE) — o it-campo (24 fios) roda 4 leituras; as VMs de 2 vCPU, 1
        if sum(1 for f in self.filhos if (f.job.payload or {}).get("ritmo")) >= self.vagas_claude:
            return sorted(set(bloqueados) | set(self.ritmos))
        return bloqueados

    def recarregar_grafo_se_mudou(self, sincronizar: bool | None = None) -> dict | None:
        """Yaml mudado ⇒ relê grafo, contrato, tetos, ritmos, terminais, dívidas, slots e restritos SEM reiniciar (job
        longo segue vivo) e, no líder, ressincroniza `fluxo.agenda` (o payload leva `timeout_s`). Religação O9.0,
        26/11/2026: o yaml só era lido no boot e 8 tetos corrigidos nunca chegaram às rodadas agendadas. Yaml inválido
        ⇒ mantém o grafo anterior e devolve o erro (o portão do deploy já o recusa; aqui é defesa)."""
        if self._hash_grafo is None:
            return None
        h = _hash_yaml()
        if h == self._hash_grafo:
            return None
        try:
            g = grafo_mod.carregar()
        except Exception as exc:                     # noqa: BLE001 — qualquer yaml ruim: segue com o anterior
            log.error("yaml do fluxo mudou e é INVÁLIDO — sigo com o grafo anterior: %s", exc)
            self._hash_grafo = h
            return {"erro": f"{type(exc).__name__}: {str(exc)[:300]}"}
        self.slots, self.restritos = g.slots_do_no(self.no), dict(g.restritos_do_no(self.no) or {})
        self.grafo, self.contrato, self.tetos = g.grafo_planejador(), g.contrato(), dict(g.tetos() or {})
        self.ritmos, self.terminais = set(g.ritmos() or ()), dict(g.terminais() or {})
        self.dividas, self.nos_esperados = dict(g.dividas() or {}), tuple(g.nos or ())
        self._hash_grafo = h
        r: dict = {"recarregado": True}
        if self._lider if sincronizar is None else sincronizar:
            r["agenda"] = planejador.sincronizar_agenda(self.con, g.agenda_linhas() + g.agenda_nativa())
            r["fila_recontratada"] = planejador.reaplicar_contrato(self.con, g)   # contrato novo vale para quem espera
        log.info("yaml do fluxo recarregado a quente: %s", r)
        return r

    def tetos_efetivos(self) -> dict[str, int]:
        """Tetos de concorrência da reserva: o do yaml, limitado pelo ADAPTATIVO vigente onde houver (26/11/2026: os
        logins simultâneos no SEI são decididos pela medida — fluxo/teto_adaptativo.py). Relido a cada 60 s."""
        from compliance_agent.fluxo import teto_adaptativo as TA
        if time.monotonic() - self._teto_lido_em >= 60.0:
            self._teto_lido_em = time.monotonic()
            maximo = int(self.tetos.get(TA.ETIQUETA) or 0)
            if maximo:
                v = TA.vigente(self.con, maximo=maximo)
                self._teto_vivo = {TA.ETIQUETA: v} if v else {}
            else:
                self._teto_vivo = {}
        t = {**self.tetos, **{k: min(v, self.tetos.get(k, v)) for k, v in self._teto_vivo.items()}}
        # 9/12/2026: a fatia do E3 (sei_captura 3) foi pensada para o teto do SEI em 4–6; com o adaptativo preso em 2
        # as capturas (prioridade 45) ocupavam as 2 vagas sem parar e a árvore (E2) ficou 11 h sem rodar (11.446 na
        # fila). A fatia nunca passa de teto − 1: sobra sempre uma vaga do SEI para quem não é captura.
        ip = t.get(TA.ETIQUETA)
        if ip and "sei_captura" in t:
            t["sei_captura"] = min(t["sei_captura"], max(1, ip - 1))   # com 1 vaga não zera a captura
        return t

    def uma_volta(self) -> dict:
        self._volta_em = time.monotonic()
        r: dict = {"no": self.no}
        self.aplicar_interruptores()
        if time.monotonic() - self._ultimo_plano >= PLANEJAR_A_CADA_S:
            rec = self.recarregar_grafo_se_mudou()
            if rec:
                r["grafo"] = rec
        if cod := self.recarregar_se_codigo_mudou():
            r["codigo_novo"] = cod
        bloqueados = sorted(t for t in self.ritmos if self.ritmo(t))
        if time.monotonic() - self._ultimo_plano >= PLANEJAR_A_CADA_S and self._liderar():
            self._ultimo_plano = time.monotonic()
            r["planejador"] = planejador.ciclo(self.con, self.grafo, self.contrato, self.terminais,
                                               self.nos_esperados, self.dividas, bloqueados,
                                               saude_a_cada_s=self.saude_a_cada_s)
        r["leases_perdidos"] = self._renovar()          # antes de colher: quem terminou com a posse vencida seria recusado
        r["colhidos"] = self._colher()
        m = self.medir()
        ocupados = self._ocupados()
        vagas = vagas_do_no(self.slots)
        limitado = vagas != self.slots                     # nó com % de vagas (dono usando a máquina): nada de vaga extra
        if limitado:
            self._extra = {}
        d = governador.decidir(m, {r: n + self._extra.get(r, 0) for r, n in vagas.items()}, ocupados,
                               self._contido_seguidas)
        self._contido_seguidas = self._contido_seguidas + 1 if d.estado == "contido" else 0
        self._folga_seguidas = self._folga_seguidas + 1 if d.estado == "folga" else 0
        pode = not limitado and time.monotonic() - self._adaptado_em >= governador.ADAPTAR_A_CADA_S
        extra = governador.adaptar(self._extra, self.slots, ocupados, d.estado, self._folga_seguidas, pode)
        if any(extra.get(k, 0) > self._extra.get(k, 0) for k in extra):
            self._adaptado_em = time.monotonic()
        self._extra = extra
        self._aplicar_acao(d)
        self._registrar_no(m, d)
        livres, lancados = dict(d.livres), 0
        livres.update(fonte_coleta.capacidades(self.no))   # presença da fonte da coleta neste nó (26/11/2026)
        if bloqueados:
            r["ritmo_bloqueado"] = bloqueados
        while not self._parar and not self._drenando():
            if falta_recente(self._falta, livres, time.monotonic(), self.repetir_falta_s):
                break
            jobs = fila.reservar_lote(self.con, self.no, livres, self.prazo_s, tetos=self.tetos_efetivos(),
                                      ritmo_bloqueado=self._bloqueio_da_reserva(bloqueados), liberacao=True,
                                      restritos=self.restritos, fora=em_corrente(f.job.tipo for f in self.filhos))
            if not jobs:
                self._falta = (frozenset(k for k, n in livres.items() if n > 0), time.monotonic())
                break
            for job in jobs:
                if self._recarga_ate is not None and custa_horas(job):
                    # 23/12/2026: zelador e inventário do it-campo se revezavam e o nó ficou 1 h+ no código velho; quem já
                    # roda é esperado, rotina longa NOVA espera a troca (sem gastar tentativa)
                    fila.adiar(self.con, job.ficha, "recarga de código pendente neste nó")
                    continue
                for rec in job.recursos:
                    livres[rec] = livres.get(rec, 0) - 1
                self._lancar(job, "rodar")
                lancados += 1
        r.update(estado=d.estado, lancados=lancados, rodando=len(self.filhos))
        return r

    def drenar(self, limite_s: float = 300.0) -> dict:
        """Espera os filhos desta volta terminarem e serem concluídos (modo --uma-volta e testes)."""
        tot: dict[str, int] = {}
        fim = time.monotonic() + limite_s
        while self.filhos and time.monotonic() < fim:
            time.sleep(0.2)
            for k, v in self._colher().items():
                tot[k] = tot.get(k, 0) + v
            self._renovar()
        return tot

    def parar(self, *_):
        """SIGTERM: SÓ levanta a bandeira. O handler de sinal roda no meio do laço — talvez dentro de uma consulta na
        MESMA conexão (psycopg não é reentrante: o lock da conexão travaria o processo). Quem mata os filhos e
        devolve os jobs à fila é `encerrar_filhos`, chamado pelo laço ao sair (`rodar`)."""
        self._parar = True

    def recarregar_suave(self, *_):
        """SIGUSR1 (deploy, 4/12/2026): o `try-restart` matava job de horas no meio (zelador, folha) a cada push e ele
        recomeçava do zero. Agora: só levanta a bandeira; com filho LONGO rodando o nó segue normal (código antigo); sem
        ele, deixa de reservar, colhe os curtos e sai com 0 (teto `RECARGA_MAX_S`) — o systemd (Restart=always) sobe o
        supervisor já com o código novo."""
        if self._recarga_ate is None:
            self._recarga_ate = time.monotonic() + RECARGA_MAX_S

    def _drenando(self) -> bool:
        """Recarga pedida e nenhum filho longo rodando: não reserva mais (os curtos terminam e o nó sai)."""
        if self._recarga_ate is None:
            return False
        # 12/12/2026: só segura a recarga o filho longo que JÁ rodava quando ela foi pedida. Antes qualquer filho com
        # mais de LONGO_S segurava — no it-campo os confirmar_ocr (15–35 min, sempre algum no ar) se revezavam e o
        # supervisor ficou 2 h+ no código velho depois do SIGUSR1, sem aplicar interruptor novo (iria até o teto de 6 h).
        agora, pedido = time.monotonic(), self._recarga_ate - RECARGA_MAX_S
        return not any(custa_horas(f.job) or (f.inicio <= pedido and agora - f.inicio >= LONGO_S
                                              and not recomeca_sem_perda(f.job)) for f in self.filhos)

    def recarregar_se_codigo_mudou(self) -> dict | None:
        """13/12/2026: árvore num commit ≠ do código em memória ⇒ pede a recarga suave (SIGUSR1 sem sinal). O deploy do
        it-campo é `--sem-recarga` (o supervisor de lá não é unidade systemd) e o nó ficou 10 h no código velho com a
        árvore já nova — o ritmo é classificado aqui dentro e a perícia seguiu contida. Vale para todo nó."""
        if time.monotonic() - self._ultima_versao < VERSAO_A_CADA_S:
            return None
        self._ultima_versao = time.monotonic()
        atual = self._versao()
        if not atual or not self.versao or atual == self.versao:
            return None
        if self._recarga_ate is not None:
            # 15/12/2026: recarga já pendente (filho longo) e a árvore andou de novo — sem isto `_versao_nova` ficava no
            # 1º commit visto (7b662787), nenhum nó rodava mais ele, a VM-1 parou de ceder e retomou a liderança com o
            # planejador velho (trava de disco no critério antigo: E3 pausado com o it-campo a 71% livre).
            self._versao_nova = atual
            return None
        mudou = _mudou_entre(self.versao, atual)
        if mudou is not None and not _carregado_aqui(mudou):
            # 26/12/2026: o filho é processo novo e já roda a árvore nova; parar o nó custava ~30 min de 14 vagas por publicação
            log.info("código novo na árvore (%s → %s): nada que o supervisor carregue, sigo sem recarga", self.versao, atual)
            self.versao = atual
            return None
        log.info("código novo na árvore (%s → %s): recarga suave", self.versao, atual)
        self._versao_nova = atual
        self.recarregar_suave()
        return {"de": self.versao, "para": atual}

    def recarga_pronta(self) -> bool:
        """Sai quando não há filho, no teto, ou (15/12/2026, it-campo parado horas com 10 vagas livres) drenando e só
        restam filhos LONGOS que começaram DEPOIS do pedido: eles seguravam o nó sem reservar; voltam à fila
        (`encerrar_filhos`) e rodam no código novo. O longo de antes do pedido e o curto continuam sendo esperados.
        26/12/2026: as últimas perícias (até um quarto das vagas do Claude) também voltam à fila depois de LONGO_S: a
        parte lida fica em `laudo_fatias`, e uma só deixou o it-campo 28 min com 11 vagas vazias."""
        if self._recarga_ate is None:
            return False
        agora = time.monotonic()
        if not self.filhos or agora >= self._recarga_ate:
            return True
        pedido = self._recarga_ate - RECARGA_MAX_S
        pericias = [f for f in self.filhos if f.job.tipo == "periciar"]
        poucas = agora - pedido >= LONGO_S and len(pericias) <= max(1, (self.slots or {}).get("llm", 0) // 4)
        return self._drenando() and all(
            (poucas and f in pericias)
            or (f.inicio > pedido and agora - f.inicio >= LONGO_S and not gasta_cota(f.job))
            or (agora - pedido >= DRENO_S and recomeca_sem_perda(f.job)
                # a conferência leva segundos e fecha trabalho já feito: matá-la refaz o job inteiro
                and not (getattr(f, "fase", "") == "conferir" and agora - f.inicio < DRENO_S)) for f in self.filhos)

    def encerrar_filhos(self, motivo: str = "supervisor parado (SIGTERM)") -> int:
        """Mata os filhos vivos e devolve os jobs à fila já (sem esperar o lease vencer). Fora do handler de sinal."""
        n = 0
        for f in list(self.filhos):
            self._matar(f)
            fila.devolver_parada(self.con, f.job.ficha, motivo)
            self._encerrar(f)
            n += 1
        fila.devolver_do_no(self.con, self.no, motivo)
        return n

    def rodar(self) -> None:
        import psycopg
        signal.signal(signal.SIGTERM, self.parar)
        signal.signal(signal.SIGUSR1, self.recarregar_suave)
        if self.isolamento == "systemd" and not self.filhos and (orfaos := matar_escopos_orfaos()):
            log.warning("partida: %d escopo(s) de job do supervisor anterior mortos: %s", len(orfaos), orfaos)
        escuta = psycopg.connect(self.dsn, autocommit=True)
        escuta.execute("LISTEN jfn_jobs")
        fim = threading.Event()
        threading.Thread(target=self._pulso, args=(fim,), name="pulso", daemon=True).start()
        try:
            ultimo_info = 0.0
            while not self._parar:
                r = self.uma_volta()
                if volta_com_movimento(r) or time.monotonic() - ultimo_info >= LOG_VIDA_S:
                    log.info("%s", r)
                    ultimo_info = time.monotonic()
                else:
                    log.debug("%s", r)
                if self.recarga_pronta():
                    log.info("recarga suave: %d filho(s) ainda vivo(s) — saindo para o systemd subir o código novo",
                             len(self.filhos))
                    break
                espera = ESPERA_COM_FILHO_S if self.filhos else ESPERA_OCIOSA_S
                for _ in escuta.notifies(timeout=espera, stop_after=1):
                    pass
        finally:
            fim.set()
            escuta.close()
            self.encerrar_filhos()
            self.fechar()

    def fechar(self) -> None:
        for c in (self._con_lider, self.con):
            if c is not None and not c.closed:
                c.close()
