#!/usr/bin/env python3
"""Zelador semanal de armazenamento — UM roteiro, um PERFIL por máquina (vm1, vm2, itcampo).

Pedido do dono (21/11/2026): "detectores semanais na vm1, vm2, it campo pra liberar storage […] assim não ficamos
sem storage" · "automatize isso sem margem pra erro". Política e camadas: `docs/ARMAZENAMENTO.md`; porta de
nuvem e índice: `compliance_agent/armazenamento.py`.

O ciclo (sempre nesta ordem; QUALQUER falha numa etapa → `abortar`: nada é apagado e o dono é avisado):
  1. PRÉ-VOO     rclone responde em cada destino exigido; montagem ausente pula só o que mora nela; espaço p/ empacotar.
  2. RECUPERAÇÃO traz de volta uma amostra do que já está na nuvem e confere o hash (a cópia que não volta
                 não é cópia).
  3. CANDIDATOS  só nas RAÍZES do perfil (lista branca), com as travas de `pode_sair()`:
                 exclusão explícita · não-symlink · idade ≥ N dias · ninguém com o arquivo aberto (fuser) ·
                 nada de banco vivo (*.db/-wal/-shm/-journal) · nada de código nem worktree · nada listado
                 numa fila viva (ex.: OCR) · teto de GB e de arquivos por ciclo.
  4. ENVIO       cada unidade (arquivo ou pacote .tar de uma pasta) sobe a TODOS os destinos da política
                 (re-obtível: Drive; insubstituível: Drive + a 2ª que couber no grátis) e cada cópia é conferida.
  5. ÍNDICE      importa manifestos antigos, inventaria as nuvens, marca cópias sumidas/divergentes.
  6. LIBERAR     (só `--aplicar`, só sem abortar, só depois do ensaio limpo): por unidade, a trava
                 `liberado_para_apagar` (cópias exigidas conferidas NESTE ciclo); por arquivo, mesmo tamanho,
                 mesmo mtime e mesmo md5 do que subiu; linha no journal ANTES do unlink.
                 Depois, o regenerável (caches de pip/uv/npm, navegadores sem dono, temporários velhos).
                 E o worktree já incorporado ao main (`worktrees_incorporados`: sem alteração, só regenerável fora
                 do git, commits equivalentes no main, parado há 2 dias, sem processo dentro) — o resto fica e é relatado.
  7. EXPORTAR    o índice sobe às duas nuvens (`indice/<maquina>.db`).
  8. RELATÓRIO   ~/.zelador/relatorio-<ciclo>.json + aviso ao dono SÓ se houve ação, falha ou disco > 85%.

    python tools/zelador/zelador.py --perfil vm1 --ensaio          # obrigatório na 1ª vez de cada máquina
    python tools/zelador/zelador.py --perfil vm1 --aplicar [--teto-gb 40]
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

_AQUI = Path(__file__).resolve()
sys.path.insert(0, str(_AQUI.parent.parent.parent))
from compliance_agent import armazenamento as A  # noqa: E402
from compliance_agent import nuvens_para_hd2 as N2  # noqa: E402
from compliance_agent import pacote_disco as PD  # noqa: E402

HOME = Path.home()
ESTADO = HOME / ".zelador"

# ── exclusão explícita (testada em tests/test_zelador.py) ──────────────────────────────────────────────────
NOMES_PROIBIDOS = {"compliance.db", "compliance_analitico.db", "pcrj.db", "pcrj_benef.db", "receita_estab.db",
                   "territorio.db", "achados.db", "armazenamento_indice.db", "rclone.conf", "auth.json",
                   "authorized_keys", "id_rsa", "id_ed25519"}
PADROES_PROIBIDOS = [".env", ".env.*", "*.db", "*.db-wal", "*.db-shm", "*.db-journal", "*.sqlite", "*.sqlite3",
                     "*.sqlite-wal", "*.sqlite-shm", "*.py", "*.sh", "*.js", "*.ts", "*.ps1", "*.lock", "*.pid"]
PARTES_PROIBIDAS = {".git", ".venv", "venv", "node_modules", "site-packages", ".config", ".ssh", ".gnupg",
                    ".zelador", "worktrees", "JFN-test", "v69", ".hermes", "chrome-jfn", "navegador-claude",
                    "siafe_profile", "yt-login", ".pki"}
PREFIXOS_PROIBIDOS = [str(HOME / "JFN-test"), "/mnt/c/up/v69", "/mnt/c/up", str(HOME / ".config"),
                      str(HOME / ".ssh"), str(HOME / "JFN" / ".claude"), str(HOME / "JFN-worker" / ".git")]
# backup comprimido de banco É permitido (é para isso que existe): `*.db.gz`, `*.db.zst` não casam com `*.db`

logger = logging.getLogger("zelador")


@dataclass
class Raiz:
    """Uma raiz da lista branca. `modo`: 'arquivos' (cada arquivo é uma unidade) ou 'pastas' (cada subpasta
    imediata vira um pacote .tar). `original` reescreve o caminho lógico (ex.: cópias no it-campo)."""
    caminho: Path
    classe: str
    modo: str = "pastas"
    idade_dias: float = 7
    padrao: str = "*"                               # 'pastas': só os arquivos que casam entram no pacote
    parcial: bool = False                           # 'pastas': arquivo preso fica e o resto da pasta sai (cache vivo)
    original: object = None
    fila_viva: list = field(default_factory=list)   # arquivos com listas de relativos que não podem sair
    so_backup: bool = False                         # sobe e indexa, mas não apaga o local
    recursivo: bool = True                          # 'arquivos': False = só o 1º nível (as subpastas vão em pacote)
    subpastas: str = "*"                            # 'pastas': só as subpastas que casam (2/12: sei_cache tem estado vivo)
    relido: bool = False                            # texto que o motor relê (26/12/2026): processo com job na fila não sai, a
    #                                                 pressão de disco não encurta a idade e cada nome fica em `.no_frio`
    lote_mb: int = 0                                # 'pastas': junta subpastas pequenas num pacote de até N MB (0 = uma por pacote)


def _itcampo_original(p: Path) -> Path:
    """~/Desktop/it-campo/vm1/<rotulo>/<rel a /home/ubuntu> → /home/ubuntu/<rel> (o que mover-para-itcampo fez)."""
    base = HOME / "Desktop" / "it-campo" / "vm1"
    try:
        rel = p.relative_to(base)
    except ValueError:
        return p
    return HOME.joinpath(*rel.parts[1:]) if len(rel.parts) > 1 else p


@dataclass
class Perfil:
    nome: str
    raizes: list
    montagens: list = field(default_factory=list)
    teto_gb: float = 40.0
    teto_arquivos: int = 200_000
    caches_regeneraveis: list = field(default_factory=list)
    aviso_disco_pct: float = 85.0
    limpar_navegadores: bool = False               # só os perfis reais: nunca num teste (incidente 21/11)
    tmp_globs: list = field(default_factory=list)  # ex.: /tmp/pytest-of-* parado há > 2 dias; ver `__post_init__`
    horas_envio: float = 5.0                       # teto de tempo do envio; o que subiu até ali é liberado
    disco_alvo: str = "/"                          # o disco que o ciclo mede (it-campo: o C:, onde mora o vhdx do WSL)
    liberar_a_cada_gb: float = 0.0                 # > 0: exporta o índice e apaga o já conferido a cada N GB enviados
    limpar_tmp_da_porta: bool = False              # ~/.zelador/tmp parado há > 2 dias (perfis reais, nunca teste)
    cache_frio_dias: float = 0.0                   # > 0: a cópia que a porta trouxe do HD2/nuvem sai com esta idade
    cache_frio_gb: float = 0.0                     # > 0: acima disto as mais antigas saem antes da idade (nunca as de < 3 h)
    repos_git: list = field(default_factory=list)  # worktree já incorporado ao main sai sozinho (`worktrees_incorporados`)

    def __post_init__(self):
        # 21/12/2026: download da porta morto no meio (SIGKILL, queda) deixa a pasta de trabalho para sempre: 59 GB no
        # it-campo, o mesmo pacote de 780 MB dezenas de vezes, com o C: a 99,8%. Vale para toda máquina.
        if self.limpar_tmp_da_porta:
            self.tmp_globs = [*self.tmp_globs, str(HOME / ".zelador" / "tmp" / "*"),
                              # o PDF que a porta trouxe para um job (com os vizinhos do pacote): regenerável
                              str(HOME / ".cache" / "jfn-frio" / "home" / "*" / "*" / "data" / "sei_cache" / "integra_*")]


# 15/12/2026 (dono): VM-1, VM-2 e VM-3 abaixo de 60% de disco; o zelador leva o excedente ao HD2 (interruptor
# `destino_reobtivel` = hd2,gdrive). Ciclo que termina acima disto sem ter liberado nada sai rc 2 (falha visível).
LIMITE_VMS_PCT = 60.0
# 24/12/2026: a VM-2 passou o dia entre 85 e 98% com o ciclo «ok» de hora em hora: 13.284 PDFs «mexidos há menos de
# 2 dias» não podiam sair. Sob pressão o re-obtível parado há meio dia também vai (a porta traz de volta se pedirem).
PRESSAO_PCT = 80.0
IDADE_PRESSAO_DIAS = 0.5
CACHE_FRIO_PISO_DIAS = 3 / 24           # o job que pediu a cópia lê em minutos; antes disto ela não sai por tamanho
# 1º/01/2027: com 17 GB por hora de entrada, 3 h de piso mantinham 60 GB no cache e o C: foi a 98%. Quase cheio, vale a carência do `alivio_disco`
CACHE_FRIO_PISO_CHEIO_DIAS, QUASE_CHEIO_PCT = 4500 / 86400, 95.0
RECONFERIR_ATE = 3                      # reenviar o repetido custa ~3 leituras dele (origem, gravação, conferência)
RECONFERIR_PISO = 20_000_000            # pacote até aqui se relê num instante: sempre compensa não duplicar


def pressao(perfil: Perfil) -> float:
    """25/12/2026: a VM-2 oscilava entre 76% e 79%, acima do limite do dono (60%) e abaixo dos 80%: a regra de pressão
    nunca entrava e o ciclo saía «ok» sem candidato nenhum. A pressão começa no limite do perfil."""
    return min(PRESSAO_PCT, perfil.aviso_disco_pct)


def idade_minima(raiz: Raiz, disco: float, limite: float = PRESSAO_PCT) -> float:
    aperta = disco >= limite and A.CLASSES[raiz.classe] == "reobtivel" and not raiz.so_backup and not raiz.relido
    return min(raiz.idade_dias, IDADE_PRESSAO_DIAS) if aperta else raiz.idade_dias


def perfis() -> dict[str, Perfil]:
    J = HOME / "JFN"
    return {
        "vm1": Perfil(
            "vm1",
            raizes=[
                Raiz(J / "data" / "vm2_quarentena", "quarentena", idade_dias=2),
                Raiz(J / "data" / "vm2_entrega" / "_substituidos", "substituido", idade_dias=2),
                Raiz(J / "data" / "sei_arquivo" / "_substituido", "substituido", idade_dias=7),
                # 2/12/2026 (dono: «o fluxo todo tem que rodar, qualquer coisa tem as nuvens e o hd externo»): as
                # íntegras da VM-1 ficaram sem saída quando o sei_arquivo_frio virou E7 (que só cuida da VM-2) — disco a
                # 91% e o governador segurando todo cpu_pesado. Re-obtível: 1 cópia no Drive pela porta; quem precisa do
                # PDF acha por binario_onde → armazenamento.obter. O estado vivo de sei_cache (SIAFE, travas) fica.
                # 3/12/2026 (dono: «planeje bem… pra não ficar uma bagunça»): PDF SEI tem UM dono — o E7 `arquivar`
                # (vault/refatoracao/PLANO-STORAGE-20261203.md §3). Rota congelada até o E7 cobrir a VM-1 (passo 3).
                # Raiz(J / "data" / "sei_cache", "sei_pdf", idade_dias=7, subpastas="integra_*", lote_mb=300),
                # 15/12/2026 (dono: «vm1 vm2 e vm3 não podem ficar com mais de 60% de storage cheio, o zelador tem que
                # colocar abaixo e mandar pro hd2»): o E7 continua só na VM-2 e a VM-1 estava a 80% com 32 GB de PDF
                # SEI sem saída. Mesma regra que roda na VM-2 desde 12/12: só o PDF parado há 2 dias, em pacotes de até
                # 300 MB; manifesto, HTML e estado vivo ficam; quem precisa traz de volta pela porta (`obter`).
                Raiz(J / "data" / "sei_cache", "sei_pdf", idade_dias=2, subpastas="integra_*", padrao="*.pdf",
                     lote_mb=300, parcial=True),
                Raiz(J / "data" / "sei_cache", "sei_pdf", modo="arquivos", idade_dias=2, padrao="INTEGRA_*.pdf",
                     recursivo=False),
                Raiz(HOME / "Desktop" / "it-campo" / "vm1", "quarentena", idade_dias=0, original=_itcampo_original),
                # 5/12/2026 (dono: «imagens antigas de páginas… pode mandar pra lá [HD2]»): ~32 GB em 333 mil imagens.
                # As `fotos/` paradas há 7 dias (28,6 dos 31,9 GB), juntas em pacotes de até 300 MB (uma por pacote: ~20 s
                # de conexão + hash no HD por pasta, 3 mil pastas = 18 h); quem lê foto (`foto_medicao`, dossiê) recebe a
                # pasta inteira da porta num download só (`armazenamento.obter_pasta`) e soma com o que o disco tiver.
                Raiz(J / "data" / "sei_arquivo", "sei_foto", idade_dias=7, subpastas="*/fotos", lote_mb=300),
                Raiz(HOME / ".claude" / "projects", "sessao_claude", modo="arquivos", idade_dias=21,
                     padrao="*.jsonl"),
                Raiz(Path("/tmp/claude-1001/-home-ubuntu"), "trabalho", idade_dias=14),
                Raiz(HOME, "backup_db", modo="arquivos", idade_dias=30, padrao="*.db.gz"),
                # 1º nível um a um; cada subpasta num .tar (ciclo de 22/11: 354 JSON pequenos de
                # manifestos_20260723 subindo um a um levaram ~33 s cada no Drive e o ciclo não fechou em 2 h)
                Raiz(J / "data" / "backups", "backup_db", modo="arquivos", idade_dias=14, recursivo=False),
                Raiz(J / "data" / "backups", "backup_db", idade_dias=14),
            ],
            montagens=[HOME / "Desktop" / "it-campo"],
            # .cache/jfn-frio: o que `obter`/`obter_pasta` trouxeram da porta — a porta traz de novo quando pedir
            caches_regeneraveis=[".cache/pip", ".cache/uv", ".npm/_cacache", ".cache/go-build", ".cache/node-gyp",
                                 ".cache/jfn-frio"],
            limpar_navegadores=True, limpar_tmp_da_porta=True, tmp_globs=["/tmp/pytest-of-*"], liberar_a_cada_gb=5,
            aviso_disco_pct=LIMITE_VMS_PCT, repos_git=[J],
        ),
        "vm2": Perfil(
            "vm2",
            raizes=[
                Raiz(HOME / "arquivo_frio" / "vm2_quarentena", "quarentena", idade_dias=2),
                Raiz(HOME / "arquivo_frio" / "vm2_substituidos", "substituido", idade_dias=2),
                Raiz(HOME / "arquivo_frio" / "sei_arquivo_substituido", "substituido", idade_dias=2),
                Raiz(HOME / "arquivo_frio" / "sei_fotos", "sei_foto", idade_dias=7),
                # PDFs escaneados: insumo do OCR. Era só backup «até o OCR aprender a buscar pelo `obter()`» — 5/12/2026
                # (dono: «liberar bastante storage… jogar pro hd externo 2»): aprendeu. O E5 (`ocr.localizar_pdf`)
                # procura nas raízes, no pacote do HD, no `binario_onde` e por fim na porta (`armazenamento.obter`); a
                # `sei_ocr_gpu_fila` que só via o frio da VM-2 está desativada (O9.0). 27 dos 36 GB já têm cópia
                # conferida no HD e no HD2 (índice da VM-2): o ciclo reconfere sem reenviar e só então apaga.
                Raiz(HOME / "arquivo_frio" / "sei_pdfs", "sei_pdf", idade_dias=1),
                Raiz(HOME / "arquivo_frio" / "sei_cache", "sei_cache", idade_dias=1),
                # 12/12/2026 (dono: «manda pro hd2… já era pra ser automático»): o cache VIVO de captura não tinha
                # saída — 101 GB de PDF, 2/3 à espera do E4 (fila `texto` com 28 mil) e o disco a 100% (PG fora do ar).
                # O E4/E5 trazem o PDF de volta pela porta (`binario_onde.da_nuvem`) quando chegar a vez. Manifesto,
                # HTML e estado vivo ficam (`padrao`). Era um PDF por vez: MEDIDO no ciclo das 20h45 — 902 arquivos em
                # 3h16 (13 s cada, por sftp), 41.594 na fila = 150 h, e nada era apagado antes do fim. Agora cada
                # processo parado há 2 dias entra em pacotes de até 300 MB e o disco cai a cada 5 GB enviados.
                Raiz(HOME / "JFN-worker" / "data" / "sei_cache", "sei_pdf", idade_dias=2, subpastas="integra_*",
                     padrao="*.pdf", lote_mb=300, parcial=True),
                # 15/12/2026: 36 PDFs íntegros soltos na raiz do cache (7,4 GB, de novembro) não tinham rota
                Raiz(HOME / "JFN-worker" / "data" / "sei_cache", "sei_pdf", modo="arquivos", idade_dias=2,
                     padrao="INTEGRA_*.pdf", recursivo=False),
                # 26/12/2026 (dono: «mandar o que precisar pro hd2»): 41 GB de texto, sem rota. Processo inteiro parado há 7
                # dias e sem job na fila; volta sozinho por `texto.ler_lateral`. Lote pequeno: a volta de UM texto baixa o
                # pacote. `_dedup_imagem` (leituras por imagem, vivas) não casa com `[0-9]*`.
                # Desligada até os 4 nós terem o código da volta (`JFN_ZELADOR_TEXTO=1` no serviço do zelador): antes disso, nó
                # antigo leria «documento sem texto».
                *([Raiz(HOME / "JFN-worker" / "data" / "sei_texto", "sei_texto", idade_dias=7, subpastas="[0-9]*",
                        padrao="*.json", lote_mb=30, relido=True)] if os.environ.get("JFN_ZELADOR_TEXTO") == "1" else []),
            ],
            liberar_a_cada_gb=5, aviso_disco_pct=LIMITE_VMS_PCT,
            caches_regeneraveis=[".cache/pip", ".cache/uv", ".npm/_cacache", ".cache/jfn-frio"],
            limpar_navegadores=True, limpar_tmp_da_porta=True, tmp_globs=["/tmp/pytest-of-*"], repos_git=[HOME / "JFN-worker"],
        ),
        # 21/12/2026 (dono: «pode sim» ao Drive na VM-3): ela captura desde 18/12, chegou a 88% com 129 GB de PDF e só
        # limpava cache. Tem gdrive e hd2 no rclone (B2/R2/MEGA não: partilha 0 no grátis delas). Mesma rota da VM-2.
        "vm3": Perfil(
            "vm3",
            raizes=[
                Raiz(HOME / "JFN-worker" / "data" / "sei_cache", "sei_pdf", idade_dias=2, subpastas="integra_*",
                     padrao="*.pdf", lote_mb=300, parcial=True),
                Raiz(HOME / "JFN-worker" / "data" / "sei_cache", "sei_pdf", modo="arquivos", idade_dias=2,
                     padrao="INTEGRA_*.pdf", recursivo=False),
            ],
            teto_gb=60.0, liberar_a_cada_gb=5, aviso_disco_pct=LIMITE_VMS_PCT,
            caches_regeneraveis=[".cache/pip", ".cache/uv", ".npm/_cacache", ".cache/jfn-frio"],
            limpar_tmp_da_porta=True, tmp_globs=["/tmp/pytest-of-*"],
        ),
        "itcampo": Perfil(
            "itcampo",
            raizes=[
                # 2/12/2026 (dono: «tem que liberar storage no C:»; «o it-campo não deve ficar com esses arquivos do JFN, e
                # sim deve ir pro HD externo»): o C:\JFN-Arquivo sai pelo WINDOWS (deploy/itcampo/empacotar_para_hd.py,
                # pacotes de 1 GB conferidos por md5) — o /mnt/c do WSL travava o zelador em p9_client_rpc (estado D).
                # Aqui só o que é nativo do WSL. O re-obtível vai ao HD (JFN_DESTINO_REOBTIVEL=hd na rotina).
                # sessões de captura do itkava (paradas desde a parada de 24/11; 212 GB dentro do vhdx do WSL, no C:)
                Raiz(HOME / "JFN-sessoes", "sei_cache", idade_dias=7, subpastas="*/data/sei_cache/integra_*", lote_mb=500),
                Raiz(HOME / "JFN-sessoes", "sei_cache", idade_dias=7, subpastas="*/data/sei_arquivo/*", lote_mb=500),
                # 15/12/2026 (dono: «captura do it-campo sem espelho na vm2 … depois concentramos tudo no hd2»): a captura
                # passou a morar só aqui (e3_espelhar=0) e o cache não tinha rota para o HD2. 7 dias (não os 2 da VM-2):
                # o HD2 só é alcançável daqui — a VM-1/2/3 trazem o PDF do cache do it-campo (texto.trazer_captura), e a
                # fila do E4 leva ~2 dias; o E4/E5 daqui acham o que já foi pelo `binario_onde.da_nuvem`.
                # 21/12/2026: 7 → 2 dias. 328 GB de PDF no cache e o C: a 99,8%; hoje as quatro máquinas leem o HD2 pela
                # porta (rclone `hd2`), então ninguém depende mais da cópia quente daqui.
                Raiz(HOME / "JFN-worker" / "data" / "sei_cache", "sei_pdf", idade_dias=2, subpastas="integra_*",
                     padrao="*.pdf", lote_mb=300, parcial=True),
            ],
            # 22/12/2026 (dono: «deixar ele com o maximo de storage possivel para minhas questoes pessoais»): libera a cada
            # 5 GB (antes só no fim: ciclo interrompido não liberava nada) e leva até 200 GB por ciclo
            # 25/12/2026: 5 → 20. Cada marco sobe o índice de 2 GB a dois lugares: ~20 min parados para liberar 5 GB,
            # dentro dos 45 min de envio da rodada
            teto_gb=200.0, liberar_a_cada_gb=20,
            # 25/12/2026: entrada de ~140 GB por dia; só por idade o cache voltava a 143 GB entre um ciclo e outro
            caches_regeneraveis=[".cache/pip", ".cache/uv"], cache_frio_dias=1.0, cache_frio_gb=40.0,
            # 1.221 pastas de artefato de navegador órfãs nas sessões (15–24/11, ~100 GB)
            limpar_tmp_da_porta=True, tmp_globs=[str(HOME / "JFN-sessoes" / "*" / "tmp" / "playwright-artifacts-*"),
                       # PDFs que o OCR tirou dos .tar do HD (ocr._do_pacote): o original continua no pacote
                       str(HOME / "JFN-worker" / "data" / "hd_tar_extraido" / "integra_*")],
            disco_alvo="/mnt/c", repos_git=[HOME / "JFN-worker"],
        ),
    }


# ── travas ────────────────────────────────────────────────────────────────────────────────────────────────
def proibido(p: Path) -> str | None:
    s = str(p)
    if p.name in NOMES_PROIBIDOS:
        return "nome na lista de exclusão"
    if any(fnmatch.fnmatch(p.name, pad) for pad in PADROES_PROIBIDOS):
        return "tipo protegido (banco vivo/código/segredo)"
    if PARTES_PROIBIDAS & set(p.parts):
        return "pasta protegida"
    if any(s == pre or s.startswith(pre.rstrip("/") + "/") for pre in PREFIXOS_PROIBIDOS):
        return "prefixo protegido"
    return None


_ABERTOS: set[str] | None = None


def abertos_agora() -> set[str]:
    """Foto única de todo arquivo aberto (/proc/*/fd) — um `fuser` por arquivo levaria horas em 250 mil fotos."""
    s: set[str] = set()
    for fd in Path("/proc").glob("[0-9]*/fd/*"):
        try:
            s.add(os.readlink(fd))
        except OSError as exc:                    # processo terminou entre o glob e o readlink
            logger.debug("fd sumiu: %s (%s)", fd, exc)
    return s


def aberto(p: Path) -> bool:
    global _ABERTOS
    if _ABERTOS is None:
        _ABERTOS = abertos_agora()
    return str(p) in _ABERTOS or str(p.resolve()) in _ABERTOS


def renovar_abertos() -> None:
    global _ABERTOS
    _ABERTOS = abertos_agora()


def idade_dias(p: Path) -> float:
    st = p.lstat()
    return (time.time() - max(st.st_mtime, st.st_ctime)) / 86400


def pode_sair(p: Path, idade_min: float, fila: set[str] | None = None, rel: str | None = None,
              checar_aberto=aberto) -> str | None:
    """None = pode; senão o motivo. Fechada por padrão: qualquer erro ao medir = não sai."""
    try:
        motivo = proibido(p)
        if motivo:
            return motivo
        if p.is_symlink() or not p.is_file():
            return "não é arquivo regular"
        if idade_dias(p) < idade_min:
            return f"mexido há menos de {idade_min:g} dia(s)"
        if fila and rel and rel in fila:
            return "na fila viva"
        if checar_aberto(p):
            return "aberto por algum processo"
    except OSError as e:
        return f"erro ao medir: {e}"
    return None


# ── ciclo ─────────────────────────────────────────────────────────────────────────────────────────────────
class Abortar(RuntimeError):
    pass


@dataclass
class Ciclo:
    perfil: Perfil
    aplicar: bool
    rc: A.Rclone
    con: object
    teto_gb: float
    id: str = ""
    falhas: list = field(default_factory=list)
    acoes: list = field(default_factory=list)
    enviados: list = field(default_factory=list)      # (Unidade, raiz)
    candidatos: list = field(default_factory=list)
    recusados: dict = field(default_factory=dict)
    liberado_bytes: int = 0
    regenerado_bytes: int = 0
    nuvens_antes: dict = field(default_factory=dict)
    n_liberados: int = 0                              # quantos de `enviados` o `liberar` já tratou (marcos)
    alheios: list | None = None                       # índices das outras máquinas (abertos no 1º uso)
    reconferidas: dict = field(default_factory=dict)  # chave → a unidade já guardada conferiu neste ciclo
    repetidos: int = 0                                # arquivos cujo conteúdo já estava guardado: não subiram
    repetidos_bytes: int = 0
    defeituosos: list = field(default_factory=list)   # (caminho, defeito): PDF vazio, sem cabeçalho ou cortado

    def falhar(self, msg: str) -> None:
        self.falhas.append(msg)
        A.journal(self.con, "falha", self.perfil.nome, msg, self.id)


def vagas_exigidas(perfil: Perfil) -> set[tuple[str, ...]]:
    vagas = {v for r in perfil.raizes for v in A.POLITICA[A.CLASSES[r.classe]]}
    return vagas | set(A.POLITICA["insubstituivel"])            # o índice é exportado sempre


def prevoo(c: Ciclo) -> None:
    """Montagens + binário do rclone + POR NUVEM: acessível, uso real medido no remoto (about/size) e consumo
    do dia/mês contra os limites grátis da config. Vaga sem nenhum remoto utilizável = falha (aborta)."""
    for m in c.perfil.montagens:
        if not os.path.ismount(m):
            # 25/12/2026: it-campo desligado; UMA raiz mora lá, e a VM-1 deixava de limpar todas as outras
            c.perfil.raizes = [r for r in c.perfil.raizes if not r.caminho.is_relative_to(m)]
            c.acoes.append(f"montagem ausente: {m} — o que mora nela fica para depois")
            if not c.perfil.raizes:
                c.falhar(f"montagem ausente: {m}")
    ver = c.rc.versao()
    if not ver:
        c.falhar(f"rclone não responde: {c.rc.binario}")
    c.acoes.append(f"rclone {c.rc.binario} · {ver}")
    for vaga in sorted(vagas_exigidas(c.perfil)):
        uteis = []
        for d in vaga:
            if not c.rc.acessivel(A.DESTINOS[d]):
                c.acoes.append(f"pré-voo {d}: inacessível ou recusado")
                c.rc.desistidos.add(d)                # vaga com alternativas: o envio vai direto ao próximo da lista
                continue
            uteis.append(d)
        if not uteis:
            c.falhar(f"destino inacessível: {'|'.join(vaga)}")
    c.nuvens_antes = A.estado_nuvens(c.rc)
    for d, e in c.nuvens_antes.items():
        c.acoes.append(f"pré-voo {d}: usado {e['usado_gb']} GB · alvo {e['alvo_gb']} GB · hoje {e['hoje']}")
    # 12/12/2026: com < 5 GB livres o ciclo ABORTAVA aqui («só 0,1 GB livres para empacotar», 5 ciclos seguidos com
    # o disco da VM-2 a 99%) — quem libera o disco se recusava a rodar justamente com o disco cheio. O que não cabe
    # empacotar é recusado pacote a pacote no `coletar`; arquivo solto e cache regenerável saem sem espaço nenhum.
    livre = shutil.disk_usage(A._tmp_base()).free / 1e9
    if livre < 5:
        c.acoes.append(f"pré-voo: só {livre:.1f} GB livres para empacotar — pacote que não couber fica para depois")


def recuperacao(c: Ciclo) -> None:
    for r in A.testar_recuperacao(c.con, c.rc, amostra=2):
        if not r["ok"]:
            c.falhar(f"recuperação falhou em {r['destino']}: {r['chave']} — {r['detalhe']}")
        else:
            c.acoes.append(f"recuperação ok {r['destino']}: {r['chave']}")


def _ler_fila(arquivos: list) -> set[str] | None:
    s: set[str] = set()
    for f in arquivos:
        f = Path(f)
        if not f.exists() or (time.time() - f.stat().st_mtime) > 2 * 86400:
            return None                         # fila ausente ou velha (> 2 dias) = não sei o que está em uso
        s |= {ln.strip().lstrip("/") for ln in f.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()}
    return s


TIPOS_QUE_LEEM_TEXTO = ("texto", "ocr", "confirmar_ocr", "arquivar", "fatos", "periciar", "conferir")


def pastas_com_job() -> set[str] | None:
    """Pastas de texto dos processos com job que ainda vai lê-las. None = a fila não respondeu (nada de texto sai): sem
    abortar o ciclo, porque disco cheio derruba o PG e é aí que o PDF mais precisa sair."""
    try:
        import psycopg

        from compliance_agent.aplicacao.estagios import texto as T
        from compliance_agent.fluxo import fila
        con = fila.conectar()
        try:                    # `conferir` guarda o processo em `ref`
            ps = con.execute("SELECT DISTINCT coalesce(payload->>'processo', payload->>'ref') FROM jobs WHERE tipo = ANY(%s) "
                             "AND estado NOT IN ('feito', 'cancelado')", (list(TIPOS_QUE_LEEM_TEXTO),)).fetchall()
        finally:
            con.close()
    except (psycopg.Error, RuntimeError, OSError) as e:
        logger.warning("fila do motor sem resposta, nenhum texto sai: %s", e)
        return None
    return {T.caminho_lateral(p, "x", "0", "e4").parent.name for (p,) in ps if p}


def vivos(arquivos: list[Path]) -> list[Path]:
    """Os que ainda existem. 22/12/2026: o E7 (`arquivar`) apaga do mesmo cache o que acabou de guardar; UM arquivo que
    sumiu entre a lista e o pacote abortava o ciclo inteiro — em duas noites 145 e 60 GB prontos não saíram do C:."""
    return [f for f in arquivos if f.exists()]


def assinar_vivos(arquivos: list[Path], base: Path) -> tuple[list[Path], int, str]:
    """(vivos, bytes, assinatura) — se algum some DURANTE a conta, refaz só com os que ficaram."""
    while arquivos := vivos(arquivos):
        try:
            return arquivos, sum(f.stat().st_size for f in arquivos), A.assinatura_de(arquivos, base)
        except FileNotFoundError:
            continue
    return [], 0, ""


def coletar(c: Ciclo) -> None:
    teto = c.teto_gb * 1e9
    total = 0
    narq = 0
    disco = disco_pct(c.perfil.disco_alvo)
    for raiz in c.perfil.raizes:
        if not raiz.caminho.is_dir():
            continue
        idade = idade_minima(raiz, disco, pressao(c.perfil))
        fila = _ler_fila(raiz.fila_viva) if raiz.fila_viva else set()
        if fila is None:
            c.falhar(f"fila viva ilegível para {raiz.caminho} — sem ela não sei o que está em uso")
            continue
        grupos: list[tuple[Path, list[Path]]] = []
        if raiz.modo == "arquivos":
            raso = raiz.caminho == HOME or not raiz.recursivo
            for f in sorted(raiz.caminho.glob(raiz.padrao) if raso else raiz.caminho.rglob(raiz.padrao)):
                if raso and f.is_dir() and not f.is_symlink():
                    continue                    # subpasta: é de outra raiz (modo pastas), não unidade solta
                grupos.append((f, [f]))
        else:
            com_job = pastas_com_job() if raiz.relido else set()
            if com_job is None:
                c.recusados["fila do motor sem resposta (texto não sai)"] = 1
                continue
            for sub in sorted(p for p in raiz.caminho.glob(raiz.subpastas) if p.is_dir() and not p.is_symlink()):
                if sub.name in com_job:
                    c.recusados["processo com job na fila"] = c.recusados.get("processo com job na fila", 0) + 1
                    continue
                try:
                    grupos.append((sub, [f for f in sub.rglob(raiz.padrao) if f.is_file() or f.is_symlink()]))
                except OSError as exc:      # 2/12: ENOMEM do /mnt/c (9p) numa pasta matava o ciclo inteiro
                    k = f"pasta ilegível agora ({exc.__class__.__name__} {exc.errno})"
                    c.recusados[k] = c.recusados.get(k, 0) + 1
        i0 = len(c.candidatos)
        for alvo, arquivos in grupos:
            if not arquivos:
                continue
            bons, motivo_grupo = [], None
            for f in arquivos:
                rel = str(f.relative_to(raiz.caminho))
                m = pode_sair(f, idade, fila, rel)
                if m and raiz.parcial:      # pasta viva: o PDF novo ou aberto fica, os parados saem
                    c.recusados[m] = c.recusados.get(m, 0) + 1
                    continue
                if not m and f.suffix.lower() == ".pdf":
                    try:
                        defeito = A.pdf_defeito(f)
                    except OSError as exc:
                        defeito = f"ilegível ({exc.__class__.__name__})"
                    if defeito:             # 12/12: parcial ou corrompido segue a guarda (cópia fiel do que há no
                        c.defeituosos.append((str(f), defeito))     # disco), mas sai listado para a recaptura
                        if c.aplicar:
                            A.journal(c.con, "pdf_defeituoso", str(f), defeito, c.id)
                if m:
                    motivo_grupo = m
                    break
                bons.append(f)
            if not bons:
                continue
            if motivo_grupo:        # pasta é unidade: um arquivo preso segura a pasta inteira neste ciclo
                c.recusados[motivo_grupo] = c.recusados.get(motivo_grupo, 0) + 1
                continue
            base = alvo if raiz.modo != "arquivos" else alvo.parent
            bons, tam, ass = assinar_vivos(bons, base)
            if not bons:                        # o E7 arquivou e apagou enquanto a lista era montada
                continue
            if raiz.so_backup and A.ja_na_nuvem(c.con, ass):
                c.recusados["já na nuvem (só backup)"] = c.recusados.get("já na nuvem (só backup)", 0) + 1
                continue
            if raiz.modo != "arquivos" and tam > shutil.disk_usage(A._tmp_base()).free - 1e9:
                c.recusados["maior que o espaço para empacotar"] = c.recusados.get("maior que o espaço para empacotar", 0) + 1
                continue
            if total + tam > teto or narq + len(bons) > c.perfil.teto_arquivos:
                c.recusados["teto do ciclo"] = c.recusados.get("teto do ciclo", 0) + 1
                continue
            total += tam
            narq += len(bons)
            c.candidatos.append((raiz, alvo, bons, tam, ass))
        if raiz.lote_mb and raiz.modo != "arquivos":
            _agrupar(c, raiz, i0)


def _agrupar(c: Ciclo, raiz: Raiz, i0: int) -> None:
    """Junta as pastas candidatas desta raiz em pacotes de até `lote_mb` (2/12/2026: 641 pastas pequenas da VM-1 em 5 h —
    o custo do Drive é por objeto). O pacote tem a raiz como base: cada membro guarda o caminho original no índice."""
    itens, lote, tam_lote = c.candidatos[i0:], [], 0
    del c.candidatos[i0:]
    cabe = max(1e6, min(raiz.lote_mb * 1e6, shutil.disk_usage(A._tmp_base()).free - 1e9))   # disco apertado: lote menor

    def fechar():
        bons, tam, ass = assinar_vivos(lote[:], raiz.caminho)
        if bons:
            c.candidatos.append((raiz, raiz.caminho, bons, tam, ass))
    for _, _, bons, tam, _ in itens:
        if lote and tam_lote + tam > cabe:
            fechar()
            lote.clear()
            tam_lote = 0
        lote.extend(bons)
        tam_lote += tam
    fechar()


def enviar(c: Ciclo) -> None:
    tmp = Path(A._tmp_base()) / c.id
    t0 = time.time()
    pendente = 0
    for raiz, alvo, arquivos, tam, ass in c.candidatos:
        if c.falhas:
            return                              # primeira falha encerra o envio; nada será apagado
        if time.time() - t0 > c.perfil.horas_envio * 3600:
            c.acoes.append(f"teto de tempo do envio ({c.perfil.horas_envio:g} h): o resto fica para o próximo ciclo")
            return
        try:
            base = alvo if raiz.modo != "arquivos" else alvo.parent
            if len(vivos(arquivos)) != len(arquivos):
                n = len(arquivos)
                arquivos, tam, ass = assinar_vivos(arquivos, base)
                c.acoes.append(f"{n - len(arquivos)} arquivo(s) já arquivado(s) por outro estágio: fora do pacote")
                if not arquivos:
                    continue
            ja = A.unidade_do_indice(c.con, ass, arquivos, base, raiz.original)
            if ja is not None:                  # já subiu antes: só reconfere (neste ciclo) — sem reenviar
                res = A.reconferir_unidade(c.con, c.rc, ja, c.id)
                if A.vagas_satisfeitas(ja.natureza, A.copias_ok(res)):
                    c.enviados.append((ja, raiz))
                    c.acoes.append(f"já na nuvem, reconferido {ja.chave} → {sorted(res)}")
                    continue
            arquivos, adotado = _adotar_repetidos(c, raiz, arquivos)
            pendente += adotado
            if not arquivos:
                continue
            if adotado:
                ass = A.assinatura_de(arquivos, base)
            sufixo = ass[:12] if alvo == raiz.caminho else ""
            direto = None
            # texto que o motor relê vai pelo caminho comprimido, o único com a volta automática testada
            if raiz.modo != "arquivos" and not raiz.relido and os.environ.get("JFN_PACOTE_DIRETO") == "1":
                direto = PD.guardar_pasta(c.con, c.rc, alvo, arquivos, raiz.classe, c.id, raiz.original, sufixo, ass)
            if direto is not None:
                u, res = direto
            else:
                if raiz.modo == "arquivos":
                    orig = raiz.original(alvo) if raiz.original else alvo
                    u = A.unidade_arquivo(alvo, raiz.classe, original=orig)
                else:
                    u = A.unidade_pacote(alvo, arquivos, raiz.classe, tmp, c.id, original_de=raiz.original, sufixo=sufixo,
                                         gz=raiz.relido)
                u.assinatura = ass
                res = A.enviar_unidade(c.con, c.rc, u, c.id)
            if not A.vagas_satisfeitas(u.natureza, A.copias_ok(res)):
                c.falhar(f"cópia não conferida {u.chave}: {res}")
            else:
                c.enviados.append((u, raiz))
                c.acoes.append(f"guardado {u.chave} ({tam / 1e6:.1f} MB, {len(arquivos)} arq.) → {sorted(res)}")
                pendente += tam
        except FileNotFoundError as e:           # sumiu DURANTE o pacote: nada subiu; o resto vai no próximo ciclo
            if e.filename and Path(e.filename) in arquivos and not Path(e.filename).exists():
                c.acoes.append(f"pacote desfeito, {Path(e.filename).name} saiu no meio (próximo ciclo leva o resto): {alvo}")
            else:
                c.falhar(f"erro ao enviar {alvo}: {e}")
        except (OSError, A.ErroArmazenamento) as e:
            c.falhar(f"erro ao enviar {alvo}: {e}")
        finally:
            if raiz.modo != "arquivos":
                shutil.rmtree(tmp, ignore_errors=True)
        if c.perfil.liberar_a_cada_gb and pendente >= c.perfil.liberar_a_cada_gb * 1e9 and not c.falhas:
            pendente = 0
            marco(c)


def _adotar_repetidos(c: Ciclo, raiz: Raiz, arquivos: list[Path]) -> tuple[list[Path], int]:
    """Tira do envio os arquivos cujo CONTEÚDO já está guardado (por esta máquina ou outra) e cuja cópia conferiu
    neste ciclo: o índice local passa a apontar para a unidade que já existe e o arquivo é liberado como os demais.
    Devolve (o que ainda precisa subir, bytes adotados). Só re-obtível; cópia que não confere agora ⇒ sobe a daqui."""
    nat = A.CLASSES[raiz.classe]
    if nat != "reobtivel" or raiz.so_backup or raiz.relido:     # texto do processo fica num pacote só: a volta é um download
        return arquivos, 0
    if c.alheios is None:
        c.alheios = A.indices_alheios()
    novos, adotado = [], 0
    achados, peso = [], {}
    for f in arquivos:
        st = f.stat()
        md5 = A.hashes(f)[0]
        achado = A.conteudo_guardado(c.con, md5, st.st_size, nat, c.alheios)
        if achado is None:
            novos.append(f)
            continue
        achados.append((f, st, md5, achado))
        chave = achado["unidade"]["chave"]
        peso[chave] = peso.get(chave, 0) + st.st_size
    for f, st, md5, achado in achados:
        chave = achado["unidade"]["chave"]
        # 25/12/2026 (it-campo): 17 pacotes (2,9 GB) relidos no HD2 para não reenviar 22 arquivos (10 MB). Reconferir lê o
        # pacote inteiro: só compensa quando o que se repete pesa nele.
        if chave not in c.reconferidas and int(achado["unidade"]["bytes"] or 0) > max(RECONFERIR_PISO, RECONFERIR_ATE * peso[chave]):
            novos.append(f)
            continue
        m = A.Membro(f, raiz.original(f) if raiz.original else f, achado["nome"], st.st_size, md5, st.st_mtime)
        u = A.adotar(c.con, achado, m)
        if chave not in c.reconferidas:
            c.reconferidas[chave] = A.vagas_satisfeitas(nat, A.copias_ok(A.reconferir_unidade(c.con, c.rc, u, c.id)))
        if not c.reconferidas[chave]:
            A.desadotar(c.con, chave, m)
            novos.append(f)
            continue
        c.enviados.append((u, raiz))
        c.repetidos += 1
        c.repetidos_bytes += st.st_size
        adotado += st.st_size
    if adotado:
        c.acoes.append(f"conteúdo já guardado, não subiu de novo: {len(arquivos) - len(novos)} arq. "
                       f"({adotado / 1e6:.1f} MB) de {arquivos[0].parent}")
    return novos, adotado


def marco(c: Ciclo) -> None:
    """Libera o que já subiu e foi conferido, sem esperar o fim do envio: o índice vai a 2 provedores ANTES de apagar,
    como no fim do ciclo. Ciclo que cai depois não perde o que já liberou."""
    exp = A.exportar_indice(c.con, c.rc)
    if not A.indice_exportado(exp):
        c.falhar(f"índice não exportado antes de liberar: {exp}")
        return
    renovar_abertos()
    liberar(c)
    c.acoes.append(f"marco: {c.liberado_bytes / 1e9:.1f} GB liberados até aqui · disco {disco_pct(c.perfil.disco_alvo):.0f}%")


def apagar_relido(m) -> bool:
    """Texto pode ser REGRAVADO no mesmo nome por outro nó entre a conferência e o `unlink`: sai do nome primeiro, confere o
    que saiu e só então apaga; se era versão nova, volta. O nome vai a `.no_frio` antes, para quem o procurar no meio."""
    from compliance_agent.aplicacao.estagios import texto as T
    T.anotar_no_frio(m.caminho.parent, [m.caminho.name])
    saindo = m.caminho.with_name(m.caminho.name + ".saindo")
    os.replace(m.caminho, saindo)
    if A.hashes(saindo)[0] != m.md5:
        if m.caminho.exists():                  # já há outra ainda mais nova no lugar
            saindo.unlink()
        else:
            os.replace(saindo, m.caminho)
        return False
    saindo.unlink()
    return True


def liberar(c: Ciclo) -> None:
    pendentes, c.n_liberados = c.enviados[c.n_liberados:], len(c.enviados)
    com_job = pastas_com_job() if any(r.relido for _, r in pendentes) else set()     # o envio leva horas: a fila andou
    for u, raiz in pendentes:
        if raiz.so_backup:
            continue
        if raiz.relido and com_job is None:
            c.acoes.append(f"fila do motor sem resposta, textos ficam: {u.chave}")
            continue
        if not A.liberado_para_apagar(c.con, u.chave, c.id):
            c.falhar(f"trava: {u.chave} sem as cópias exigidas conferidas neste ciclo")
            return
        for m in u.membros:
            if raiz.relido and m.caminho.relative_to(raiz.caminho).parts[0] in com_job:
                c.acoes.append(f"ganhou job na fila, fica: {m.caminho}")
                continue
            try:
                st = m.caminho.stat()
                if st.st_size != m.bytes or st.st_mtime != m.mtime or A.hashes(m.caminho)[0] != m.md5:
                    c.acoes.append(f"mudou desde o envio, fica: {m.caminho}")
                    continue
                if aberto(m.caminho):
                    c.acoes.append(f"aberto agora, fica: {m.caminho}")
                    continue
                A.journal(c.con, "apagar_local", str(m.caminho), u.chave, c.id)
                if raiz.relido:
                    if not apagar_relido(m):
                        c.acoes.append(f"regravado durante a saída, fica: {m.caminho}")
                        continue
                else:
                    m.caminho.unlink()
                c.con.execute("UPDATE membros SET local_apagado_em=? WHERE chave=? AND caminho=?",
                              (A.agora(), u.chave, str(m.original)))
                c.con.commit()
                c.liberado_bytes += m.bytes
            except OSError as e:
                c.acoes.append(f"não apagado {m.caminho}: {e}")
        if u.tipo == "pacote":                    # pastas que ficaram vazias (só dentro da raiz)
            for d in sorted({p for m in u.membros for p in m.caminho.parents}, key=lambda d: -len(d.parts)):
                if raiz.caminho in d.parents:
                    try:
                        d.rmdir()
                    except OSError as exc:        # diretório não vazio: fica
                        logger.debug("não removi %s: %s", d, exc)


def _du(p: Path) -> int:
    try:
        r = subprocess.run(["du", "-sb", str(p)], capture_output=True, text=True, timeout=600)
        return int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout else 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def navegadores_sem_dono() -> list[Path]:
    """Revisões em ~/.cache/ms-playwright que NENHUM playwright instalado (browsers.json) referencia e que não
    estão em execução. Reinstaláveis com `playwright install`."""
    base = HOME / ".cache" / "ms-playwright"
    if not base.is_dir():
        return []
    usadas: set[str] = set()
    sp = "lib/python3*/site-packages/playwright/driver/package/browsers.json"
    achados = [*HOME.glob(f"*/.venv/{sp}"), *HOME.glob(f"*/*/.venv/{sp}"), *HOME.glob(f"*/*-env/{sp}"),
               *HOME.glob(f"*/*venv*/{sp}"), *HOME.glob(f".local/share/*/*/{sp}"), *HOME.glob(f".local/{sp[4:]}")]
    for bj in achados:
        try:
            for b in json.loads(bj.read_text())["browsers"]:
                usadas.add(f"{b['name'].replace('-', '_')}-{b['revision']}")
        except (OSError, ValueError, KeyError):
            return []                          # um browsers.json ilegível = não sei quem usa = não apaga nada
    nm = "node_modules/playwright-core/browsers.json"
    for pj in [*HOME.glob(f"*/{nm}"), *HOME.glob(f"*/*/{nm}"), *HOME.glob(f".npm-global/lib/node_modules/*/{nm}"),
               *HOME.glob(f".npm-global/lib/{nm}"), *HOME.glob(f".npm/_npx/*/{nm}")]:
        try:
            for b in json.loads(pj.read_text())["browsers"]:
                usadas.add(f"{b['name'].replace('-', '_')}-{b['revision']}")
        except (OSError, ValueError, KeyError):
            return []
    try:
        ps = subprocess.run(["/bin/ps", "-eo", "args"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for d in base.iterdir():
        if not d.is_dir() or d.name in (".links", "b") or d.name.startswith("ffmpeg"):
            continue
        if d.name in usadas or str(d) in ps:
            continue
        out.append(d)
    return out


def cache_do_frio(c: Ciclo, executar: bool) -> None:
    """Por arquivo, não a pasta inteira: há sempre job lendo dela. 24/12/2026: 205 GB de cópias do HD2 no C: do dono,
    ~140 GB por dia, e só `sei_cache/integra_*` tinha regra (`conteudo/` e os demais nunca saíam)."""
    base, dias = A.cache_frio(), c.perfil.cache_frio_dias
    if not dias or not base.is_dir():
        return
    if disco_pct(c.perfil.disco_alvo) >= pressao(c.perfil):
        dias = min(dias, IDADE_PRESSAO_DIAS)
    cheio = disco_pct(c.perfil.disco_alvo) >= QUASE_CHEIO_PCT
    piso = CACHE_FRIO_PISO_CHEIO_DIAS if cheio else CACHE_FRIO_PISO_DIAS
    renovar_abertos()
    n = total = 0
    ficam: list[tuple[float, int, Path]] = []

    def tirar(p: Path, tam: int) -> None:
        nonlocal n, total
        try:
            if executar:
                p.unlink()
        except FileNotFoundError:                 # o job que a trouxe já a tirou
            return
        n, total = n + 1, total + tam
    for pasta, _, nomes in os.walk(base):
        for nome in nomes:
            p = Path(pasta, nome)
            try:
                if p.is_symlink():
                    continue
                idade, tam = idade_dias(p), p.stat().st_size
            except FileNotFoundError:
                continue
            if idade > dias and not aberto(p):
                tirar(p, tam)
            else:
                ficam.append((idade, tam, p))
    sobra = sum(t for _, t, _ in ficam) - c.perfil.cache_frio_gb * (0.25 if cheio else 1) * 1e9 if c.perfil.cache_frio_gb else 0
    for idade, tam, p in sorted(ficam, key=lambda x: -x[0]):
        if sobra <= 0 or idade <= piso:
            break
        if not aberto(p):
            tirar(p, tam)
            sobra -= tam
    if n:
        c.acoes.append(f"{'apagadas' if executar else 'apagaria'} {n} cópias do frio em {base} ({total / 1e9:.2f} GB)")
        if executar:
            A.journal(c.con, "apagar_regeneravel", str(base), f"{n} cópias com mais de {dias:g} dia(s)", c.id)
            c.regenerado_bytes += total


def regeneraveis(c: Ciclo, executar: bool) -> None:
    """Só o que se refaz sozinho: caches de gerenciador de pacote, navegador sem dono, /tmp de sessões velhas."""
    for rel in c.perfil.caches_regeneraveis:
        d = HOME / rel
        if d.is_dir():
            n = _du(d)
            c.acoes.append(f"{'apagado' if executar else 'apagaria'} cache {d} ({n / 1e9:.2f} GB)")
            if executar:
                A.journal(c.con, "apagar_regeneravel", str(d), "", c.id)
                shutil.rmtree(d, ignore_errors=True)
                c.regenerado_bytes += n
    for d in (navegadores_sem_dono() if c.perfil.limpar_navegadores else []):
        n = _du(d)
        c.acoes.append(f"{'apagado' if executar else 'apagaria'} navegador sem dono {d.name} ({n / 1e9:.2f} GB)")
        if executar:
            A.journal(c.con, "apagar_regeneravel", str(d), "playwright install refaz", c.id)
            shutil.rmtree(d, ignore_errors=True)
            c.regenerado_bytes += n
    import glob as _glob
    for d in (Path(x) for g in c.perfil.tmp_globs for x in _glob.glob(g)):
        if d.is_dir() and idade_dias(d) > 2 and not aberto_algo_dentro(d):
            n = _du(d)
            c.acoes.append(f"{'apagado' if executar else 'apagaria'} {d} ({n / 1e9:.2f} GB)")
            if executar:
                shutil.rmtree(d, ignore_errors=True)
                c.regenerado_bytes += n


# 16/12/2026 (dono: «há vários lixos… todo o sistema tem que ser automatizado. 100%»): 3 worktrees de 4 e 13/12 (724 MB)
# ficaram na VM-1 com todos os commits já no main — tirados à mão. Sai sozinho só com TODAS as provas; o que falha numa
# delas fica e aparece no relatório com o motivo (ex.: `~/abx` da VM-2, com rascunho não commitado).
WT_REGENERAVEL = (".venv", "node_modules", "__pycache__", ".pytest_cache")
WT_IDADE_DIAS = 2.0


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=300)


def _cwd_dentro(d: Path) -> bool:
    pre = str(d.resolve()).rstrip("/") + "/"
    for p in Path("/proc").glob("[0-9]*/cwd"):
        try:
            if (str(p.resolve()).rstrip("/") + "/").startswith(pre):
                return True
        except OSError:
            continue
    return False


def worktrees_incorporados(repo: Path, base: str = "main") -> list[tuple[Path, str | None, str | None]]:
    """(pasta, ramo, motivo para FICAR | None = pode sair) de cada worktree secundário do `repo`."""
    r = _git(repo, "worktree", "list", "--porcelain")
    if r.returncode != 0:
        return []
    out, cur = [], {}
    for ln in r.stdout.splitlines() + [""]:
        if ln:
            k, _, v = ln.partition(" ")
            cur[k] = v
            continue
        if cur.get("worktree"):
            out.append(cur)
        cur = {}
    res = []
    principal = Path(out[0]["worktree"]).resolve() if out else None
    for w in out[1:]:
        d, ramo = Path(w["worktree"]), (w.get("branch") or "").removeprefix("refs/heads/") or None
        if "locked" in w:
            res.append((d, ramo, "trancado (git worktree lock)"))
            continue
        if not d.is_dir():
            res.append((d, ramo, "pasta sumiu (git worktree prune resolve)"))
            continue
        if str(d).startswith("/tmp/claude-") or d.resolve() == principal:
            res.append((d, ramo, "scratchpad de sessão do Claude"))
            continue
        st = _git(d, "status", "--porcelain", "--untracked-files=normal")
        if st.returncode != 0:
            res.append((d, ramo, "git status falhou"))
            continue
        linhas = [x for x in st.stdout.splitlines() if x.strip()]
        rastreado = [x for x in linhas if not x.startswith("??")]
        alheio = [x[3:].rstrip("/") for x in linhas if x.startswith("??")
                  and x[3:].rstrip("/").split("/")[0] not in WT_REGENERAVEL]
        if rastreado:
            res.append((d, ramo, f"{len(rastreado)} alteração(ões) não commitada(s)"))
            continue
        if alheio:
            res.append((d, ramo, f"arquivo fora do git que não é regenerável: {', '.join(alheio[:3])}"))
            continue
        ch = _git(repo, "cherry", base, w.get("HEAD", "HEAD"))
        if ch.returncode != 0 or any(x.startswith("+") for x in ch.stdout.splitlines()):
            res.append((d, ramo, "commit que não está no main"))
            continue
        idade = (time.time() - max(float(_git(d, "log", "-1", "--format=%ct").stdout.strip() or 0),
                                   d.stat().st_mtime)) / 86400
        if idade < WT_IDADE_DIAS:
            res.append((d, ramo, f"mexido há {idade:.1f} d (< {WT_IDADE_DIAS:.0f})"))
            continue
        if _cwd_dentro(d):
            res.append((d, ramo, "processo vivo dentro"))
            continue
        res.append((d, ramo, None))
    return res


def limpar_worktrees(c: Ciclo, executar: bool) -> None:
    for repo in c.perfil.repos_git:
        if not (Path(repo) / ".git").exists():
            continue
        for d, ramo, fica in worktrees_incorporados(Path(repo)):
            if fica:
                if "scratchpad" not in fica:
                    c.acoes.append(f"worktree fica: {d} — {fica}")
                continue
            n = _du(d)
            c.acoes.append(f"{'apagado' if executar else 'apagaria'} worktree já no main {d} ({n / 1e9:.2f} GB)")
            if executar:
                A.journal(c.con, "apagar_worktree", str(d), f"ramo {ramo or '-'}; commits equivalentes no main", c.id)
                if _git(Path(repo), "worktree", "remove", "--force", str(d)).returncode == 0:
                    c.regenerado_bytes += n
                    if ramo and ramo != "main":
                        _git(Path(repo), "branch", "-D", ramo)


def aberto_algo_dentro(d: Path) -> bool:
    pre = str(d).rstrip("/") + "/"
    return any(x.startswith(pre) for x in abertos_agora())


def folga_do_vhdx(usado: int | None = None, base: Path = Path("/mnt/c/Users")) -> dict | None:
    """Quanto o arquivo de disco do WSL ocupa no C: além do que há dentro dele: o que o zelador apaga o WSL reaproveita, mas
    não volta ao C: (25/12/2026: 97,2% por 7 ciclos seguidos). NÃO é o que a compactação devolve: ela só solta bloco de
    32 MB inteiro livre — em 22/12, 16,4 e 16,0 GiB por vez. Devolver tudo exige recriar o WSL."""
    try:
        discos = [d.stat().st_size for d in base.glob("*/AppData/Local/wsl/*/ext4.vhdx")]
    except OSError:
        return None
    if not discos:
        return None
    usado = shutil.disk_usage("/").used if usado is None else usado
    return {"vhdx_gb": round(max(discos) / 1e9, 1), "usado_dentro_gb": round(usado / 1e9, 1),
            "folga_dentro_gb": round((max(discos) - usado) / 1e9, 1)}


def disco_pct(alvo: str = "/") -> float:
    t, u, _ = shutil.disk_usage(alvo)
    return u * 100 / t


def _enviar_telegram(texto: str) -> dict:
    try:
        from compliance_agent.siafe_coord import enviar_ao_dono
        return enviar_ao_dono(texto)
    except ImportError as exc:
        logger.debug("siafe_coord indisponível (%s) — tentando o envio direto", exc)
    import urllib.parse
    import urllib.request
    from compliance_agent.siafe_coord import CHAT_ID, _token   # cópias antigas do repo (VM-2) não têm enviar_ao_dono
    tok = _token()
    if not tok:
        return {"ok": False}
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": texto}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data),
                                timeout=15) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def avisar(texto: str) -> bool:
    """Entrega conferida por `message_id` (o "ok" do Telegram já mentiu nesta casa). Sem entrega → fica em
    ~/.zelador/aviso-pendente.txt e o zelador da VM-1 (`--vigiar`) repassa pelo índice exportado.
    Dono, 22/11: "não quero o Yoda falando mais sem que eu peça" → passa pelo silêncio da casa
    (`data/telegram_silenciado.jsonl`); só sai com JFN_TELEGRAM_PEDIDO=1. Silenciado conta como tratado."""
    try:
        from compliance_agent.notifications import silencio
        if silencio.silenciar(texto, origem="zelador"):
            return True
    except ImportError as exc:                     # sem o módulo do silêncio, não fala: registra e para aqui
        logger.warning("silêncio indisponível (%s) — aviso NÃO enviado", exc)
        ESTADO.mkdir(parents=True, exist_ok=True)
        with open(ESTADO / "aviso-silenciado.txt", "a", encoding="utf-8") as f:
            f.write(f"{A.agora()}\n{texto}\n\n")
        return True
    try:
        r = _enviar_telegram(texto[:3900])
        if ((r or {}).get("result") or {}).get("message_id"):
            return True
    except (ImportError, OSError, ValueError) as exc:
        logger.warning("aviso ao dono NÃO entregue: %s", exc)
    ESTADO.mkdir(parents=True, exist_ok=True)
    with open(ESTADO / "aviso-pendente.txt", "a", encoding="utf-8") as f:
        f.write(f"{A.agora()}\n{texto}\n\n")
    return False


def vigiar_outros(avisar_fn=avisar, dias_max: float = 38.5) -> list[str]:  # 38,5 d: ciclo mensal (dono 22/11/2026)
    """VM-1, diário: lê os índices das outras máquinas (sincronizados da nuvem) e avisa ciclo abortado, disco
    acima de 85% ou zelador que parou de rodar — o silêncio de um zelador também é falha."""
    est = ESTADO / "vigiados.json"
    try:
        vistos = set(json.loads(est.read_text()))
    except (OSError, ValueError):
        vistos = set()
    msgs = []
    for db in sorted(A.dir_indices_outros().glob("*.db")):
        con = A.conectar(db)
        r = con.execute("SELECT * FROM ciclos WHERE modo='aplicar' ORDER BY inicio DESC LIMIT 1").fetchone()
        con.close()
        if r is None:
            continue
        idade = (dt.datetime.now() - dt.datetime.fromisoformat(r["inicio"])).total_seconds() / 86400
        res = json.loads(r["resumo"] or "{}")
        if r["id"] not in vistos and (r["status"] != "ok" or res.get("disco_pct_depois", 0) > 85):
            msgs.append(f"🗄️ Zelador {r['perfil']} — {r['status'].upper()} em {r['inicio'][:16]} · disco "
                        f"{res.get('disco_pct_depois', '?')}%" + (f"\n🆘 {'; '.join(res.get('falhas', [])[:3])[:600]}"
                                                                if res.get("falhas") else ""))
            vistos.add(r["id"])
        if idade > dias_max and f"parado:{r['id']}" not in vistos:
            msgs.append(f"🆘 Zelador {r['perfil']} não roda há {idade:.0f} dias (último ciclo {r['inicio'][:16]})")
            vistos.add(f"parado:{r['id']}")
    for m in msgs:
        avisar_fn(m)
    est.write_text(json.dumps(sorted(vistos)))
    return msgs


def inventario_falhou(con, inv: dict, fora=()) -> tuple[list[str], list[str]]:
    """(falhas, avisos) do inventário das nuvens. Listagem que falhou só bloqueia o ciclo se a nuvem guarda cópia
    'ok' do índice — sem cópia lá não há o que sumir (3/12/2026: o MediaFire, vazio, perde a sessão em horas e
    abortou o zelador da VM-1 três ciclos seguidos sem liberar nada, com o disco a 91%). `fora`: o pré-voo já o viu
    desligado (25/12/2026, it-campo em viagem); nada é apagado por conta dele, porque liberar exige cópia conferida no ciclo."""
    falhas, avisos = [], []
    for nome in A.NUVENS["remotos"]:
        if inv.get(nome) != "erro":
            continue
        guarda = con.execute("SELECT 1 FROM copias WHERE destino=? AND status='ok' LIMIT 1", (nome,)).fetchone()
        (falhas if guarda and nome not in fora else avisos).append(f"inventário de {nome} falhou" + (
            "" if guarda and nome not in fora else " (destino desligado: conferido quando voltar)" if guarda else
            " (nenhuma cópia guardada lá: não bloqueia)") + (f" [{m}]" if (m := (inv.get("motivos") or {}).get(nome)) else ""))
    return falhas, avisos


def foto_recente(con, horas: float) -> str | None:
    """Quando foi a última foto completa das nuvens, se tem menos de `horas` (0 = refazer sempre)."""
    if horas <= 0:
        return None
    q = con.execute("SELECT MAX(quando) FROM journal WHERE acao='foto_nuvens'").fetchone()[0]
    return q if q and dt.datetime.fromisoformat(q) > dt.datetime.now() - dt.timedelta(hours=horas) else None


def rodar(perfil: Perfil, aplicar: bool, teto_gb: float | None = None, rc: A.Rclone | None = None,
          con=None, avisar_fn=avisar, ensaio_flag: Path | None = None, foto_h: float = 0) -> dict:
    ESTADO.mkdir(parents=True, exist_ok=True)
    flag = ensaio_flag or ESTADO / f"ensaio_ok-{perfil.nome}.json"
    if aplicar and not flag.exists():
        raise SystemExit(f"recusado: rode antes `--perfil {perfil.nome} --ensaio` (1ª rodada desta máquina)")
    con = con or A.conectar()
    c = Ciclo(perfil, aplicar, rc or A.Rclone(), con, teto_gb or perfil.teto_gb)
    c.rc.pastas = {}                          # conferência por pasta, uma listagem por ciclo (armazenamento._stat_em_lote)
    c.id = f"{perfil.nome}-{dt.datetime.now():%Y%m%d-%H%M%S-%f}"
    antes = disco_pct(perfil.disco_alvo)
    con.execute("INSERT INTO ciclos VALUES(?,?,?,?,?,?,?,?)",
                (c.id, A.maquina(), perfil.nome, "aplicar" if aplicar else "ensaio", A.agora(), None, "rodando", None))
    con.commit()
    prevoo(c)
    if not c.falhas:
        cache_do_frio(c, executar=aplicar)      # antes do envio (horas): devolve o disco já no começo
        if aplicar and (n := A.seguir_apagados(con, c.id)):
            adotar_do_hd2(con, c.rc, c.id)      # a igual que ficou pode já ter ido ao HD2
            c.acoes.append(f"{n} cópia(s) repetida(s) que já saíram da nuvem: o índice segue a igual que ficou")
        recuperacao(c)
        if aplicar and (v := A.reabilitar_copias(con, c.rc))["olhadas"]:
            c.acoes.append(f"cópias dadas como sumidas: {v['olhadas']} olhadas de novo, {v['voltaram']} estavam inteiras")
    if not c.falhas:
        coletar(c)
    if aplicar and not c.falhas:
        enviar(c)
    # 28/12/2026: a rotina de hora em hora refazia a foto das nuvens (~1 h, disputando o disco) para achar 0 candidatos.
    # Sem envio nesta rodada e com foto de menos de `foto_h`, não há o que ela mude; com envio, é sempre refeita.
    foto = None if c.enviados else foto_recente(con, foto_h)
    if foto:
        c.acoes.append(f"foto das nuvens de {foto} ainda vale (nada enviado nesta rodada)")
    elif not c.falhas and perfil.nome == "vm1":
        try:
            A.importar_manifestos(con)
        except OSError as e:
            c.falhar(f"importar manifestos: {e}")
        inv = A.inventariar_nuvens(con, c.rc)          # foto das 3 nuvens; cópia do índice que sumiu = falha
        falhas, avisos = inventario_falhou(con, inv, c.rc.desistidos)
        for f in falhas:
            c.falhar(f)
        c.acoes.extend(avisos)
        orf = {n: o for n, o in (inv.get("orfaos") or {}).items() if o["arquivos"]}
        if orf:                                    # fora de todos os índices: registrado em `externos`, nunca apagado
            c.acoes.append("órfãos nas nuvens (registrados no índice): " + " · ".join(
                f"{n} {o['arquivos']} arq. {o['bytes'] / 1e9:.1f} GB" for n, o in sorted(orf.items())))
        for nome in [n for n, v in A.NUVENS["remotos"].items() if v.get("apagar_repetidos") and isinstance(inv.get(n), int)]:
            rep = A.apagar_repetidos(con, c.rc, nome, aplicar=aplicar, ciclo=c.id)
            if rep["repetidos"]:                   # 16/12/2026, dono: «Apagar repetições» (uma cópia sempre fica)
                c.acoes.append(f"repetidos em {nome}: {rep['repetidos']} em {rep['grupos']} grupos "
                               f"({rep['bytes'] / 1e9:.2f} GB) — {'apagados ' + str(rep['apagados']) if aplicar else 'ensaio'}")
            for f in rep["falhas"][:5]:
                c.acoes.append(f"repetido não apagado em {nome}: {f}")
        for chave, dest in inv.get("copias_sumidas_ou_divergentes", [])[:20]:
            c.falhar(f"cópia sumida/divergente na nuvem: {dest} {chave}")
        if not c.falhas:                            # foto com falha não vale para a hora seguinte
            A.journal(con, "foto_nuvens", perfil.nome, "inventário das nuvens completo", c.id)
    if aplicar and not c.falhas and c.enviados[c.n_liberados:]:      # o marco já exportou o que ele liberou
        exp = A.exportar_indice(con, c.rc)      # o índice (com o que vai sair) em 2 provedores ANTES de apagar
        if not A.indice_exportado(exp):
            c.falhar(f"índice não exportado antes de liberar: {exp}")
    if aplicar and not c.falhas:
        renovar_abertos()                       # a foto de abertos é refeita na hora de apagar
        liberar(c)
    if not c.falhas:
        regeneraveis(c, executar=aplicar)
        limpar_worktrees(c, executar=aplicar)
    if aplicar and not c.falhas:                # 16/12/2026 (dono: «Apagar repetições»): cada máquina corrige o SEU índice
        for nome in [n for n, v in A.NUVENS["remotos"].items() if v.get("apagar_repetidos")]:
            if (k := A.reapontar_repetidos(con, nome, ciclo=c.id)):
                c.acoes.append(f"repetidos em {nome}: {k} cópia(s) do índice reapontada(s) para a igual que fica")
    if aplicar and not c.falhas:
        N2.buscar_mudancas(c.rc)                # o índice sai no fim do ciclo de qualquer jeito
    if aplicar and not c.falhas and any((m := adotar_do_hd2(con, c.rc, c.id)).values()):
        c.acoes.append(f"nuvens → HD2: {m['adotadas']} cópia(s) lidas do HD2 daqui em diante, {m['movidas']} liberada(s) na nuvem")
    try:                                        # 16/12/2026 (dono: «indexa absolutamente tudo»): manifestos do disco
        for nome, r in A.indexar_discos(con).items():
            c.acoes.append(f"disco {nome} indexado: " + (r["erro"] if "erro" in r else
                           f"{r['arquivos_com_origem']} cópias com origem + {r['membros_de_pacote']} membros de pacote"))
    except (OSError, sqlite3.Error) as e:
        c.acoes.append(f"indexar disco inteiro falhou (índice anterior mantido): {type(e).__name__}: {e}")
    if aplicar:
        exp = A.exportar_indice(con, c.rc)
        if not A.indice_exportado(exp):
            c.falhar(f"índice não exportado: {exp}")
    depois = disco_pct(perfil.disco_alvo)
    status = "abortado" if c.falhas else "ok"
    # 12/12/2026: a VM-2 ficou a 95% com o ciclo «ok» de hora em hora sem liberar um byte (6 h só reconferindo).
    # Disco no limiar de aviso e nada liberado não é concluído: sai rc 2 e a rotina aparece como falha.
    if aplicar and status == "ok" and depois >= perfil.aviso_disco_pct and not (c.liberado_bytes or c.regenerado_bytes):
        status = "sem_efeito"
    elif aplicar and status == "ok" and depois >= max(PRESSAO_PCT, perfil.aviso_disco_pct):
        status = "insuficiente"                 # liberou, mas o disco segue sob pressão: não é «feito» (24/12/2026)
    folga = folga_do_vhdx() if perfil.disco_alvo == "/mnt/c" else None
    # 25/12/2026: o C: do it-campo não se mexe porque o arquivo do WSL não encolhe. Descontada essa folga, se ele já
    # estaria abaixo do limite, o zelador fez a parte dele e repetir não adianta. Quem avisa do C: é o sensor `itcampo_saude`.
    if status == "insuficiente" and folga:
        t, u, _ = shutil.disk_usage(perfil.disco_alvo)
        if (u - folga["folga_dentro_gb"] * 1e9) * 100 / t < max(PRESSAO_PCT, perfil.aviso_disco_pct):
            status = "preso_no_vhdx"
    recusas = list(dict.fromkeys(c.rc.orcamento.recusas)) if c.rc.orcamento else []
    for m in recusas:
        A.journal(con, "recusado_prevoo", perfil.nome, m, c.id)
    rel = {
        "ciclo": c.id, "modo": "aplicar" if aplicar else "ensaio", "status": status,
        "disco_pct_antes": round(antes, 1), "disco_pct_depois": round(depois, 1),
        "candidatos": len(c.candidatos), "candidatos_gb": round(sum(c_[3] for c_ in c.candidatos) / 1e9, 2),
        "enviados": len(c.enviados), "liberado_gb": round(c.liberado_bytes / 1e9, 2),
        "regenerado_gb": round(c.regenerado_bytes / 1e9, 2), "recusados": c.recusados,
        "repetidos": c.repetidos, "repetidos_gb": round(c.repetidos_bytes / 1e9, 2),
        "defeituosos": len(c.defeituosos), "defeituosos_lista": c.defeituosos[:200],
        "falhas": c.falhas, "recusas_prevoo": recusas[:200], "nuvens_antes": c.nuvens_antes,
        "nuvens_depois": A.estado_nuvens(c.rc) if c.nuvens_antes else {}, "acoes": c.acoes[:400],
        "lista_candidatos": [f"{r.classe}\t{a}\t{len(fs)}\t{t}" for r, a, fs, t, _ in c.candidatos][:2000],
    }
    if folga:
        rel["vhdx"] = folga
    con.execute("UPDATE ciclos SET fim=?, status=?, resumo=? WHERE id=?",
                (A.agora(), status, json.dumps({k: v for k, v in rel.items() if k not in ("acoes", "lista_candidatos")},
                                               ensure_ascii=False), c.id))
    con.commit()
    (ESTADO / f"relatorio-{c.id}.json").write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding="utf-8")
    if not aplicar and not c.falhas:
        flag.write_text(json.dumps({"ciclo": c.id, "em": A.agora(), "candidatos": len(c.candidatos)}), encoding="utf-8")
    houve_acao = c.liberado_bytes or c.regenerado_bytes or c.enviados
    if c.falhas or recusas or depois > perfil.aviso_disco_pct or (aplicar and houve_acao):
        txt = (f"🗄️ Zelador {perfil.nome} — {status.upper()} ({rel['modo']})\n"
               f"Disco {antes:.0f}% → {depois:.0f}% · liberado {rel['liberado_gb']} GB + regenerável "
               f"{rel['regenerado_gb']} GB · {len(c.enviados)} unidade(s) guardada(s) na nuvem\n")
        if c.falhas:
            txt += "🆘 ESCALADO — nada foi apagado neste ciclo:\n" + "\n".join(f"• {f[:300]}" for f in c.falhas[:8])
        if recusas:
            txt += ("\n🆘 ESCALADO — recusado pelo pré-voo (limite GRÁTIS da nuvem; não foi feito):\n" +
                    "\n".join(f"• {m[:300]}" for m in recusas[:8]))
        if depois > perfil.aviso_disco_pct:
            txt += f"\n⚠️ disco acima de {perfil.aviso_disco_pct:.0f}%"
        rel["avisado"] = avisar_fn(txt)
    return rel


def adotar_do_hd2(con, rc: A.Rclone, ciclo: str = "") -> dict:
    """O que o it-campo levou das nuvens ao HD2 (28/12/2026) passa a ser lido de lá; o índice dele chega pela sincronização."""
    if A.indices_velhos():
        A.sincronizar_indices(rc)
    return N2.adotar(con, ciclo)


def refrescar_indice(rc: A.Rclone | None = None) -> str:
    """Cópia de FRESCOR do índice deste nó no HD1 e, sem ele, no HD2 (31/12/2026: a cópia era regravada a cada rodada das quatro
    máquinas no HD2, 99% ocupado com o acervo, e o HD1 estava em 1%). 11/12/2026: só o ciclo
    completo exportava o índice; com o disco folgado o `--se-precisar` pulava todo dia, as cópias da VM-1 e da VM-2
    pararam em 06/12 e a conferência do E7 noutro nó reprovava o que estava arquivado. Não substitui `exportar_indice`
    (durabilidade em 2 provedores, no ciclo): o hd2 não tem teto nem versões, o B2 guarda versão (10 GB grátis)."""
    import sqlite3
    import tempfile
    discos = [d for d in A.DISCOS_DO_INDICE if d in A.INDICE_REMOTO]
    if not discos:
        return "sem hd nem hd2 na config"
    rc = rc or A.Rclone()
    con = A.conectar()
    try:
        with tempfile.TemporaryDirectory(dir=A._tmp_base()) as td:
            snap = Path(td) / f"{A.maquina()}.db"
            dst = sqlite3.connect(str(snap))
            con.backup(dst)
            dst.close()
            falhas = []
            for d in discos:
                url = f"{A.INDICE_REMOTO[d]}/{snap.name}"
                ok, err = rc.enviar(snap, url)
                st = rc.stat(url) if ok else None
                if st and A.tamanho_confere(d, st.get("Size"), snap.stat().st_size):
                    return "ok" if not falhas else f"ok no {d}; {'; '.join(falhas)}"
                falhas.append(f"{d}: {(err or 'tamanho não confere')[-200:]}")
            return "falhou: " + "; ".join(falhas)
    except (OSError, sqlite3.Error) as e:        # frescor é acessório: nunca derruba o dia do zelador
        return f"falhou: {type(e).__name__}: {str(e)[:200]}"
    finally:
        con.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Zelador semanal de armazenamento do JFN")
    ap.add_argument("--perfil", choices=sorted(perfis()))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--vigiar", action="store_true", help="VM-1: avisa ciclos ruins/parados das outras máquinas")
    g.add_argument("--ensaio", action="store_true", help="mostra o que faria; não sobe nem apaga nada")
    g.add_argument("--aplicar", action="store_true")
    ap.add_argument("--teto-gb", type=float, default=None)
    ap.add_argument("--se-precisar", type=float, default=None, metavar="PCT",
                    help="só age se o disco do perfil estiver ≥ PCT%% (rotina diária: dono 2/12, «sempre que necessário»)")
    ap.add_argument("--horas", type=float, default=None, help="teto de envio desta rodada (padrão: o do perfil). 23/12/2026: a "
                    "rotina de hora em hora enviava até 5 h, segurava a troca de código do nó e só liberava espaço no fim")
    a = ap.parse_args(argv)
    if a.vigiar:
        A.sincronizar_indices()
        print(json.dumps(vigiar_outros(), ensure_ascii=False))
        return 0
    if not a.perfil:
        ap.error("--perfil é obrigatório")
    perfil = perfis()[a.perfil]
    if a.horas is not None:
        perfil = replace(perfil, horas_envio=a.horas)
    if a.se_precisar is not None and (pct := disco_pct(perfil.disco_alvo)) < a.se_precisar:
        con, rc = A.conectar(), A.Rclone()
        esperam = a.aplicar and N2.buscar_mudancas(rc)
        if a.aplicar and (any(adotar_do_hd2(con, rc).values()) or esperam):      # disco folgado também adota: sem isto a nuvem não esvazia
            if A.exportar_indice(con, rc).get(A.NUVENS["principal"]) == "ok":
                N2.marcar_visto()
        con.close()
        print(json.dumps({"status": "ok", "pulado": f"disco {perfil.disco_alvo} em {pct:.1f}% < {a.se_precisar:.0f}%",
                          "indice_hd2": refrescar_indice()}))
        return 0
    rel = rodar(perfil, aplicar=a.aplicar, teto_gb=a.teto_gb, foto_h=20 if a.se_precisar is not None else 0)
    print(json.dumps({k: v for k, v in rel.items() if k not in ("acoes", "lista_candidatos")},
                     ensure_ascii=False, indent=1))
    # 26/12/2026: com o disco em 82% e NENHUM arquivo ainda com a idade mínima, a rotina de hora em hora da VM-2 repetia 5 vezes e
    # ia à quarentena (3 em 3 h). Não há o que refazer: a hora seguinte olha de novo, e quem cobra o disco é o SLO `disco_livre`.
    nada_a_fazer = a.se_precisar is not None and rel["status"] == "insuficiente" and not rel["candidatos"]
    return 0 if nada_a_fazer or rel["status"] in ("ok", "preso_no_vhdx") else 2


if __name__ == "__main__":
    sys.exit(main())
