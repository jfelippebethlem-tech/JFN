"""Porta ÚNICA do armazenamento do JFN: guardar na nuvem, achar e trazer de volta.

Pedido do dono (21/11/2026): "use as coisas do drive, b2 e r2 […] ensinar todos a usarem os armazenamentos em
cloud" · "tem que indexar tudo e organizar pra todos saberem" · "duas cópias na nuvem? assim gasta o dobro".
Arquitetura e política completas: `docs/ARMAZENAMENTO.md`. Resumo:

  * QUENTE  — VM-1/VM-2: só o que o JFN lê/escreve hoje.
  * FRIO    — nuvem, acessível às duas VMs pelo rclone (o it-campo é só cache/processamento: nada que as VMs
              precisem pode ficar só nele).
  * Política por natureza do arquivo (POLITICA abaixo):
      - REOBTIVEL (PDF/foto/árvore do SEI, TSE, PNCP, Receita, caches de coleta, quarentenas de captura)
        → UMA cópia, no Drive (cota da conta do dono já paga: 400 GiB), conferida por hash antes de apagar.
      - INSUBSTITUIVEL (backups de banco, trabalho próprio, sessões, o próprio índice)
        → DUAS cópias em provedores DIFERENTES: Drive + a 1ª de `segunda_copia` que couber no GRÁTIS.
  * NUVENS SÓ NO GRÁTIS — remotos, capacidade e limites em `config/armazenamento_nuvens.json` (fonte única);
    `Orcamento` (pré-voo) recusa a chamada que estouraria um limite grátis e a recusa é escalada.
  * ÍNDICE ÚNICO — `data/armazenamento_indice.db` (SQLite): uma linha por unidade guardada (arquivo ou pacote
    .tar de uma pasta), uma por membro (o caminho ORIGINAL de cada arquivo), uma por cópia (onde está, hash,
    quando foi conferida). Cada máquina tem o seu índice; todos sobem para a nuvem em `indice/<maquina>.db`
    e `onde`/`obter` consultam todos.

Uso (todos — sessões, ferramentas, Yoda):

    python -m compliance_agent.armazenamento onde <caminho | processo 070002/021988/2025 | cnpj>
    python -m compliance_agent.armazenamento obter <caminho original> [--restaurar]
    python -m compliance_agent.armazenamento guardar <arquivo> --classe <classe> [--apagar-local]
    python -m compliance_agent.armazenamento resumo
    python -m compliance_agent.armazenamento conferir --amostra 20
    python -m compliance_agent.armazenamento sincronizar      # baixa os índices das outras máquinas
    python -m compliance_agent.armazenamento podar --prefixo vm1/JFN/data/backups/compliance- \
        --manter-principal 7 --manter-outros 2 [--aplicar]       # retenção de uma série de backups

    from compliance_agent.armazenamento import obter, guardar
    p = obter("/home/ubuntu/JFN/data/sei_cache/integra_X/001.pdf")   # local, ou baixa do frio e confere

Só biblioteca padrão + o binário `rclone` (roda igual na VM-1, VM-2 e no WSL do it-campo).
Credenciais: só no rclone.conf de cada máquina — este módulo nunca as lê nem imprime.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from compliance_agent import indice_central
from compliance_agent.sinal_de_vida import pulsar

HOME = Path.home()
REPO = Path(__file__).resolve().parent.parent

# ── nuvens: caminhos, capacidade e limites grátis num lugar SÓ (`config/armazenamento_nuvens.json`) ──────────
# Dono, 21/11/2026: B2 e R2 SÓ no grátis (teto de gasto ZERO); Drive é o principal; remoto novo entra só por
# config. Nada aqui repete número de limite: tudo vem do JSON (com a URL oficial de cada limite).
# 5/12/2026 (dono: «libera todo o hd1 jogando tudo pro 2 que é maior»): o HD externo do JFN no it-campo é o HD2 (F:,
# 4 TB), com o MESMO layout que o HD1 (D:) tinha — `deploy/itcampo/hd1_para_hd2.py`. Visto do WSL do it-campo. Quem lia
# `/mnt/d/JFN-Frio` lê daqui; o HD1 sai do sistema.
HD_EXTERNO = Path(os.environ.get("JFN_HD_EXTERNO", "/mnt/f/JFN-Frio"))


def caminho_config_nuvens() -> Path:
    return Path(os.environ.get("JFN_NUVENS_CONFIG") or REPO / "config" / "armazenamento_nuvens.json")


NUVENS: dict = {}
DESTINOS: dict[str, str] = {}
INDICE_REMOTO: dict[str, str] = {}
DISCOS_DO_INDICE = ("hd", "hd2")          # cópia de frescor: HD1 primeiro (31/12/2026), o HD2 é do acervo
PREFERENCIA_DOWNLOAD: tuple[str, ...] = ()
POLITICA: dict[str, tuple[tuple[str, ...], ...]] = {}


def caminho_suspensas() -> Path:
    """Nuvens suspensas NESTA máquina por um verificador (ex.: tools/mediafire_sessao.py): {nome: motivo}."""
    return Path(os.environ.get("JFN_NUVENS_SUSPENSAS") or HOME / ".zelador" / "nuvens_suspensas.json")


def suspensas() -> dict:
    try:
        return json.loads(caminho_suspensas().read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def configurar(caminho: Path | str | None = None) -> dict:
    """(Re)carrega a config das nuvens e deriva DESTINOS/INDICE_REMOTO/PREFERENCIA_DOWNLOAD/POLITICA.

    POLITICA: natureza → tupla de VAGAS; cada vaga é uma tupla de remotos aceitáveis (basta UM conferido).
      re-obtível     → ((principal,),)                       1 cópia
                       ou ((gdrive, hd2),) com `JFN_DESTINO_REOBTIVEL=gdrive,hd2`: UMA cópia, no primeiro da lista
                       que estiver acessível e com espaço (12/12/2026, dono: «se um drive estiver cheio usa outro…
                       priorizando os 400 GB do Google Drive»)
      insubstituível → ((principal,), (b2, r2, mega, ...))   principal + a 2ª cópia que couber
    `JFN_DESTINO_REOBTIVEL` troca o destino do re-obtível sem mudar a regra de 1 cópia (21/11: o cliente OAuth
    padrão do rclone é compartilhado e o Drive responde `rateLimitExceeded`)."""
    global NUVENS, DESTINOS, INDICE_REMOTO, PREFERENCIA_DOWNLOAD, POLITICA
    cfg = json.loads(Path(caminho or caminho_config_nuvens()).read_text(encoding="utf-8"))
    # remoto preso a uma máquina (`so_no`, ex.: o HD externo do it-campo) só existe nela (2/12/2026)
    # 3/12/2026 (dono: «use o storage que tem no hd externo do it campo»): `so_no` pode ser uma LISTA — o HD chega à
    # VM-1 e à VM-2 por sftp sobre o ssh do it-campo (remoto `hd` = alias para a MESMA pasta D:\JFN-Frio\porta)
    rem = {n: c for n, c in cfg["remotos"].items()
           if c.get("so_no") is None or maquina() in ([c["so_no"]] if isinstance(c["so_no"], str) else c["so_no"])}
    todos = set(cfg["remotos"])
    cfg = {**cfg, "remotos": rem}
    principal = cfg["principal"]
    fora = suspensas()                  # remoto suspenso pelo verificador sai da 2ª cópia até voltar
    segunda = tuple(n for n in cfg.get("segunda_copia", []) if n in rem and n != principal and n not in fora)
    # remoto preso a esta máquina (o HD do it-campo) é a ÚLTIMA opção da 2ª cópia: outro meio físico, fora da nuvem
    segunda += tuple(n for n, c in rem.items() if c.get("so_no") and n not in segunda and n != principal)
    if principal not in rem or not segunda:
        raise ValueError("config das nuvens: principal ausente ou segunda_copia vazia")
    pedido = [n.strip() for n in os.environ.get("JFN_DESTINO_REOBTIVEL", principal).split(",") if n.strip()]
    # lista = ordem de preferência; remoto que não existe NESTE nó (`so_no`) sai da lista, desde que sobre algum
    reobs = tuple(dict.fromkeys(n for n in pedido if n in rem))
    if not reobs or (len(pedido) == 1 and pedido[0] not in rem) or any(n not in todos for n in pedido):
        raise ValueError(f"JFN_DESTINO_REOBTIVEL inválido: {','.join(pedido)}")
    for n in (principal, *reobs):       # `so_copia_extra` (ex.: TeraBox): nunca cópia única
        if rem[n].get("so_copia_extra"):
            raise ValueError(f"{n} é só 2ª/3ª cópia (so_copia_extra) — não pode ser principal nem o re-obtível")
    NUVENS = cfg
    DESTINOS = {n: c["frio"] for n, c in rem.items()}
    INDICE_REMOTO = {n: c["indice"] for n, c in rem.items() if c.get("indice") and (n == principal or n in segunda)}
    PREFERENCIA_DOWNLOAD = tuple(sorted(rem, key=lambda n: rem[n].get("preferencia_download", 99)))
    POLITICA = {"reobtivel": (reobs,), "insubstituivel": ((principal,), segunda)}
    return cfg



def destinos_da_politica(natureza: str) -> set[str]:
    return {d for vaga in POLITICA[natureza] for d in vaga}


def vagas_satisfeitas(natureza: str, conferidos: set[str]) -> bool:
    """Toda vaga da política tem ao menos um remoto conferido."""
    return natureza in POLITICA and all(set(vaga) & conferidos for vaga in POLITICA[natureza])


CLASSES = {
    # re-obtível da fonte pública
    "sei_pdf": "reobtivel", "sei_foto": "reobtivel", "sei_cache": "reobtivel", "sei_arvore": "reobtivel",
    "quarentena": "reobtivel", "substituido": "reobtivel", "tse": "reobtivel", "pncp": "reobtivel",
    "receita": "reobtivel", "coleta_cache": "reobtivel",
    # texto lido pela esteira (E4/E5/E6): refaz-se do PDF, mas custa OCR. Só sai com volta automática (`data/sei_texto`)
    "sei_texto": "reobtivel",
    # insubstituível
    "backup_db": "insubstituivel", "trabalho": "insubstituivel", "sessao_claude": "insubstituivel",
    "indice": "insubstituivel", "relatorio": "insubstituivel", "midia": "insubstituivel",
}

_RX_PROC = re.compile(r"(?<!\d)(\d{6})[_/](\d{6})[_/](\d{4})(?!\d)")
_RX_CNPJ = re.compile(r"(?<!\d)(\d{14})(?!\d)")


def maquina() -> str:
    m = os.environ.get("JFN_MAQUINA")
    if m:
        return m
    h = socket.gethostname().lower()
    if "core" in h or h.endswith("-1") or h == "jfn-agent-1":
        return "vm1"
    if "agent-2" in h or h.endswith("-2"):
        return "vm2"
    if h.endswith("vm3"):
        return "vm3"
    if Path("/mnt/c/Windows").exists():
        return "itcampo"
    return h


configurar()                        # depois de maquina(): o remoto preso a um nó (`so_no`) depende dela


def caminho_indice() -> Path:
    env = os.environ.get("JFN_ARMAZENAMENTO_DB")
    if env:
        return Path(env)
    if (REPO / "data").is_dir():
        return REPO / "data" / "armazenamento_indice.db"
    return HOME / ".zelador" / "armazenamento_indice.db"


def dir_indices_outros() -> Path:
    return HOME / ".zelador" / "indices"


def processo_de(texto: str) -> str | None:
    m = _RX_PROC.search(texto)
    return f"{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else None


def cnpj_de(texto: str) -> str | None:
    m = _RX_CNPJ.search(texto)
    return m.group(1) if m else None


def agora() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def hashes(p: Path) -> tuple[str, str]:
    """(md5, sha1) numa única leitura — o Drive e o R2 conferem md5, o B2 confere sha1."""
    m, s = hashlib.md5(), hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(4 << 20), b""):
            m.update(b)
            s.update(b)
    return m.hexdigest(), s.hexdigest()


# ── índice ─────────────────────────────────────────────────────────────────────────────────────────────
ESQUEMA = """
CREATE TABLE IF NOT EXISTS unidades(
  chave TEXT PRIMARY KEY, maquina TEXT, origem TEXT, tipo TEXT, classe TEXT, natureza TEXT,
  processo TEXT, cnpj TEXT, bytes INTEGER, md5 TEXT, sha1 TEXT, n_membros INTEGER,
  criado_em TEXT, ciclo TEXT, assinatura TEXT);
CREATE TABLE IF NOT EXISTS membros(
  maquina TEXT, caminho TEXT, chave TEXT, nome TEXT, bytes INTEGER, md5 TEXT, processo TEXT, cnpj TEXT,
  local_apagado_em TEXT, PRIMARY KEY(maquina, caminho, chave));
CREATE INDEX IF NOT EXISTS ix_membros_caminho ON membros(caminho);
CREATE INDEX IF NOT EXISTS ix_membros_processo ON membros(processo);
CREATE INDEX IF NOT EXISTS ix_membros_md5 ON membros(md5, bytes);
CREATE INDEX IF NOT EXISTS ix_membros_chave ON membros(chave);
CREATE TABLE IF NOT EXISTS copias(
  chave TEXT, destino TEXT, url TEXT, status TEXT, hash_tipo TEXT, hash TEXT, bytes INTEGER,
  enviado_em TEXT, conferido_em TEXT, ciclo_conferido TEXT, detalhe TEXT, PRIMARY KEY(chave, destino));
CREATE TABLE IF NOT EXISTS externos(
  origem TEXT, caminho_original TEXT, onde TEXT, hash_tipo TEXT, hash TEXT, bytes INTEGER, em TEXT,
  status TEXT, PRIMARY KEY(origem, caminho_original, onde));
CREATE INDEX IF NOT EXISTS ix_externos_caminho ON externos(caminho_original);
CREATE TABLE IF NOT EXISTS remotos(
  remoto TEXT, caminho TEXT, bytes INTEGER, md5 TEXT, sha1 TEXT, visto_em TEXT, PRIMARY KEY(remoto, caminho));
CREATE TABLE IF NOT EXISTS journal(
  id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT, maquina TEXT, ciclo TEXT, acao TEXT, alvo TEXT,
  detalhe TEXT);
CREATE TABLE IF NOT EXISTS ciclos(
  id TEXT PRIMARY KEY, maquina TEXT, perfil TEXT, modo TEXT, inicio TEXT, fim TEXT, status TEXT,
  resumo TEXT);
"""


def _abrir_copia(db: Path) -> sqlite3.Connection:
    """A cópia do índice de outra máquina: só leitura e sem `-wal`/`-shm`. 29/12/2026: aberta para escrita, o diário da versão
    antiga foi aplicado sobre o arquivo recém-baixado e as três cópias da VM-3 ficaram «malformed». A troca é por
    renomeação: quem já abriu segue lendo o arquivo antigo inteiro."""
    con = sqlite3.connect(f"{db.resolve().as_uri()}?immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    return con


def conectar(db: Path | None = None) -> sqlite3.Connection:
    db = Path(db or caminho_indice())
    if db.exists() and db.resolve().parent == dir_indices_outros().resolve() and db.resolve() != caminho_indice().resolve():
        return _abrir_copia(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), timeout=60)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(ESQUEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(unidades)")}
    if "assinatura" not in cols:                       # índices criados antes de 21/11 15h
        con.execute("ALTER TABLE unidades ADD COLUMN assinatura TEXT")
    con.execute("CREATE INDEX IF NOT EXISTS ix_unidades_assinatura ON unidades(assinatura)")
    if indice_central.ligado() and db.resolve() == caminho_indice().resolve():
        indice_central.preparar(con)
    return con


def journal(con: sqlite3.Connection, acao: str, alvo: str, detalhe: str = "", ciclo: str = "") -> None:
    """Toda ação vira linha ANTES de acontecer (commit imediato)."""
    con.execute("INSERT INTO journal(quando, maquina, ciclo, acao, alvo, detalhe) VALUES(?,?,?,?,?,?)",
                (agora(), maquina(), ciclo, acao, alvo, detalhe[:2000]))
    con.commit()


# ── rclone (injetável nos testes) ───────────────────────────────────────────────────────────────────────
class Indisponivel(FileNotFoundError):
    """O índice conhece o arquivo, mas nenhuma cópia veio agora (HD desligado, rede, cota). NÃO é «não existe»."""


class ErroArmazenamento(RuntimeError):
    pass


# ── pré-voo por nuvem: uso real + consumo do dia/mês, ANTES de cada chamada (dono 21/11: só no grátis) ──────
def caminho_consumo() -> Path:
    return Path(os.environ.get("JFN_CONSUMO_NUVENS") or HOME / ".zelador" / "consumo_nuvens.json")


def nome_remoto(remoto: str) -> str | None:
    """'b2:jfn-backup-jorge/frio/x' → 'b2' (só remotos da config; caminho local → None)."""
    n = str(remoto).split(":", 1)[0] if ":" in str(remoto) else ""
    return n if n in NUVENS.get("remotos", {}) else None


def _no_hd_de_casa(nome: str) -> dict:
    """O acesso por ssh ao HD do it-campo, para quem está fora dele ({} = não é o caso). A rede é o Wi-Fi da casa do dono:
    o teto é por máquina e por casa (`tools/rede_por_casa`); `global.bwlimit` no rclone.conf não limita nada."""
    lote = NUVENS["remotos"].get(nome, {}).get("hash_em_lote") or {}
    return lote if lote.get("ssh") and maquina() not in lote.get("exceto_no", []) else {}


_MIB = 1 << 20
VIGIA_S, VIGIA_VEZES = 60.0, 4      # 4 min fora seguidos: a marca do `no_fora` vale 2, então a queda foi medida mais de uma vez

# lê o pacote pela entrada padrão e devolve um tar só com os membros das pastas pedidas; roda na VM, sem gravar nada lá
_SO_OS_MEMBROS = ("import sys,tarfile,fnmatch\n"
                  "e=tarfile.open(fileobj=sys.stdin.buffer,mode='r|');s=tarfile.open(fileobj=sys.stdout.buffer,mode='w|')\n"
                  "for m in e:\n"
                  "    if m.isfile() and any(fnmatch.fnmatchcase(m.name,p) for p in sys.argv[1:]): s.addfile(m,e.extractfile(m))\n"
                  "s.close()")


def custo_operacao(tipo: str, op: str, nbytes: int = 0, n_objetos: int = 0) -> dict[str, float]:
    """Estimativa CONSERVADORA do que UMA chamada do rclone gasta de cada contador do provedor.

    B2 (backblaze.com/cloud-storage/transaction-pricing): upload = Classe A (grátis); HEAD/download/get_file_info
    = Classe B; authorize_account/list_buckets/list_file_names = Classe C. Toda invocação do rclone autoriza e
    lista o bucket (2 × C). R2 (developers.cloudflare.com/r2/pricing): Put/List/Copy/multipart = Classe A;
    Get/Head = Classe B; Delete grátis; saída grátis. MEGA: só a transferência de download conta."""
    c: dict[str, float] = {}
    baixa = op in ("baixar", "hash_baixando")
    if tipo == "b2":
        c["classe_c"] = 2
        if op in ("enviar", "stat", "apagar"):
            c["classe_b"] = 1
        elif baixa:
            c["classe_b"], c["download_bytes"] = 2, nbytes
        elif op in ("listar", "medir", "acessivel"):
            c["classe_c"] += 1 + n_objetos // 1000
    elif tipo == "s3":
        if op == "enviar":
            partes = 1 if nbytes <= 200 * _MIB else -(-nbytes // (5 * _MIB)) + 2
            c["classe_a"], c["classe_b"] = 1 + partes, 1
        elif op in ("stat", "apagar"):
            c["classe_b"] = 1
        elif baixa:
            c["classe_b"], c["download_bytes"] = 2, nbytes
        elif op in ("listar", "medir", "acessivel"):
            c["classe_a"] = 1 + n_objetos // 1000
    elif baixa:
        c["download_bytes"] = nbytes
    return c


def _periodos(quando: dt.datetime | None = None) -> dict[str, str]:
    u = quando or dt.datetime.now(dt.timezone.utc)
    return {"dia": u.strftime("%Y-%m-%d"), "mes": u.strftime("%Y-%m")}


def folga_bytes(cfg: dict, total: float) -> float:
    """O que fica livre num remoto: margem + reserva da config, e nunca menos que (1 − `teto_uso`) do total.
    16/12/2026, dono: «os drives com no máx 90%» — nenhum remoto passa de `teto_uso` (padrão 0,90) cheio."""
    teto = float(cfg.get("teto_uso", NUVENS.get("teto_uso", 0.90)))
    return max((float(cfg.get("margem_gb", 0)) + float(cfg.get("reserva_gb", 0))) * 1e9, (1 - teto) * total)


class Orcamento:
    """Contador LOCAL por remoto e período (dia/mês UTC) de bytes baixados e transações estimadas, mais o uso
    real do armazenamento medido no remoto (`rclone about`, ou `rclone size` da raiz). `recusa()` diz se a
    chamada estouraria um limite grátis da config × a partilha desta máquina; `cabe()` se o upload passa do
    alvo (limite − margem − reserva). Sem medida = não sobe (fechado por padrão). Recusa nunca é silenciosa:
    vai para `recusas` (o zelador registra e escala)."""

    def __init__(self, caminho: Path | None = None, maq: str | None = None):
        self.caminho = Path(caminho or caminho_consumo())
        self.maq = maq or maquina()
        self.uso: dict[str, dict | None] = {}
        self.recusas: list[str] = []

    def partilha(self) -> float:
        return float(NUVENS.get("partilha_por_maquina", {}).get(self.maq, NUVENS.get("partilha_desconhecida", 0.1)))

    def _mutar(self, fn=None) -> dict:
        import fcntl
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        with open(self.caminho, "a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            try:
                est = json.loads(f.read() or "{}")
            except ValueError:
                est = {}
            if fn is not None:
                fn(est)
                f.seek(0)
                f.truncate()
                f.write(json.dumps(est, ensure_ascii=False, indent=1))
            return est

    def consumo(self, nome: str) -> dict:
        r = self._mutar().get(nome, {})
        per = _periodos()
        out = {p: (r.get(p) if (r.get(p) or {}).get("chave") == k else {"chave": k}) for p, k in per.items()}
        out["esgotado_ate"], out["esgotado_motivo"] = r.get("esgotado_ate"), r.get("esgotado_motivo")
        return out

    def limites(self, nome: str) -> dict[str, float]:
        cfg = NUVENS["remotos"][nome]
        lim = {k: float(v) for k, v in (cfg.get("limites") or {}).items()}
        if cfg.get("amostra_download_mb_dia"):
            lim["amostra_bytes_dia"] = float(cfg["amostra_download_mb_dia"]) * 1e6
        return lim

    def recusa(self, nome: str, custo: dict) -> str | None:
        if nome not in NUVENS.get("remotos", {}):
            return None
        est = self.consumo(nome)
        if est.get("esgotado_ate") and dt.datetime.now(dt.timezone.utc).isoformat() < est["esgotado_ate"]:
            return (f"{nome}: o provedor recusou por limite ({(est.get('esgotado_motivo') or '').strip()[-120:]}) "
                    f"— esgotado até {est['esgotado_ate'][:16]} UTC")
        part = self.partilha()
        for chave, lim in self.limites(nome).items():
            contador, per = chave.rsplit("_", 1)
            pedido = float(custo.get(contador, 0) or 0)
            gasto = float(est.get(per, {}).get(contador, 0) or 0)
            if pedido and gasto + pedido > lim * part:
                return (f"{nome}: {contador}/{per} {gasto:,.0f} + {pedido:,.0f} > {lim * part:,.0f} "
                        f"(grátis {lim:,.0f} × partilha {self.maq} {part:.0%})").replace(",", ".")
        return None

    def registrar(self, nome: str, custo: dict) -> None:
        if nome not in NUVENS.get("remotos", {}) or not custo:
            return
        per = _periodos()

        def fn(est):
            r = est.setdefault(nome, {})
            for p, k in per.items():
                if (r.get(p) or {}).get("chave") != k:
                    r[p] = {"chave": k}
                for c, v in custo.items():
                    r[p][c] = r[p].get(c, 0) + v
        self._mutar(fn)

    def esgotar(self, nome: str, motivo: str) -> None:
        """O provedor disse 'cap exceeded': nada mais nele até o próximo 00:00 UTC (quando os contadores zeram)."""
        amanha = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                                                  microsecond=0)

        def fn(est):
            est.setdefault(nome, {}).update(esgotado_ate=amanha.isoformat(), esgotado_motivo=motivo[-300:])
        self._mutar(fn)

    def alvo_e_usado(self, nome: str, rc: "Rclone") -> tuple[float, float] | None:
        """(alvo útil em bytes = limite − margem − reserva, usado agora). None = sem medida."""
        if nome not in self.uso:
            self.uso[nome] = rc.medir_uso(nome)
        u = self.uso[nome]
        cfg = NUVENS["remotos"][nome]
        if u is None:
            return None
        total = float(cfg["armazenamento_gb"]) * 1e9 if cfg.get("armazenamento_gb") else u.get("total")
        if total is None:
            return None
        return total - folga_bytes(cfg, total), float(u["usado"])

    def cabe(self, nome: str, nbytes: int, rc: "Rclone", substitui: int = 0) -> str | None:
        if nome not in NUVENS.get("remotos", {}):
            return None
        au = self.alvo_e_usado(nome, rc)
        if au is None:
            return f"{nome}: uso real não medido — sem medida não sobe (fechado por padrão)"
        alvo, usado = au
        maxi = NUVENS["remotos"][nome].get("max_arquivo_gb")
        if maxi and nbytes > float(maxi) * 1e9:
            return f"{nome}: arquivo de {nbytes / 1e9:.2f} GB > teto de {maxi} GB por arquivo"
        if usado - substitui + nbytes > alvo:
            return (f"{nome}: armazenado {usado / 1e9:.2f} GB + {nbytes / 1e9:.3f} GB > alvo {alvo / 1e9:.2f} GB "
                    f"(limite − margem − reserva, teto de uso)")
        return None

    def somar_uso(self, nome: str, nbytes: int) -> None:
        if nbytes < 0 and NUVENS["remotos"].get(nome, {}).get("apagar_libera") is False:
            return                          # apagado vai para a lixeira do provedor: a cota não volta
        if self.uso.get(nome):
            self.uso[nome]["usado"] = float(self.uso[nome]["usado"]) + nbytes


_RX_CAP = re.compile(r"cap[_ ]exceeded|transaction_cap|download_cap|storage_cap|\b403\b", re.I)


def _binario_rclone() -> str:
    """O oficial em ~/.local/bin primeiro (o do Ubuntu, 1.60.1-DEV, não tem mega/filen/protondrive/internxt e o
    cron não tem ~/.local/bin no PATH)."""
    loc = HOME / ".local" / "bin" / "rclone"
    return os.environ.get("JFN_RCLONE") or (str(loc) if loc.exists() else (shutil.which("rclone") or str(loc)))


# o destino nem abriu a conexão (máquina desligada); erro de cota, de permissão ou de arquivo não entra aqui
_RX_SEM_CONEXAO = re.compile(r"couldn't (?:initialise SFTP|connect SSH)|no route to host|connection refused|dial tcp\b[^\n]*timeout", re.I)
QUEDA_VALE_S = 600                      # por quanto tempo um destino que não abriu conexão não é tentado de novo
RAIZ_VALE_S = 300                       # a resposta da raiz do destino vale isto: o disco pode cair no meio de um ciclo de horas


@dataclass
class Rclone:
    binario: str = field(default_factory=_binario_rclone)
    timeout: int = 7200
    # --tpslimit: o cliente OAuth padrão do rclone é compartilhado no mundo todo e o Drive responde
    # `rateLimitExceeded` (medido 21/11: um tar de 103 MB parado 7 min em backoff). 4 req/s evita a espiral.
    extra: list = field(default_factory=lambda: ["--retries", "3", "--low-level-retries", "20", "--tpslimit", "4",
                                                 "--drive-chunk-size", "32M", "--contimeout", "60s",
                                                 "--timeout", "300s"])
    orcamento: Orcamento | None = field(default_factory=lambda: Orcamento())
    desistidos: set = field(default_factory=set)        # destinos que este ciclo desistiu de usar (fallback)
    falhas_seguidas: dict = field(default_factory=dict)
    raizes: dict = field(default_factory=dict)          # destino → (respondeu com conteúdo?, quando)
    quedas: dict = field(default_factory=dict)          # destino → (quando não abriu conexão, erro)

    @staticmethod
    def args_do_remoto(args: list[str]) -> list[str]:
        """Remoto com `tamanho_listado_confiavel: false` (Proton: a listagem dá o tamanho cifrado) → --ignore-size,
        senão o próprio rclone apaga a cópia boa ('corrupted on transfer: sizes differ'). O hash decide."""
        if any(not NUVENS["remotos"][n].get("tamanho_listado_confiavel", True)
               for n in filter(None, map(nome_remoto, args))):
            return [*args, "--ignore-size"]
        return args

    def _run(self, args: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
        """25/12/2026, it-campo desligado: o zelador esperava a conexão falhar em cada arquivo do HD2 (1 min cada, 76 min de um
        ciclo de 45) e nunca chegava à limpeza. Quem não abriu conexão só é tentado de novo depois de QUEDA_VALE_S."""
        nomes = [n for n in map(nome_remoto, args) if n]
        for n in nomes:
            if n in self.quedas and time.monotonic() - self.quedas[n][0] < QUEDA_VALE_S:
                return subprocess.CompletedProcess([self.binario, *args], 1, "", f"{n} sem conexão há pouco: {self.quedas[n][1]}")
        r = self._executar(args, timeout)
        # máquina desligada na Tailscale não recusa a conexão, só não responde: a sonda estoura o tempo (25/12/2026, 5 min por consulta)
        if r.returncode and len(nomes) == 1 and (m := _RX_SEM_CONEXAO.search(r.stderr or "") or (args[0] == "lsf" and r.returncode == 124)):
            self.quedas[nomes[0]] = (time.monotonic(), m.group(0) if m is not True else "não respondeu")
        return r

    def _executar(self, args: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
        try:
            # o geral ANTES do específico: no rclone vale a última ocorrência. Até 25/12/2026 o pedaço de 32M do geral
            # anulava o de 512M do envio (o Drive ainda recusou com 512M naquele dia: a causa da recusa é outra)
            cmd, *resto = self.args_do_remoto(args)
            casa = next((n for n in map(nome_remoto, args) if n and _no_hd_de_casa(n)), None)
            if casa and cmd in ("copyto", "copy"):      # o teto de rede é do `jfn-rede-entrada`, por casa (tools/rede_por_casa)
                return self._copiar_vigiando([self.binario, cmd, *self.extra, *resto], casa, timeout or self.timeout)
            return subprocess.run([self.binario, cmd, *self.extra, *resto], capture_output=True, text=True,
                                  timeout=timeout or self.timeout)
        except subprocess.TimeoutExpired as e:
            return subprocess.CompletedProcess(e.cmd, 124, "", "timeout")
        except OSError as e:
            return subprocess.CompletedProcess([self.binario], 127, "", str(e))

    def _copiar_vigiando(self, cmd: list[str], casa: str, timeout: float) -> subprocess.CompletedProcess:
        """Cópia com o HD do it-campo que larga quando a máquina some. 28/12/2026: desligada no meio, o rclone esperou 86 min
        num pacote só, e a limpeza da VM-3 (91% cheia) ficou presa atrás dele. O pacote segue para o próximo destino."""
        fim, sumida = time.monotonic() + timeout, 0
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        while True:
            try:
                out, err = p.communicate(timeout=max(0.01, min(VIGIA_S, fim - time.monotonic())))
                return subprocess.CompletedProcess(cmd, p.returncode, out, err)
            except subprocess.TimeoutExpired:
                sumida = sumida + 1 if _dono_fora(casa) else 0
                if sumida < VIGIA_VEZES and time.monotonic() < fim:
                    pulsar()
                    continue
                p.kill()
                p.communicate()
                motivo = "a máquina do disco saiu da rede no meio da cópia" if sumida >= VIGIA_VEZES else "timeout"
                if sumida >= VIGIA_VEZES:
                    self.quedas[casa] = (time.monotonic(), motivo)
                return subprocess.CompletedProcess(cmd, 124, "", motivo)

    # pré-voo de cada chamada ------------------------------------------------------------------------------
    def _custo(self, nome: str, op: str, nbytes: int, n_objetos: int, amostra: bool) -> dict:
        c = custo_operacao(NUVENS["remotos"][nome].get("tipo", ""), op, nbytes, n_objetos)
        if amostra:
            c["amostra_bytes"] = nbytes
        return c

    def _gate(self, op: str, remoto: str, nbytes: int = 0, amostra: bool = False,
              substitui: int = 0) -> tuple[str | None, str | None]:
        """(nome do remoto, motivo da recusa | None). A recusa vai para `orcamento.recusas` (escalada)."""
        nome = nome_remoto(remoto)
        if nome is None or self.orcamento is None:
            return None, None
        motivo = self._motivo(nome, op, remoto, nbytes, amostra, substitui)
        if motivo:
            self.orcamento.recusas.append(f"{op} {remoto}: {motivo}")
            return nome, "RECUSADO pelo pré-voo (limite grátis): " + motivo
        return nome, None

    def _motivo(self, nome: str, op: str, remoto: str, nbytes: int, amostra: bool = False,
                substitui: int = 0) -> str | None:
        motivo = self.orcamento.recusa(nome, self._custo(nome, op, nbytes, 0, amostra))
        if motivo is None and op == "enviar":
            ext = [e.lower() for e in NUVENS["remotos"][nome].get("extensoes_proibidas", [])]
            if remoto and any(str(remoto).lower().endswith(e) for e in ext):
                return f"{nome}: o provedor não devolve arquivo {', '.join(ext)} (não sobe o que não volta)"
            motivo = self.orcamento.cabe(nome, nbytes, self, substitui)
        return motivo

    def pode(self, op: str, remoto: str, nbytes: int = 0, amostra: bool = False) -> str | None:
        """Consulta pura do pré-voo (NÃO registra recusa): quem tem alternativa pergunta antes e só chama o
        rclone no remoto que cabe — recusa com saída não é escalada (dono, 21/11)."""
        nome = nome_remoto(remoto)
        if nome is None or self.orcamento is None:
            return None
        return self._motivo(nome, op, remoto, nbytes, amostra)

    def _registrar(self, nome: str | None, op: str, r: subprocess.CompletedProcess, nbytes: int = 0,
                   n_objetos: int = 0, amostra: bool = False) -> None:
        """A chamada aconteceu (deu certo ou não): o gasto conta. 'cap exceeded'/403 do provedor = esgotado hoje."""
        if nome is None or self.orcamento is None:
            return
        self.orcamento.registrar(nome, self._custo(nome, op, nbytes, n_objetos, amostra))
        if r.returncode != 0 and NUVENS["remotos"][nome].get("limites") and _RX_CAP.search(r.stderr or ""):
            self.orcamento.esgotar(nome, (r.stderr or "")[-300:])

    def pode_enviar(self, nome: str, nbytes: int, substitui: int = 0, alvo: str = "") -> str | None:
        """Consulta pura (não registra recusa): None = o upload cabe nos limites grátis de `nome`."""
        if self.orcamento is None or nome not in NUVENS.get("remotos", {}):
            return None
        return self._motivo(nome, "enviar", alvo, nbytes, False, substitui)

    # chamadas ---------------------------------------------------------------------------------------------
    def versao(self) -> str | None:
        r = self._run(["version"], timeout=60)
        return (r.stdout or "").splitlines()[0].strip() if r.returncode == 0 and r.stdout else None

    def medir_uso(self, nome: str) -> dict | None:
        """Uso REAL do remoto: `rclone about` (quando o provedor responde) ou `rclone size` da raiz."""
        cfg = NUVENS["remotos"].get(nome)
        if not cfg:
            return None
        raiz = cfg["raiz"]
        nome_, motivo = self._gate("medir", raiz)
        if motivo:
            return None
        if cfg.get("medir") == "about":
            r = self._run(["about", "--json", raiz], timeout=300)
            self._registrar(nome_, "medir", r)
            try:
                d = json.loads(r.stdout) if r.returncode == 0 else None
            except ValueError:
                d = None
            if not d or d.get("total") is None:
                return None
            usado = d["total"] - d["free"] if d.get("free") is not None else d.get("used", 0)
            return {"usado": float(usado), "total": float(d["total"]), "como": "about"}
        # 16/12/2026: no B2 a sobrescrita guarda a versão anterior e o `size` comum não a vê — 26 versões do
        # índice (2,45 GB) passaram o teto de 10 GB com 7,43 GB visíveis; `medir_flags` conta o que o provedor cobra
        flags = [str(x) for x in cfg.get("medir_flags") or []]
        r = self._run(["size", "--json", *flags, raiz], timeout=1800)
        try:
            d = json.loads(r.stdout) if r.returncode == 0 else None
        except ValueError:
            d = None
        self._registrar(nome_, "medir", r, n_objetos=int((d or {}).get("count", 0)))
        if not d:
            return None
        return {"usado": float(d.get("bytes", 0)), "objetos": int(d.get("count", 0)), "como": "size"}

    def enviar(self, local: Path, remoto: str, substitui: int = 0, sem_comparar: bool = False) -> tuple[bool, str]:
        """`sem_comparar`: só para quem confere o hash do destino logo depois. Em disco local o `--checksum` relê a cópia antiga
        inteira antes de gravar e a nova depois (28/12/2026: 2,6 GB do índice a 1,4 MB/s no HD2 ocupado seguraram o zelador 20 min)."""
        n = Path(local).stat().st_size
        nome, motivo = self._gate("enviar", remoto, n, substitui=substitui)
        if motivo:
            return False, motivo
        self._esquecer_pasta(remoto)
        compara = ["--ignore-times", "--ignore-checksum"] if sem_comparar else ["--checksum"]
        r = self._run(["copyto", *compara, *_flags_envio(nome), str(local), remoto])
        self._registrar(nome, "enviar", r, n)
        if r.returncode == 0 and nome and self.orcamento:
            self.orcamento.somar_uso(nome, n - substitui)
        return r.returncode == 0, (r.stderr or "")[-500:]

    def baixar(self, remoto: str, local: Path, nbytes: int = 0, amostra: bool = False) -> tuple[bool, str]:
        nome, motivo = self._gate("baixar", remoto, nbytes, amostra=amostra)
        if motivo:
            return False, motivo
        r = self._run(["copyto", remoto, str(local)])
        real = Path(local).stat().st_size if Path(local).exists() else 0
        self._registrar(nome, "baixar", r, max(real, nbytes), amostra=amostra)
        if r.returncode == 0 and not Path(local).exists():
            # HEAD recusado (B2 com a Classe B do dia esgotada): o rclone toma a origem por «diretório» vazio e sai 0
            # sem gravar nada (medido 5/12/2026) — sair 0 não é prova de download
            return False, SEM_ARQUIVO
        return r.returncode == 0, (r.stderr or "")[-500:]

    def baixar_membros(self, remoto: str, nomes: list[str], local: Path) -> bool:
        """Só os membros pedidos de um pacote .tar que mora no HD de outra máquina: o `tar` de lá lê o pacote no disco dele e
        manda um tar pequeno. 27/12/2026: cada documento lido fora do it-campo trazia o pacote inteiro (282 MB para usar
        369 KB) pelo Wi-Fi da casa do dono («Ta usando tudo da casa»). False = não deu; quem chama confere o md5 de cada um."""
        nome = nome_remoto(remoto) or ""
        lote = _no_hd_de_casa(nome)
        filtro = NUVENS["remotos"].get(nome, {}).get("filtro_na_vm") or {}
        filtro = filtro if maquina() in filtro.get("so_no", []) else {}
        pastas = sorted(set(nomes))                       # nome a nome; a pasta inteira só quando a lista não cabe no comando
        if len(pastas) > 20 and sum(map(len, pastas)) > 6000:
            pastas = sorted({f"{n.rsplit('/', 1)[0]}/*" if "/" in n else n for n in nomes})
        if not (remoto.endswith(".tar") and (lote or filtro) and pastas and len({n.rsplit("/", 1)[0] for n in pastas}) <= 20):
            return False
        if not lote:
            return self._membros_pela_vm(remoto, pastas, local, filtro)
        alvo = lote["raiz"].rstrip("\\") + "\\" + remoto.split(":", 1)[1].strip("/").replace("/", "\\")
        if any(re.search(r"[^\w./*\\: -]", x) for x in [alvo, *pastas]) or self._gate("baixar", remoto, 0)[1]:
            return False                                           # nome com aspas, cifrão ou curinga não vai para o shell de lá
        pedido = "tar -cf - " + " ".join(f"--include '{x}'" for x in pastas) + f" '@{alvo}'"
        try:
            with open(local, "wb") as f:
                q = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=30", lote["ssh"], pedido], stdout=f,
                                   stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return q.returncode == 0 and tarfile.is_tarfile(local)

    def _membros_pela_vm(self, remoto: str, pastas: list[str], local: Path, filtro: dict) -> bool:
        """O it-campo pede a uma VM que leia o pacote da nuvem e mande só os membros. 27/12/2026: quatro `confirmar_ocr`
        passavam de 30 min baixando do Drive, pelo Wi-Fi da casa, o pacote inteiro; pela VM são 14 a 24 s."""
        if any(re.search(r"[^\w./*: -]", x) for x in [remoto, *pastas]) or self._gate("baixar", remoto, 0)[1]:
            return False
        pedido = (f"set -o pipefail; {filtro['rclone']} cat {shlex.quote(remoto)} | python3 -I -c {shlex.quote(_SO_OS_MEMBROS)} "
                  + " ".join(shlex.quote(x) for x in pastas))
        for vm in filtro["ssh"]:
            try:
                with open(local, "wb") as f:
                    q = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=30", vm, pedido], stdout=f,
                                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=min(self.timeout, 900))
            except (OSError, subprocess.TimeoutExpired):
                continue
            if q.returncode == 0 and tarfile.is_tarfile(local):
                return True
        return False

    def copiar(self, origem: str, destino: str, nbytes: int) -> tuple[bool, str]:
        """Remoto → remoto (passa por esta máquina): orça a leitura na origem e a escrita no destino."""
        no, mo = self._gate("baixar", origem, nbytes)
        nd, md = (None, None) if mo else self._gate("enviar", destino, nbytes)
        if mo or md:
            return False, mo or md
        r = self._run(["copyto", "--checksum", *_flags_envio(nd), origem, destino])
        self._registrar(no, "baixar", r, nbytes)
        self._registrar(nd, "enviar", r, nbytes)
        if r.returncode == 0 and nd and self.orcamento:
            self.orcamento.somar_uso(nd, nbytes)
        return r.returncode == 0, (r.stderr or "")[-500:]

    def copiar_lote(self, origem: str, destino: str, itens: list[tuple[str, int]], extra: tuple[str, ...] = ()) -> tuple[bool, str]:
        """Remoto → remoto de MUITOS objetos num processo só (`copy --files-from`): o rclone resolve cada pasta
        do Drive uma vez (cópia avulsa = ~2 min por arquivo com o cliente OAuth compartilhado, medido 21/11).
        `itens` = [(caminho relativo à base, bytes)]. Orça a soma na origem e no destino. O rc não é prova: quem
        chama confere pela listagem."""
        no, nd = nome_remoto(origem), nome_remoto(destino)
        total = sum(n for _, n in itens)
        custos = {}
        for nome, op in ((no, "baixar"), (nd, "enviar")):
            if nome is None or self.orcamento is None:
                continue
            c: dict[str, float] = {}
            for _, n in itens:
                for k, v in self._custo(nome, op, n, 0, False).items():
                    c[k] = c.get(k, 0) + v
            motivo = self.orcamento.recusa(nome, c) or (self.orcamento.cabe(nome, total, self) if op == "enviar"
                                                        else None)
            if motivo:
                self.orcamento.recusas.append(f"copiar_lote {origem} → {destino}: {motivo}")
                return False, "RECUSADO pelo pré-voo (limite grátis): " + motivo
            custos[nome] = c
        with tempfile.NamedTemporaryFile("w", suffix=".lista", dir=_tmp_base(), delete=False) as f:
            f.write("\n".join(rel for rel, _ in itens) + "\n")
        try:
            # timeout pelo volume: o Drive com o cliente compartilhado fez ~1 MB/s em 21/11 (lote de 6,4 GB > 2 h)
            r = self._run(["copy", "--checksum", "--files-from-raw", f.name, "--transfers", "4", "--no-traverse",
                           *extra, origem, destino], timeout=max(self.timeout, int(total / 300_000)))
        finally:
            Path(f.name).unlink(missing_ok=True)
        for nome, c in custos.items():
            self.orcamento.registrar(nome, c)
            if r.returncode != 0 and NUVENS["remotos"][nome].get("limites") and _RX_CAP.search(r.stderr or ""):
                self.orcamento.esgotar(nome, (r.stderr or "")[-300:])
        if r.returncode == 0 and nd and self.orcamento:
            self.orcamento.somar_uso(nd, total)
        return r.returncode == 0, (r.stderr or "")[-500:]

    def stat(self, remoto: str) -> dict | None:
        """Objeto remoto (Size, Hashes) ou None se não existe/erro/recusado. Não confia no rc do envio."""
        self.sem_resposta = ""
        nome, motivo = self._gate("stat", remoto)
        if motivo:
            self.sem_resposta = motivo
            return None
        # remoto LOCAL (o HD do it-campo): o rclone calcularia todos os hashes (blake3, whirlpool…) — 607 s num pacote de
        # 1,67 GB, acima do prazo, e a cópia virava 'sumida' (2/12/2026). Só o md5, que é o que a conferência compara primeiro
        # (com o sha1 eram duas leituras: 25/12/2026, 3,1 GB inteiros no HD2 deram 'sumida' e o backup de 2 h recomeçou).
        local = NUVENS["remotos"].get(nome, {}).get("tipo") == "local"
        so, prazo = (["--hash-type", "md5"], 3600) if local else ([], 600)
        if self.pastas is not None:
            d = self._stat_em_lote(nome, remoto, so)
            if d is not None:
                return d
        r = self._run(["lsjson", "--stat", "--hash", *so, remoto], timeout=prazo)
        self._registrar(nome, "stat", r)
        try:
            d = json.loads(r.stdout or "null") if r.returncode == 0 else None
        except ValueError:
            d = None
        if isinstance(d, dict) and not d.get("IsDir"):
            return d
        return self._stat_pela_pasta(nome, remoto, so)

    # 25/12/2026: por que o último `stat` devolveu None sem PROVA de ausência (prazo, recusa, provedor fora); "" = a
    # listagem respondeu e o arquivo não está lá. Sem essa distinção 159 cópias inteiras ficaram «sumida» no índice.
    sem_resposta: str = ""

    # 12/12/2026 (MEDIDO na VM-2): reconferir cópia já enviada custava um `rclone` por arquivo — 121 arquivos em
    # 12 min contra o HD2 (sftp), e o ciclo gastava as 6 h só reconferindo, sem enviar nem liberar. Com `pastas`
    # ligado (o zelador liga por ciclo), a pasta-mãe é listada UMA vez com hash e os irmãos respondem da memória.
    # Só o que a listagem mostra vale; ausente ou pasta grande demais cai no stat individual (nunca «sumida» daqui).
    pastas: dict | None = None
    PASTA_LOTE_MAX = 2 << 30            # acima disto não lista com hash (em sftp o hash lê o arquivo inteiro)

    def _stat_em_lote(self, nome: str, remoto: str, so: list[str]) -> dict | None:
        pasta, _, arq = remoto.rpartition("/")
        if not pasta or not arq or pasta.endswith(":"):
            return None
        if pasta not in self.pastas:
            self.pastas[pasta] = None
            r = self._run(["lsjson", "--files-only", pasta], timeout=600)
            self._registrar(nome, "listar", r)
            try:
                itens = json.loads(r.stdout or "[]") if r.returncode == 0 else None
            except ValueError:
                itens = None
            if itens and sum(int(i.get("Size") or 0) for i in itens) <= self.PASTA_LOTE_MAX:
                lote = NUVENS["remotos"].get(nome, {}).get("hash_em_lote")
                if lote and maquina() not in lote.get("exceto_no", []):
                    self.pastas[pasta] = self._hash_da_pasta_por_ssh(lote, pasta, itens)
                    return (self.pastas[pasta] or {}).get(arq)
                r = self._run(["lsjson", "--files-only", "--hash", *so, pasta], timeout=1800)
                self._registrar(nome, "listar", r)
                try:
                    self.pastas[pasta] = ({i["Name"]: i for i in json.loads(r.stdout or "[]")}
                                          if r.returncode == 0 else None)
                except (ValueError, KeyError, TypeError):
                    self.pastas[pasta] = None
        return (self.pastas[pasta] or {}).get(arq)

    def _ssh(self, host: str, script: str, timeout: int = 1800) -> subprocess.CompletedProcess:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host,
                               "powershell -NoProfile -Command -"], input=script, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    def _hash_da_pasta_por_ssh(self, lote: dict, pasta: str, itens: list) -> dict | None:
        """HD do it-campo visto de fora por sftp: o rclone abre um ssh + PowerShell POR ARQUIVO para o hash (10 s cada,
        medido 12/12/2026); um comando só calcula o md5 da pasta inteira (196 arquivos em 10 s). Só entra o arquivo
        cujo nome e tamanho batem com a listagem do rclone — o resto fica para o stat individual."""
        rel = pasta.split(":", 1)[1].strip("/").replace("/", "\\")
        alvo = (lote["raiz"].rstrip("\\") + "\\" + rel).replace("'", "''")
        script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8\n"
                  f"Get-ChildItem -LiteralPath '{alvo}' -File | ForEach-Object {{ '{{0}}|{{1}}|{{2}}' -f "
                  "$_.Name,$_.Length,(Get-FileHash -Algorithm MD5 -LiteralPath $_.FullName).Hash }\n")
        try:
            r = self._ssh(lote["ssh"], script)
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode != 0:
            return None
        tam = {i.get("Name"): int(i.get("Size") or 0) for i in itens}
        res = {}
        for ln in (r.stdout or "").splitlines():
            n, _, resto = ln.strip().rpartition("|")
            n, _, bytes_ = n.rpartition("|")
            if n in tam and bytes_.isdigit() and int(bytes_) == tam[n] and re.fullmatch(r"[0-9A-Fa-f]{32}", resto):
                res[n] = {"Name": n, "Size": tam[n], "Hashes": {"md5": resto.lower()}}
        return res or None

    def _esquecer_pasta(self, remoto: str) -> None:
        if self.pastas is not None:
            self.pastas.pop(remoto.rpartition("/")[0], None)

    def _stat_pela_pasta(self, nome: str, remoto: str, so: list[str]) -> dict | None:
        """O `stat` de objeto no B2 é um HEAD (Classe B); com a cota do dia esgotada o B2 responde 403 e o rclone
        devolve um «diretório» de tamanho −1 — a cópia virava 'sumida' e o zelador da VM-1 abortava (5/12/2026,
        objeto presente na listagem). Antes de dizer que não existe, a listagem da pasta-mãe (outra classe)."""
        pasta, _, arq = remoto.rpartition("/")
        if not pasta or not arq or pasta.endswith(":"):
            return None
        # só ESTE arquivo: sem o filtro o HD2 calculava o hash da pasta inteira (dezenas de GB de backups)
        filtro = "/" + re.sub(r"([\\*?\[\]{}])", r"\\\1", arq)
        r = self._run(["lsjson", "--files-only", "--hash", *so, "--include", filtro, pasta], timeout=3600 if so else 600)
        self._registrar(nome, "listar", r)
        if r.returncode not in (0, 3, 4):
            self.sem_resposta = f"rclone rc={r.returncode}: {(r.stderr or '').strip()[-200:]}"
        try:
            itens = json.loads(r.stdout or "[]") if r.returncode == 0 else []
        except ValueError:
            self.sem_resposta = "listagem ilegível"
            return None
        achado = next((i for i in itens if isinstance(i, dict) and i.get("Name") == arq), None)
        # 3 e 4 (pasta e arquivo inexistentes) e a listagem vazia são também o que se vê com o disco desmontado: só provam
        # ausência se a raiz do destino responder com conteúdo (25/12/2026)
        if achado is None and not self.sem_resposta and not self.raiz_responde(remoto):
            self.sem_resposta = f"a raiz de {nome_remoto(remoto) or remoto} não respondeu ou está vazia"
        return achado

    def raiz_responde(self, remoto: str) -> bool:
        """A raiz do destino de `remoto` está lá e tem conteúdo? Uma ida por destino, guardada por RAIZ_VALE_S."""
        nome = nome_remoto(remoto)
        raiz = (NUVENS["remotos"].get(nome or "") or {}).get("raiz")
        if not raiz:
            return False
        viva, quando = self.raizes.get(nome, (False, None))
        if quando is None or time.monotonic() - quando >= RAIZ_VALE_S:
            if self.pode("acessivel", raiz) is not None:
                return False
            r = self._run(["lsf", "--max-depth", "1", *_flags_sonda(nome), raiz], timeout=300)
            self._registrar(nome, "acessivel", r)
            viva = r.returncode == 0 and bool((r.stdout or "").strip())
            self.raizes[nome] = (viva, time.monotonic())
        return viva

    def hash_baixando(self, remoto: str, tipo: str = "md5", nbytes: int = 0) -> str | None:
        nome, motivo = self._gate("hash_baixando", remoto, nbytes)
        if motivo:
            return None
        r = self._run(["hashsum", tipo, "--download", remoto], timeout=7200)
        self._registrar(nome, "hash_baixando", r, nbytes)
        if r.returncode != 0 or not r.stdout.strip():
            return None
        return r.stdout.split()[0].lower()

    def apagar(self, remoto: str, extra: tuple[str, ...] = ()) -> tuple[bool, str]:
        nome, motivo = self._gate("apagar", remoto)
        if motivo:
            return False, motivo
        self._esquecer_pasta(remoto)
        # 16/12/2026: no MEGA o apagado ia para a lixeira e seguia na cota (16 GB de backups podados a 97,7%);
        # `apagar_flags` do remoto (ex.: --mega-hard-delete) faz a retenção devolver o espaço de verdade.
        flags = [str(x) for x in (NUVENS["remotos"].get(nome_remoto(remoto) or "", {}).get("apagar_flags") or [])]
        r = self._run(["deletefile", *flags, *extra, remoto], timeout=600)
        self._registrar(nome, "apagar", r)
        return r.returncode == 0, (r.stderr or "")[-500:]

    def apagar_lote(self, base: str, rels: list[str], extra: tuple[str, ...] = ()) -> tuple[bool, str]:
        """Apaga de `base` só os caminhos dados, num processo só (28/12/2026: um rclone por arquivo levaria dias em 57 mil). O que já
        não existe é ignorado, então repetir um lote que caiu no meio é seguro. Lista vazia nunca chega ao rclone."""
        rels = [r for r in rels if r and "\n" not in r]
        nome = nome_remoto(base)
        if not rels or nome is None:
            return False, "nada a apagar: lista vazia ou remoto fora da config"
        custo = {k: v * len(rels) for k, v in self._custo(nome, "apagar", 0, 0, False).items()}
        if self.orcamento and (motivo := self.orcamento.recusa(nome, custo)):
            return False, "RECUSADO pelo pré-voo (limite grátis): " + motivo
        for r in rels:
            self._esquecer_pasta(f"{base}/{r}")
        flags = [str(x) for x in (NUVENS["remotos"][nome].get("apagar_flags") or [])]
        with tempfile.NamedTemporaryFile("w", suffix=".lista", dir=_tmp_base(), delete=False) as f:
            f.write("\n".join(rels) + "\n")
        try:
            r = self._run(["delete", "--files-from-raw", f.name, "--no-traverse", *flags, *extra, base])
        finally:
            Path(f.name).unlink(missing_ok=True)
        if self.orcamento:
            self.orcamento.registrar(nome, custo)
        return r.returncode == 0, (r.stderr or "")[-500:]

    def limpar_versoes(self, base: str) -> tuple[bool, str]:
        """Apaga as versões ANTIGAS sob `base` (a atual fica): `rclone cleanup`, que no B2 tira as versões ocultas.
        Só para o que é regravado no mesmo nome (o índice exportado a cada ciclo)."""
        nome, motivo = self._gate("listar", base)
        if motivo:
            return False, motivo
        r = self._run(["cleanup", base], timeout=1800)
        self._registrar(nome, "listar", r)
        return r.returncode == 0, (r.stderr or "")[-500:]

    def listar(self, base: str, hash: bool = True) -> list[dict] | None:
        self.sem_resposta = ""
        nome, motivo = self._gate("listar", base)
        if motivo:
            self.sem_resposta = motivo
            return None
        r = self._run(["lsjson", "-R", "--files-only", *(["--hash"] if hash else []), base], timeout=7200)
        try:
            itens = json.loads(r.stdout or "[]") if r.returncode == 0 else None
        except ValueError:
            itens = None
        if itens is None:
            self.sem_resposta = f"rclone rc={r.returncode}: {(r.stderr or 'listagem ilegível').strip()[-200:]}"
        self._registrar(nome, "listar", r, n_objetos=len(itens or []))
        return itens

    def acessivel(self, base: str) -> bool:
        nome, motivo = self._gate("acessivel", base)
        if motivo:
            return False
        r = self._run(["lsf", "--max-depth", "1", *_flags_sonda(nome_remoto(base)), base], timeout=300)
        self._registrar(nome, "acessivel", r)
        if r.returncode == 0 or "directory not found" not in (r.stderr or ""):
            return r.returncode == 0
        # nuvem nova ainda sem a pasta serve de destino; disco local cuja raiz não aparece está desmontado, e o envio
        # gravaria no ponto de montagem
        return (NUVENS["remotos"].get(nome_remoto(base) or "") or {}).get("tipo") != "local" or self.raiz_responde(base)


def _flags_sonda(nome: str | None) -> list[str]:
    """Disco de outra máquina nossa: ligado, responde em segundos; desligado, não adianta insistir. As nuvens mantêm as tentativas."""
    if nome and NUVENS["remotos"].get(nome, {}).get("tipo") == "local":
        return ["--retries", "1", "--low-level-retries", "2", "--contimeout", "15s"]
    return []


def _flags_envio(nome: str | None) -> list[str]:
    """Flags de envio por tipo de remoto. Drive: pedaço de 256 MB. Com o padrão (8 MB) o backup de 2,9 GB virava
    ~360 PUTs e o Google respondia 429 «Sorry…» na finalização (o envio subia inteiro e o rclone recomeçava; 3
    tentativas falharam em 10/12/2026). Com 512 MB: 6 PUTs, 1 min 48 s, sem 429 (medido 10/12/2026). Mas o rclone
    segura até 2 pedaços na RAM: com 512 MB chegava a 1.007 MB e morria no teto de 1 GB do job (28/12/2026, 4 vezes
    num dia, sem backup). 256 MB = 13 PUTs e metade da memória."""
    if nome and NUVENS["remotos"].get(nome, {}).get("tipo") == "drive":
        return ["--drive-chunk-size", "256M"]
    return []


def url(destino: str, chave: str) -> str:
    return f"{DESTINOS[destino]}/{chave}"


def tamanho_confere(destino: str, listado, real: int) -> bool:
    """Tamanho da listagem = real. Remoto com `tamanho_listado_confiavel: false` não reprova aqui: lá só o hash
    BAIXADO prova a cópia (ver conferir_copia)."""
    if not NUVENS["remotos"].get(destino, {}).get("tamanho_listado_confiavel", True):
        return True
    return int(listado if listado is not None else -1) == int(real)


def conferir_copia(rc: Rclone, destino: str, chave: str, bytes_: int, md5: str, sha1: str,
                   permitir_download: bool = True, remoto: str = "") -> tuple[str, str, str]:
    """('ok'|'sumida'|'nao_conferida'|'divergente'|'sem_hash', hash_tipo, detalhe). Só 'ok' conta como cópia.

    'nao_conferida' = o provedor não respondeu (prazo, limite do dia, rede): não prova que a cópia sumiu.
    `remoto`: o endereço gravado no índice, quando não é o canônico (cópia reapontada por `reapontar_repetidos`).

    Exige: o objeto EXISTE na listagem, o tamanho bate e um hash forte bate. Um `rclone` que devolve 0 sem
    o arquivo estar lá cai em 'sumida' — o rc do envio nunca é prova.
    """
    u = remoto or url(destino, chave)
    st = rc.stat(u)
    if st is None and rc.sem_resposta:
        return "nao_conferida", "", f"{u}: {rc.sem_resposta}"
    if st is None:
        return "sumida", "", f"não listado em {u}"
    if not tamanho_confere(destino, st.get("Size"), bytes_):
        return "divergente", "", f"tamanho {st.get('Size')} ≠ {bytes_}"
    hs = {k.lower(): (v or "").lower() for k, v in (st.get("Hashes") or {}).items()}
    if hs.get("md5"):
        return ("ok", "md5", "") if hs["md5"] == md5 else ("divergente", "md5", f"md5 {hs['md5']} ≠ {md5}")
    if hs.get("sha1"):
        return ("ok", "sha1", "") if hs["sha1"] == sha1 else ("divergente", "sha1", f"sha1 {hs['sha1']} ≠ {sha1}")
    if not permitir_download:
        return "sem_hash", "", "remoto sem hash"
    h = rc.hash_baixando(u, "md5", nbytes=int(bytes_))
    if h is None:
        return "sem_hash", "", "hash por download falhou"
    return ("ok", "md5-download", "") if h == md5 else ("divergente", "md5-download", f"{h} ≠ {md5}")


# ── unidades: arquivo único ou pacote de pasta ──────────────────────────────────────────────────────────
@dataclass
class Membro:
    caminho: Path          # onde está agora
    original: Path         # caminho lógico original (o que o JFN procura)
    nome: str              # nome dentro do pacote ('' para arquivo único)
    bytes: int
    md5: str
    mtime: float


@dataclass
class Unidade:
    chave: str
    origem: str
    tipo: str              # 'arquivo' | 'pacote'
    classe: str
    arquivo: Path          # o que sobe (o próprio arquivo, ou o .tar temporário)
    membros: list[Membro]
    bytes: int = 0
    md5: str = ""
    sha1: str = ""
    assinatura: str = ""   # nome+tamanho+mtime de cada membro: pasta igual não sobe de novo

    @property
    def natureza(self) -> str:
        return CLASSES[self.classe]


def chave_de(original: Path, maq: str) -> str:
    try:
        rel = original.resolve(strict=False).relative_to(HOME)
    except ValueError:
        rel = Path(str(original).lstrip("/"))
    return f"{maq}/{rel.as_posix()}"


def unidade_arquivo(p: Path, classe: str, original: Path | None = None, maq: str | None = None) -> Unidade:
    maq = maq or maquina()
    original = original or p
    st = p.stat()
    md5, sha1 = hashes(p)
    m = Membro(p, original, "", st.st_size, md5, st.st_mtime)
    return Unidade(chave_de(original, maq), str(original), "arquivo", classe, p, [m], st.st_size, md5, sha1)


def unidade_pacote(pasta: Path, arquivos: list[Path], classe: str, tmpdir: Path, ciclo: str,
                   original_de=None, maq: str | None = None, sufixo: str = "", gz: bool = False) -> Unidade:
    """Empacota (tar sem compressão: PDF/JPG já são comprimidos) para não subir 100 mil objetos pequenos. `gz` é para
    texto: 31,8 MB viraram 6,6 MB em 2,5 s (medido na VM-2, 26/12/2026); quem lê abre os dois do mesmo jeito."""
    maq = maq or maquina()
    original_de = original_de or (lambda p: p)
    orig_pasta = original_de(pasta)
    base_chave = chave_de(orig_pasta, maq) + (f"__lote_{sufixo}" if sufixo else "")   # lote: vários pacotes por raiz
    tmpdir.mkdir(parents=True, exist_ok=True)
    tar_path = tmpdir / (re.sub(r"[^A-Za-z0-9_.-]", "_", base_chave)[-170:] + f"__{ciclo}.tar")
    membros = []
    with tarfile.open(tar_path, "w:gz" if gz else "w", format=tarfile.PAX_FORMAT) as tf:
        for f in sorted(arquivos):
            st = f.stat()
            md5, _ = hashes(f)
            nome = f.relative_to(pasta).as_posix()
            tf.add(str(f), arcname=nome, recursive=False)
            membros.append(Membro(f, original_de(f), nome, st.st_size, md5, st.st_mtime))
    md5, sha1 = hashes(tar_path)
    # chave estável pelo CONTEÚDO: reenviar uma pasta que não mudou sobrescreve o mesmo objeto (sem duplicar)
    chave = f"{base_chave}__{md5[:12]}.tar{'.gz' if gz else ''}"
    return Unidade(chave, str(orig_pasta), "pacote", classe, tar_path, membros, tar_path.stat().st_size, md5, sha1)


def registrar_unidade(con: sqlite3.Connection, u: Unidade, ciclo: str) -> None:
    maq = u.chave.split("/", 1)[0]
    con.execute("INSERT OR REPLACE INTO unidades(chave, maquina, origem, tipo, classe, natureza, processo, cnpj, "
                "bytes, md5, sha1, n_membros, criado_em, ciclo, assinatura) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (u.chave, maq, u.origem, u.tipo, u.classe, u.natureza, processo_de(u.origem),
                 cnpj_de(u.origem), u.bytes, u.md5, u.sha1, len(u.membros), agora(), ciclo, u.assinatura))
    con.executemany("INSERT OR REPLACE INTO membros VALUES(?,?,?,?,?,?,?,?,NULL)",
                    [(maq, str(m.original), u.chave, m.nome, m.bytes, m.md5, processo_de(str(m.original)),
                      cnpj_de(str(m.original))) for m in u.membros])
    con.commit()


def _enviar_a(con: sqlite3.Connection, rc: Rclone, u: Unidade, d: str, ciclo: str, substitui: int = 0) -> str:
    journal(con, "enviar", u.chave, d, ciclo)
    ok, err = rc.enviar(u.arquivo, url(d, u.chave), substitui=substitui) if substitui else \
        rc.enviar(u.arquivo, url(d, u.chave))
    if not ok and err.startswith("RECUSADO"):
        journal(con, "recusado", u.chave, f"{d}: {err}", ciclo)
        return "recusado"
    status, htipo, det = conferir_copia(rc, d, u.chave, u.bytes, u.md5, u.sha1)
    if not ok and status == "ok":
        det = f"rclone rc≠0 mas cópia conferida: {err[-200:]}"
    elif not ok:
        det = f"rclone falhou: {err[-300:]} | {det}"
    con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (u.chave, d, url(d, u.chave), status, htipo, u.md5 if htipo.startswith("md5") else u.sha1,
                 u.bytes, agora(), agora(), ciclo if status == "ok" else None, det))
    con.commit()
    return status


def _chave_sem_gravar_por_cima(con: sqlite3.Connection, u: Unidade) -> str:
    """O mesmo caminho com OUTRO conteúdo, e o anterior já apagado do disco: a cópia na nuvem é a única dele, e o novo ganha a
    própria chave (o pacote já tem o conteúdo na chave). 31/12/2026: a árvore do SEI foi renumerada, o `374.html` novo tomou o
    lugar do antigo no HD2 e no índice. Arquivo vivo que só mudou de versão (backup, banco) segue substituindo."""
    if u.tipo != "arquivo" or con.execute(
            "SELECT 1 FROM unidades a JOIN membros m USING(chave) WHERE a.chave = ? AND a.md5 <> ? AND m.local_apagado_em IS NOT NULL "
            "LIMIT 1", (u.chave, u.md5)).fetchone() is None:
        return u.chave
    pasta, _, nome = u.chave.rpartition("/")
    p = Path(nome)
    return f"{pasta}/{p.stem}__{u.md5[:12]}{p.suffix}"


def enviar_unidade(con: sqlite3.Connection, rc: Rclone, u: Unidade, ciclo: str,
                   destinos: tuple[str, ...] | None = None) -> dict[str, str]:
    """Sobe a unidade e confere cada cópia NESTE ciclo. Devolve {destino: status}.

    Sem `destinos`: segue as VAGAS da política — vaga de um remoto só sobe nele; vaga com alternativas
    (a 2ª cópia do insubstituível) tenta, na ordem da config, o primeiro remoto que o pré-voo aceita (limite
    grátis de armazenamento e de operações); se ele falhar, o próximo. Nenhum coube → '<a|b|c>': 'recusado'."""
    u.chave = _chave_sem_gravar_por_cima(con, u)
    registrar_unidade(con, u, ciclo)
    res: dict[str, str] = {}
    if destinos:
        for d in destinos:
            res[d] = _enviar_a(con, rc, u, d, ciclo)
        return res
    for vaga in POLITICA[u.natureza]:
        if len(vaga) == 1:
            res[vaga[0]] = _enviar_a(con, rc, u, vaga[0], ciclo)
            continue
        fora, fora_do_ar = getattr(rc, "desistidos", None), []
        for d in vaga:
            if fora is not None and d in fora:   # inacessível no pré-voo ou 3 envios seguidos falhos: não insiste
                continue
            if _dono_fora(d):                    # HD de máquina desligada: vai direto ao próximo, sem gastar 3 envios
                fora_do_ar.append(d)
                continue
            if rc.pode_enviar(d, u.bytes, alvo=url(d, u.chave)) is not None:
                continue
            res[d] = _enviar_a(con, rc, u, d, ciclo)
            if res[d] == "ok":
                if fora is not None:
                    rc.falhas_seguidas.pop(d, None)
                break
            if fora is not None and res[d] != "recusado":
                rc.falhas_seguidas[d] = rc.falhas_seguidas.get(d, 0) + 1
                if rc.falhas_seguidas[d] >= 3:
                    fora.add(d)
                    journal(con, "destino_fora", d, "3 envios seguidos falharam: o resto do ciclo vai ao próximo "
                                                    "da lista", ciclo)
        else:
            if not any(res.get(d) == "ok" for d in vaga):
                motivos = "; ".join(f"{d}: " + ("máquina desligada" if d in fora_do_ar else "fora neste ciclo" if fora is not None and d in fora else
                                                str(rc.pode_enviar(d, u.bytes, alvo=url(d, u.chave))))
                                    for d in vaga if d not in res)
                journal(con, "recusado", u.chave, f"nenhum remoto da vaga {vaga} coube: {motivos}", ciclo)
                if rc.orcamento is not None:
                    rc.orcamento.recusas.append(f"enviar {u.chave}: nenhum de {'|'.join(vaga)} coube — {motivos}")
                res["|".join(vaga)] = "recusado"
    return res


def repassar(con: sqlite3.Connection, rc: Rclone, chave: str, destino: str) -> str:
    """Leva ao `destino` a unidade que já está 'ok' no HD do nó de `repasse` (config do remoto), enviada POR AQUELE nó: o
    Google recusa o arquivo grande que sai do IP da nuvem. Quem confere o md5 é esta máquina, pela listagem do destino."""
    cfg = NUVENS["remotos"][destino].get("repasse")
    c = {r["destino"]: r for r in con.execute("SELECT * FROM copias WHERE chave=?", (chave,))}
    u = con.execute("SELECT bytes, md5, sha1 FROM unidades WHERE chave=?", (chave,)).fetchone()
    if destino in c and c[destino]["status"] == "ok":
        return "ok"
    if not cfg or not u or cfg["de"] not in c or c[cfg["de"]]["status"] != "ok":
        return "sem_origem"
    de, para = url(cfg["de"], chave), url(destino, chave)
    if not re.fullmatch(r"[\w:./-]+", de + para):          # vai na linha de comando do outro nó
        return "chave_invalida"
    if rc.pode_enviar(destino, u["bytes"], alvo=para) is not None:
        return "recusado"
    ciclo = time.strftime("repassar-%Y%m%d-%H%M%S")
    journal(con, "enviar", chave, f"{destino} por {cfg['ssh']}", ciclo)
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", cfg["ssh"],
                            " ".join(["wsl", "-e", "nice", cfg["rclone"], "copyto", "--checksum", *rc.extra, *_flags_envio(destino),
                                      de, para])], capture_output=True, text=True, errors="replace", timeout=5400)
        err = (r.stderr or "")[-300:] if r.returncode else ""
    except (OSError, subprocess.SubprocessError) as e:
        err = str(e)[-300:]
    status, htipo, det = conferir_copia(rc, destino, chave, u["bytes"], u["md5"], u["sha1"], permitir_download=False)
    con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (chave, destino, para, status, htipo, u["md5"] if htipo.startswith("md5") else u["sha1"], u["bytes"], agora(),
                 agora(), ciclo if status == "ok" else None, "" if status == "ok" else f"repasse por {cfg['ssh']}: {err} | {det}"))
    con.commit()
    return status


def copias_ok(res: dict[str, str]) -> set[str]:
    return {d for d, s in res.items() if s == "ok"}


def assinatura_de(arquivos: list[Path], base: Path) -> str:
    h = hashlib.sha1(f"{base}\n".encode())     # o caminho da pasta entra: pastas gêmeas não se confundem
    for f in sorted(arquivos):
        st = f.stat()
        h.update(f"{f.relative_to(base).as_posix()}\t{st.st_size}\t{int(st.st_mtime)}\n".encode())
    return h.hexdigest()


def ja_na_nuvem(con: sqlite3.Connection, assinatura: str) -> bool:
    """Mesma pasta (mesma assinatura) já guardada com TODAS as cópias da política 'ok'."""
    for r in con.execute("SELECT chave, natureza FROM unidades WHERE assinatura=?", (assinatura,)).fetchall():
        # 'movida' = saiu da nuvem para o HD2 (`nuvens_para_hd2`): a vaga dela está cumprida, não é para subir de novo
        oks = {c["destino"] for c in con.execute("SELECT destino FROM copias WHERE chave=? AND status IN ('ok','movida')",
                                                 (r["chave"],))}
        if vagas_satisfeitas(r["natureza"], oks):
            return True
    return False


# ── o mesmo conteúdo não sobe duas vezes; o defeituoso não passa por bom ─────────────────────────────────────
# 12/12/2026 MEDIDO nos 3 índices: 59,7 GB de 290,8 GB guardados (20,5%) eram conteúdo repetido — a mesma íntegra
# capturada por várias sessões e nós, cada cópia empacotada e enviada de novo. A pasta igual já não subia
# (`assinatura`), mas o ARQUIVO igual em outra pasta ou outra máquina subia.
def pdf_defeito(p: Path) -> str | None:
    """None = PDF inteiro; senão o defeito: vazio, sem cabeçalho (página de erro salva como PDF) ou sem o fim
    (download cortado). Só a estrutura — não abre o documento."""
    n = p.stat().st_size
    if n == 0:
        return "vazio"
    with p.open("rb") as h:
        ini = h.read(1024)
        h.seek(max(0, n - 8192))
        fim = h.read()
    if b"%PDF-" not in ini:
        return "sem cabeçalho de PDF"
    return None if b"%%EOF" in fim else "sem o fim do PDF (parcial)"


PARTIAL_VELHO_S = 6 * 3600


def indices_alheios() -> list[sqlite3.Connection]:
    """Os índices das outras máquinas já sincronizados, só para leitura."""
    proprio = caminho_indice().resolve()
    return [_abrir_copia(db) for db in bancos() if db.resolve() != proprio]


_COLS_UNIDADE = ("chave", "maquina", "origem", "tipo", "classe", "natureza", "processo", "cnpj", "bytes", "md5", "sha1",
                 "n_membros", "criado_em", "ciclo", "assinatura")


def conteudo_guardado(con: sqlite3.Connection, md5: str, nbytes: int, natureza: str, alheios=()) -> dict | None:
    """O mesmo conteúdo (md5 + tamanho) já guardado, por esta máquina ou por outra, numa unidade da mesma natureza
    cujas cópias `ok` cumprem a política. Quem chama ainda RECONFERE a cópia no ciclo antes de apagar o local."""
    if not md5 or nbytes <= 0:
        return None
    for c in (con, *alheios):
        try:
            achado = _guardado_em(c, md5, nbytes, natureza)
        except sqlite3.DatabaseError as e:
            if c is con:
                raise
            print(f"aviso: índice de outra máquina ilegível ({e}); sem ele, o arquivo é guardado de novo", flush=True)
            continue
        if achado:
            return {**achado, "local": c is con}
    return None


def _guardado_em(c: sqlite3.Connection, md5: str, nbytes: int, natureza: str) -> dict | None:
    for m in c.execute("SELECT chave, nome FROM membros WHERE md5=? AND bytes=?", (md5, nbytes)).fetchall():
        u = c.execute("SELECT * FROM unidades WHERE chave=?", (m["chave"],)).fetchone()
        if u is None or u["natureza"] != natureza:
            continue
        cps = c.execute("SELECT * FROM copias WHERE chave=? AND status='ok'", (m["chave"],)).fetchall()
        if vagas_satisfeitas(natureza, {x["destino"] for x in cps}):
            return {"unidade": {k: u[k] for k in u.keys()}, "copias": [tuple(x) for x in cps], "nome": m["nome"]}
    return None


def adotar(con: sqlite3.Connection, achado: dict, m: Membro, maq: str | None = None) -> Unidade:
    """Registra NESTE índice que o arquivo `m` é o membro `achado['nome']` de uma unidade já guardada (a unidade e as
    cópias de outra máquina entram junto: o índice local responde sozinho por `obter`). Nada sobe."""
    u = achado["unidade"]
    if not achado["local"]:
        con.execute(f"INSERT OR IGNORE INTO unidades({', '.join(_COLS_UNIDADE)}) VALUES({','.join('?' * 15)})",
                    tuple(u.get(k) for k in _COLS_UNIDADE))
        con.executemany("INSERT OR IGNORE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)", achado["copias"])
    con.execute("INSERT OR REPLACE INTO membros VALUES(?,?,?,?,?,?,?,?,NULL)",
                (maq or maquina(), str(m.original), u["chave"], achado["nome"], m.bytes, m.md5,
                 processo_de(str(m.original)), cnpj_de(str(m.original))))
    con.commit()
    return Unidade(u["chave"], u["origem"], u["tipo"], u["classe"], Path(""),
                   [Membro(m.caminho, m.original, achado["nome"], m.bytes, m.md5, m.mtime)], int(u["bytes"] or 0),
                   u["md5"] or "", u["sha1"] or "", u.get("assinatura") or "")


def desadotar(con: sqlite3.Connection, chave: str, m: Membro, maq: str | None = None) -> None:
    con.execute("DELETE FROM membros WHERE maquina=? AND caminho=? AND chave=? AND local_apagado_em IS NULL",
                (maq or maquina(), str(m.original), chave))
    con.commit()


def unidade_do_indice(con: sqlite3.Connection, assinatura: str, arquivos: list[Path], base: Path,
                      original_de=None) -> Unidade | None:
    """Pasta/arquivo que JÁ subiu (mesma assinatura): remonta a Unidade pelo índice, sem empacotar nem subir de
    novo — o ciclo só reconfere as cópias (o que vale para apagar é a conferência DESTE ciclo)."""
    original_de = original_de or (lambda p: p)
    r = con.execute("SELECT * FROM unidades WHERE assinatura=? ORDER BY criado_em DESC LIMIT 1",
                    (assinatura,)).fetchone()
    if r is None:
        return None
    por_nome = {m["nome"]: m for m in con.execute("SELECT * FROM membros WHERE chave=?", (r["chave"],))}
    membros = []
    for f in arquivos:
        nome = "" if r["tipo"] == "arquivo" else f.relative_to(base).as_posix()
        m = por_nome.get(nome)
        if m is None:
            return None
        st = f.stat()
        membros.append(Membro(f, original_de(f), nome, int(m["bytes"]), m["md5"], st.st_mtime))
    if len(membros) != len(por_nome):
        return None
    return Unidade(r["chave"], r["origem"], r["tipo"], r["classe"], Path(""), membros, int(r["bytes"]),
                   r["md5"], r["sha1"], assinatura)


def reconferir_unidade(con: sqlite3.Connection, rc: Rclone, u: Unidade, ciclo: str) -> dict[str, str]:
    """Reconfere, NESTE ciclo, as cópias que o índice diz existir (vaga de um remoto só: sempre). Vaga com
    alternativas satisfeita na primeira 'ok' — não gasta operação das outras. Quem decide é `vagas_satisfeitas`."""
    res = {}
    tem = {c["destino"]: c["url"] for c in con.execute("SELECT destino, url FROM copias WHERE chave=?", (u.chave,))}
    alvos = []
    for vaga in POLITICA[u.natureza]:
        alvos += list(vaga) if len(vaga) == 1 else [d for d in vaga if d in tem]
    for d in alvos:
        if any(res.get(o) == "ok" for v in POLITICA[u.natureza] if d in v and len(v) > 1 for o in v):
            continue
        onde_esta = tem.get(d) or url(d, u.chave)
        status, htipo, det = conferir_copia(rc, d, u.chave, u.bytes, u.md5, u.sha1, remoto=onde_esta)
        if status == "nao_conferida" and d in tem:      # sem resposta não rebaixa a cópia; e sem conferência nada é apagado
            res[d] = status
            continue
        con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (u.chave, d, onde_esta, status, htipo, u.md5 if htipo.startswith("md5") else u.sha1,
                     u.bytes, None, agora(), ciclo if status == "ok" else None, "reconferida: " + det))
        con.commit()
        res[d] = status
    return res


def copias_conferidas_no_ciclo(con: sqlite3.Connection, chave: str, ciclo: str) -> set[str]:
    rows = con.execute("SELECT destino FROM copias WHERE chave=? AND status='ok' AND ciclo_conferido=?",
                       (chave, ciclo)).fetchall()
    return {r["destino"] for r in rows}


def liberado_para_apagar(con: sqlite3.Connection, chave: str, ciclo: str) -> bool:
    """A trava central: TODA vaga da política com uma cópia conferida por hash NESTE ciclo (não em ciclo
    anterior)."""
    r = con.execute("SELECT natureza FROM unidades WHERE chave=?", (chave,)).fetchone()
    if not r or r["natureza"] not in POLITICA:
        return False
    pode = vagas_satisfeitas(r["natureza"], copias_conferidas_no_ciclo(con, chave, ciclo))
    if pode:
        indice_central.publicar_ja(con, maquina(), chave)
    return pode


def _liberado_pela_reserva(con: sqlite3.Connection, u: "Unidade", ciclo: str, reserva: str | None) -> bool:
    """A reserva conferida neste ciclo vale pelo principal; a 2ª vaga exige OUTRO remoto conferido (nunca ela mesma)."""
    if not reserva or u.natureza != "insubstituivel":
        return False
    conf = copias_conferidas_no_ciclo(con, u.chave, ciclo)
    resto = conf - {reserva}
    return reserva in conf and all(set(vaga) & resto for vaga in POLITICA["insubstituivel"][1:])


def guardar(arquivo: str | Path, classe: str, apagar_local: bool = False, rc: Rclone | None = None,
            con: sqlite3.Connection | None = None, reserva_principal: str | None = None) -> dict:
    """Porta para qualquer ferramenta: sobe um arquivo pela política da classe, confere, indexa.

    `apagar_local=True` só apaga se TODAS as cópias exigidas foram conferidas agora; o journal grava antes.
    `reserva_principal` (dono 15/12/2026, backup): se o principal recusar o envio (o Drive devolve a página de
    «tráfego incomum»), a cópia vai a este remoto e ele ocupa a vaga do principal NESTA geração — desde que outro
    remoto, distinto dele, tenha a 2ª cópia conferida. Sem isso o backup refazia o snapshot inteiro várias vezes.
    """
    if classe not in CLASSES:
        raise ValueError(f"classe desconhecida: {classe} (válidas: {', '.join(sorted(CLASSES))})")
    p = Path(arquivo)
    if not p.is_file() or p.is_symlink():
        raise ErroArmazenamento(f"não é arquivo regular: {p}")
    rc = rc or Rclone()
    con = con or conectar()
    ciclo = "guardar-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    u = unidade_arquivo(p, classe)
    res = enviar_unidade(con, rc, u, ciclo)
    principal = NUVENS["principal"]
    if (reserva_principal and reserva_principal != principal and u.natureza == "insubstituivel"
            and res.get(principal) != "ok" and res.get(reserva_principal) != "ok"):
        journal(con, "reserva_principal", u.chave, f"{principal}: {res.get(principal)} → {reserva_principal}", ciclo)
        res[reserva_principal] = _enviar_a(con, rc, u, reserva_principal, ciclo)
    apagado = False
    if apagar_local and (liberado_para_apagar(con, u.chave, ciclo)
                         or _liberado_pela_reserva(con, u, ciclo, reserva_principal)):
        if hashes(p)[0] == u.md5:
            journal(con, "apagar_local", str(p), f"cópias {sorted(res)}", ciclo)
            p.unlink()
            con.execute("UPDATE membros SET local_apagado_em=? WHERE chave=?", (agora(), u.chave))
            con.commit()
            apagado = True
    return {"chave": u.chave, "copias": res, "apagado": apagado}


# ── achar e trazer de volta ─────────────────────────────────────────────────────────────────────────────
def bancos() -> list[Path]:
    """O índice local e os das outras máquinas já sincronizados."""
    out = [caminho_indice()]
    d = dir_indices_outros()
    if d.is_dir():
        out += sorted(p for p in d.glob("*.db") if p.resolve() != out[0].resolve())
    return [p for p in out if p.exists()]


def indices_para(processos=(), chaves=(), md5s=()) -> list[Path]:
    """Onde procurar: o índice local e, do banco central, o que as outras máquinas guardaram do que se pede. Sem o banco, as
    cópias dos índices delas (que envelhecem: 28/12/2026, um dia e meio de atraso no it-campo)."""
    central = indice_central.recorte(maquina(), processos, chaves, md5s)
    return bancos() if central is None else [p for p in (caminho_indice(), central) if p.exists()]


def onde(consulta: str) -> list[dict]:
    """Por caminho (exato ou trecho), processo (070002/021988/2025 ou 070002_021988_2025) ou CNPJ."""
    proc = processo_de(consulta)
    cnpj = cnpj_de(consulta) if not proc else None
    out = []
    for db in (indices_para([proc]) if proc else bancos()):
        con = conectar(db)
        if proc:
            rows = con.execute("SELECT * FROM membros WHERE processo=? LIMIT 5000", (proc,)).fetchall()
        elif cnpj:
            rows = con.execute("SELECT * FROM membros WHERE cnpj=? LIMIT 5000", (cnpj,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM membros WHERE caminho=?", (consulta,)).fetchall() or \
                con.execute("SELECT * FROM membros WHERE caminho LIKE ? LIMIT 2000", (f"%{consulta}%",)).fetchall()
        for m in rows:
            cps = con.execute("SELECT destino, url, status, conferido_em FROM copias WHERE chave=?",
                              (m["chave"],)).fetchall()
            out.append({**dict(m), "indice": db.name, "copias": [dict(c) for c in cps]})
        # processo também nos externos (pacotes órfãos e manifestos têm o número no caminho, com _ no lugar da /);
        # CNPJ pelos 14 dígitos (as análises órfãs do R2 ficam em anexos/analises/<cnpj>/, 16/12/2026)
        trecho = proc.replace("/", "_") if proc else (cnpj or consulta)
        ext = con.execute("SELECT * FROM externos WHERE caminho_original LIKE ? LIMIT 500",
                          (f"%{trecho}%",)).fetchall()
        out += [{**dict(e), "indice": db.name, "externo": True} for e in ext]
        con.close()
    return out


def _onde_nos(consulta: str) -> list[dict]:
    """O que vive SÓ num nó (VM-1, VM-2, it-campo, HD): inventário de arquivos no PG (tools/inventario.py, dono
    29/11/2026). Sem o PG a busca diz que não consultou — nunca devolve «não existe» por ele."""
    try:
        from compliance_agent.aplicacao.estagios import fatos as E8
        from tools import inventario as INV
        con = E8._conectar_captura({})
    except (ImportError, OSError, RuntimeError, KeyError) as e:
        print(f"# inventário dos nós NÃO consultado ({type(e).__name__}: {e})", file=sys.stderr)
        return []
    try:
        rs = INV.buscar(con, consulta)
    finally:
        con.close()
    print(f"# {len(rs)} arquivo(s) no inventário dos nós", file=sys.stderr)
    return rs


def cache_frio() -> Path:
    return Path(os.environ.get("JFN_CACHE_FRIO", str(HOME / ".cache" / "jfn-frio")))


# Árvores em que o mesmo `data/...` é o MESMO documento em qualquer nó (captura SEI: processo/documento; quem lê confere o
# sha da versão). Fora delas (bancos, json de estado) o arquivo de outro nó com o mesmo nome é OUTRO arquivo.
ARVORES_ENTRE_NOS = ("data/sei_cache/", "data/sei_pdfs/", "data/sei_texto/", "data/sei_arquivo/")


def _relativo_ao_repo(p: Path) -> str | None:
    """`data/sei_.../x` de um caminho de qualquer nó (`/home/iterj/JFN-worker/data/sei_cache/x` → `data/sei_cache/x`);
    None fora de `ARVORES_ENTRE_NOS`."""
    partes = p.parts
    if "data" not in partes:
        return None
    rel = "/".join(partes[partes.index("data"):])
    return rel if rel.startswith(ARVORES_ENTRE_NOS) else None


TEXTOS = "data/sei_texto/"


def _e_texto(p: Path) -> bool:
    """Texto da esteira: o arquivo é REESCRITO no mesmo nome quando o documento é relido, então só a versão mais nova do
    índice serve, e quem chama nem sempre tem o sha para conferir."""
    return (_relativo_ao_repo(p) or "").startswith(TEXTOS)


INDICES_VELHOS_S = 6 * 3600


def indices_velhos(prazo: float = INDICES_VELHOS_S) -> bool:
    """Índices dos outros nós ausentes ou velhos E nenhuma tentativa de baixá-los nos últimos `prazo` segundos — a
    marca é gravada ANTES de baixar: download que falha não vira um download por arquivo ausente (nem N workers
    baixando juntos)."""
    d = dir_indices_outros()
    dbs = list(d.glob("*.db")) if d.is_dir() else []
    corte = time.time() - prazo
    if dbs and len(dbs) >= 2 and min(x.stat().st_mtime for x in dbs) >= corte:
        return False
    marca = d / ".tentativa"
    if marca.exists() and marca.stat().st_mtime >= corte:
        return False
    d.mkdir(parents=True, exist_ok=True)
    marca.touch()
    return True


def _dono_fora(destino: str) -> bool:
    """O remoto é o HD de outra máquina (HD2 no it-campo) e ela está desligada agora."""
    from compliance_agent import no_fora
    lote = NUVENS["remotos"].get(destino, {}).get("hash_em_lote") or {}
    return bool(lote.get("ssh")) and maquina() not in lote.get("exceto_no", []) and no_fora.fora(lote["ssh"])


def _urls_da_unidade(con: sqlite3.Connection, chave: str, nbytes: int, rc: Rclone) -> list[str]:
    """As cópias conferidas da unidade na ordem de download; nenhuma cabe no teto → só a 1ª (a recusa fica registrada)."""
    cps = {c["destino"]: c for c in con.execute("SELECT * FROM copias WHERE chave=? AND status='ok'", (chave,))}
    ordem = [cps[d]["url"] for d in PREFERENCIA_DOWNLOAD if d in cps and not _dono_fora(d)]
    return [u for u in ordem if rc.pode("baixar", u, nbytes) is None] or ordem[:1]


def _no_disco_local(url: str) -> Path | None:
    """O objeto do remoto, quando o disco dele está montado NESTA máquina (HD2 no it-campo): lê no lugar, sem copiar."""
    nome, _, resto = url.partition(":")
    for d in NUVENS.get("discos_inteiros", []):
        if d["nome"] == nome and maquina() in d.get("so_no", []):
            p = Path(d["raiz_local"]) / "porta" / resto
            return p if p.is_file() else None
    return None


def _posicoes_do_pacote(tar: Path) -> dict[str, list[int]]:
    """{membro: [posição, tamanho]} de um pacote que mora nesta máquina, guardado em ~/.zelador. 29/12/2026: 58% do tempo do
    leitor de texto era reler o índice inteiro do pacote no HD2 (um cabeçalho por membro) para tirar UM documento. O pacote não
    muda; se mudar, o tamanho ou a hora mudam a chave, e o md5 do membro é conferido de todo jeito. Comprimido: {} (não se salta)."""
    st = tar.stat()
    guarda = HOME / ".zelador" / "posicoes-pacote" / (hashlib.md5(f"{tar}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest() + ".json")
    try:
        return json.loads(guarda.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        with tarfile.open(tar, "r:") as tf:
            pos = {m.name: [m.offset_data, m.size] for m in tf if m.isreg() and not m.issparse()}
    except tarfile.ReadError:
        pos = {}
    guarda.parent.mkdir(parents=True, exist_ok=True)
    tmp = guarda.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(pos, ensure_ascii=False), encoding="utf-8")
    tmp.replace(guarda)
    return pos


class _PorPosicao:
    """O que `_tirar_do_pacote` usa de um TarFile, saltando direto ao membro."""

    def __init__(self, tar: Path, pos: dict[str, list[int]]):
        self._tar, self._pos = tar, pos

    def __enter__(self):
        self._f = open(self._tar, "rb")
        return self

    def __exit__(self, *_):
        self._f.close()

    def extractfile(self, nome: str):
        ini, tam = self._pos[nome]
        self._f.seek(ini)
        return io.BytesIO(self._f.read(tam))


def _tirar_do_pacote(tar: Path, pedido, irmaos: list, alvo: Path, td: Path, mora_aqui: bool = False) -> Path | None:
    """Tira o membro pedido e, na mesma leitura, os do MESMO processo que ainda não estão no cache. 21/12/2026: cada PDF
    baixava o pacote inteiro (780 MB) e jogava fora os vizinhos que o próximo job ia pedir. Cada um só entra com o md5."""
    achado = None
    pos = _posicoes_do_pacote(tar) if mora_aqui else {}
    # na ordem em que estão no disco: o HD2 é de agulha e, fora de ordem, entregava 10 MB/s a 100% de ocupação (29/12/2026)
    membros = sorted([(pedido, alvo), *irmaos], key=lambda x: pos.get(x[0]["nome"], [0])[0])
    with _PorPosicao(tar, pos) if pedido["nome"] in pos else tarfile.open(tar) as tf:
        for m, destino in membros:
            if destino.exists():              # outro job o pôs no cache durante este download: serve (não baixa de novo)
                achado = alvo if m is pedido else achado
                continue
            try:
                src = tf.extractfile(m["nome"])
            except KeyError:
                continue
            if src is None:
                continue
            tmp_out = td / "membro"
            with open(tmp_out, "wb") as f:
                shutil.copyfileobj(src, f)
            if hashes(tmp_out)[0] != m["md5"]:
                if m is pedido:
                    return None
                continue
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp_out), destino)
            achado = alvo if m is pedido else achado
    return achado


def _irmaos_do_pacote(con: sqlite3.Connection, m, alvo: Path) -> list:
    """Membros do mesmo pacote e processo, com o destino de cada um no cache. Só quando o alvo É o cache: um `restaurar`
    no lugar original não espalha arquivo que ninguém pediu. O pedido pode vir com a raiz de outro nó (/home/ubuntu ×
    /home/iterj): o vizinho entra sob a MESMA raiz do pedido, onde o próximo job vai procurar. Texto da esteira volta
    ao lugar com os vizinhos (quem lê um lê o processo), menos o que tem versão mais nova em outro pacote."""
    texto = _e_texto(alvo)
    if not m["processo"] or not (texto or cache_frio() in alvo.parents):
        return []
    velhos = {x[0] for x in con.execute(
        "SELECT v.caminho FROM membros v JOIN membros n ON n.caminho = v.caminho AND n.chave <> v.chave "
        "JOIN unidades uv ON uv.chave = v.chave JOIN unidades un ON un.chave = n.chave "
        "WHERE v.chave = ? AND v.processo = ? AND un.criado_em > uv.criado_em",
        (m["chave"], m["processo"]))} if texto else set()
    fim = os.path.commonprefix([str(alvo)[::-1], m["caminho"][::-1]])[::-1]
    de, para = m["caminho"][:len(m["caminho"]) - len(fim)], str(alvo)[:len(str(alvo)) - len(fim)]
    return [(x, Path(para + x["caminho"][len(de):])) for x in con.execute(
        "SELECT * FROM membros WHERE chave = ? AND processo = ? AND caminho <> ?",
        (m["chave"], m["processo"], m["caminho"])) if x["caminho"].startswith(de) and x["caminho"] not in velhos]


VIZINHOS_BYTES = 24_000_000
VIZINHOS_N = 60


def _vizinhos_leves(todos: list) -> list:
    """Os vizinhos que vale trazer junto pela rede: todos, se a pasta é leve; senão os menores. O pesado vem quando alguém
    o pedir. 27/12/2026: com a placa a 2%, três OCR passavam de 8 min recebendo 340 MB de vizinhos para ler um documento."""
    if sum(int(v["bytes"] or 0) for v, _ in todos) <= VIZINHOS_BYTES:
        return todos
    leves, soma = [], 0
    for v, destino in sorted(todos, key=lambda x: int(x[0]["bytes"] or 0))[:VIZINHOS_N]:
        soma += int(v["bytes"] or 0)
        if soma > VIZINHOS_BYTES:
            break
        leves.append((v, destino))
    return leves


@contextmanager
def _um_por_pacote(chave: str):
    """Um download por pacote e por máquina. 22/12/2026: 20 jobs de texto do mesmo processo baixavam ao mesmo tempo o
    mesmo pacote de 245 MB; o primeiro já deixa os vizinhos no cache, os outros só precisam esperar por ele."""
    import fcntl
    d = HOME / ".zelador" / "trava-pacote"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / (hashlib.md5(chave.encode()).hexdigest()[:2] + ".lock"), "w") as f:     # no máximo 256 arquivos
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


LEITORES_DO_HD = 3


@contextmanager
def _vez_no_hd(aqui: Path | None):
    """No máximo LEITORES_DO_HD lendo o HD desta máquina ao mesmo tempo. 29/12/2026: 20 leitores em pacotes diferentes faziam a
    agulha pular (fila de 22 pedidos), e o processador do it-campo ficava 60% parado à espera."""
    import fcntl
    if aqui is None:
        yield
        return
    d = HOME / ".zelador" / "vez-no-hd"
    d.mkdir(parents=True, exist_ok=True)
    while True:
        for i in range(LEITORES_DO_HD):
            with open(d / f"{i}.lock", "w") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield
                return
        time.sleep(0.1)


def _baixar_de(db: Path, onde_sql: str, args: tuple, alvo: Path, rc: Rclone, irmaos: list | None = None,
               conhecidos: list | None = None) -> Path | None:
    con = conectar(db)
    try:
        ms = con.execute("SELECT m.*, u.tipo, u.bytes AS ubytes, u.md5 AS umd5, u.sha1 AS usha1 FROM membros m "
                         f"JOIN unidades u USING(chave) WHERE {onde_sql} ORDER BY u.criado_em DESC", args).fetchall()
        if conhecidos is not None:
            conhecidos += [m["chave"] for m in ms]
        for m in ms[:1] if _e_texto(alvo) else ms:
            with _um_por_pacote(m["chave"]) if m["tipo"] == "pacote" else nullcontext():
                if alvo.exists():                # quem tinha a trava já o tirou do pacote
                    return alvo
                for url_ in _urls_da_unidade(con, m["chave"], int(m["ubytes"] or 0), rc):
                    with tempfile.TemporaryDirectory(dir=_tmp_base()) as td:
                        pacote = m["tipo"] == "pacote"
                        aqui = _no_disco_local(url_)          # no pacote, o md5 de cada membro basta: não relê 780 MB
                        baixado = aqui or Path(td) / "u"
                        vizinhos = (_irmaos_do_pacote(con, m, alvo) if irmaos is None else irmaos) if pacote else []
                        leves = _vizinhos_leves(vizinhos) if irmaos is None else vizinhos
                        so_eles = pacote and aqui is None and rc.baixar_membros(url_, [m["nome"], *(v["nome"] for v, _ in leves)], baixado)
                        if aqui or so_eles:              # baixou o pacote inteiro: os pesados já estão aqui, aproveita todos
                            vizinhos = leves
                        if aqui is None and not so_eles:
                            ok, _ = rc.baixar(url_, baixado, nbytes=int(m["ubytes"] or 0))
                            if not ok or not baixado.exists() or hashes(baixado)[0] != m["umd5"]:
                                continue
                        if pacote:
                            try:
                                with _vez_no_hd(aqui):
                                    tirado = _tirar_do_pacote(baixado, m, vizinhos, alvo, Path(td), aqui is not None)
                            except (tarfile.TarError, OSError):               # pacote ruim neste lugar: tenta a outra cópia
                                continue
                            if tirado is None:
                                continue
                            return tirado
                        if aqui:                 # 28/12/2026: um `rclone` por PDF (~7 s) numa pasta de 600, com o HD na própria máquina
                            with _vez_no_hd(aqui):
                                shutil.copyfile(aqui, baixado := Path(td) / "u")
                        if hashes(baixado)[0] != m["md5"]:
                            continue
                        alvo.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(baixado), alvo)
                        return alvo
    finally:
        con.close()
    return None


def obter(caminho: str | Path, restaurar: bool = False, rc: Rclone | None = None) -> Path:
    """Devolve um caminho legível para `caminho`: o próprio, se existe; senão baixa do frio, confere o hash e
    entrega no cache (`~/.cache/jfn-frio/…`, regenerável) — ou no lugar original com `restaurar=True`.
    4/12/2026: o arquivo arquivado por OUTRO nó tem o caminho de lá (`/home/iterj/JFN-worker/data/...`): sem o caminho
    exato, vale o mesmo `data/...` em qualquer índice (quem chama confere o sha da versão); e índices dos outros nós
    ausentes ou velhos são baixados uma vez antes de concluir que não existe (50.883 PDFs arquivados pelo it-campo
    eram inalcançáveis na VM-1/VM-2)."""
    p = Path(caminho)
    if p.exists():
        return p
    rc = rc or Rclone()
    alvo = p if restaurar else cache_frio() / str(p).lstrip("/")
    if alvo.exists():
        return alvo
    rel = _relativo_ao_repo(p)
    conhecidos: list[str] = []
    for tentativa in (0, 1):
        if tentativa and not (rel and processo_de(rel) and indices_velhos() and sincronizar_indices(rc)):
            break
        dbs = indices_para([proc]) if (proc := processo_de(rel) if rel else None) else bancos()
        for db in dbs:
            if (r := _baixar_de(db, "m.caminho=?", (str(p),), alvo, rc, conhecidos=conhecidos)) is not None:
                return r
        if proc:   # pelo índice de processo (LIKE '%…' sozinho varre a tabela: 1,8 s por ausente no índice da VM-1)
            for db in dbs:
                if (r := _baixar_de(db, "m.processo = ? AND m.caminho LIKE ?", (proc, "%/" + rel), alvo, rc,
                                    conhecidos=conhecidos)) is not None:
                    return r
    if conhecidos:
        raise Indisponivel(f"{p}: guardado em {conhecidos[0]}, mas nenhuma cópia veio agora")
    raise FileNotFoundError(f"{p}: não está no disco nem no índice do armazenamento (rode `onde`)")


def guardados_do_processo(processo: str, sufixos: tuple[str, ...] = (".pdf", ".html"), rc: Rclone | None = None):
    """Cada conteúdo distinto (md5) que a porta guardou do processo, em qualquer nó, já no cache — um download por pacote,
    e só enquanto quem chama continua pedindo. Para quem procura por CONTEÚDO: o PDF do SEI tem o nome da posição na
    árvore, e o mesmo `000.pdf` é outro documento em cada captura; `obter`, que pergunta pelo nome, nunca o achava.
    23/12/2026: ~500 textos «não está no disco», todos em pacotes do zelador."""
    rc = rc or Rclone()
    base, lotes, vistos = cache_frio() / "conteudo", {}, set()
    for db in indices_para([processo]):
        con = conectar(db)
        try:
            for m in con.execute("SELECT m.*, u.criado_em FROM membros m JOIN unidades u USING(chave) WHERE m.processo = ? "
                                 "ORDER BY u.criado_em DESC", (processo,)):
                if m["md5"] not in vistos and m["caminho"].lower().endswith(sufixos):
                    vistos.add(m["md5"])
                    lotes.setdefault((db, m["chave"]), []).append(m)
        finally:
            con.close()
    # o pacote entrega dezenas de uma vez; o avulso custa ~10 s cada no Drive. `sorted` é estável: empate = mais novo
    for (db, chave), ms in sorted(lotes.items(), key=lambda x: -len(x[1])):
        destinos = [(m, base / f"{m['md5']}{Path(m['caminho']).suffix.lower()}") for m in ms]
        if faltam := [x for x in destinos if not x[1].exists()]:
            (m, alvo), *irmaos = faltam
            _baixar_de(db, "m.chave = ? AND m.md5 = ?", (chave, m["md5"]), alvo, rc, irmaos)
        yield from (d for _, d in destinos if d.exists())
    # 28/12/2026: com o HD2 desligado o pacote não vinha, a procura calava e valia como «completa, nada achado» por 12 h
    if n := sum(not (base / f"{m['md5']}{Path(m['caminho']).suffix.lower()}").exists() for ms in lotes.values() for m in ms):
        raise Indisponivel(f"{processo}: {n} arquivo(s) guardado(s) não vieram agora")


def quantos_guardados(processo: str) -> int:
    """Quantos arquivos do processo os índices conhecem agora: a procura já feita deixa de valer quando o número muda."""
    total = 0
    for db in indices_para([processo]):
        con = conectar(db)
        try:
            total += con.execute("SELECT count(*) FROM membros WHERE processo = ?", (processo,)).fetchone()[0]
        finally:
            con.close()
    return total


def obter_pasta(pasta: str | Path, rc: Rclone | None = None) -> list[Path]:
    """Os arquivos que a porta guardou de `pasta` (ex.: `sei_arquivo/<proc>/fotos`, 5/12/2026), no cache — UM download
    por unidade (o pacote inteiro), cada membro conferido pelo md5 antes de entrar. Só pastas de processo (o índice
    é consultado por processo). Nada guardado = []. O que já está no cache não é baixado de novo."""
    p = Path(pasta)
    proc = processo_de(str(p))
    if not proc:
        return []
    rel = _relativo_ao_repo(p)
    sufixo = "/" + rel.rstrip("/") + "/" if rel else None
    pre = str(p).rstrip("/") + "/"
    base = cache_frio() / str(p).lstrip("/")
    achados: dict[str, Path] = {}
    for db in indices_para([proc]):
        con = conectar(db)
        try:
            por_chave: dict[str, list] = {}
            for m in con.execute("SELECT m.*, u.tipo, u.bytes AS ubytes, u.md5 AS umd5 FROM membros m "
                                 "JOIN unidades u USING(chave) WHERE m.processo=? ORDER BY u.criado_em DESC", (proc,)):
                c = m["caminho"]
                if c.startswith(pre):
                    resto = c[len(pre):]
                elif sufixo and sufixo in c:
                    resto = c.split(sufixo, 1)[1]
                else:
                    continue
                if resto not in achados:
                    por_chave.setdefault(m["chave"], []).append((resto, m))
            for chave, itens in por_chave.items():
                faltam = [(r, m) for r, m in itens if r not in achados]
                for r, m in list(faltam):
                    if (base / r).is_file():
                        achados[r] = base / r
                faltam = [(r, m) for r, m in faltam if r not in achados]
                if not faltam:
                    continue
                rc = rc or Rclone()
                m0 = faltam[0][1]
                for url_ in _urls_da_unidade(con, chave, int(m0["ubytes"] or 0), rc):
                    with tempfile.TemporaryDirectory(dir=_tmp_base()) as td:
                        baixado = Path(td) / "u"
                        if not (m0["tipo"] == "pacote" and rc.baixar_membros(url_, [m["nome"] for _, m in faltam], baixado)):
                            ok, _ = rc.baixar(url_, baixado, nbytes=int(m0["ubytes"] or 0))
                            if not ok or not baixado.exists() or hashes(baixado)[0] != m0["umd5"]:
                                continue
                        tf = tarfile.open(baixado) if m0["tipo"] == "pacote" else None   # aberto 1 vez
                        try:
                            for r, m in faltam:
                                tmp_out = Path(td) / "membro"
                                if tf is not None:
                                    try:
                                        src = tf.extractfile(m["nome"])
                                    except KeyError:
                                        continue
                                    if src is None:
                                        continue
                                    with open(tmp_out, "wb") as f:
                                        shutil.copyfileobj(src, f)
                                else:
                                    shutil.copyfile(baixado, tmp_out)
                                if hashes(tmp_out)[0] != m["md5"]:
                                    continue
                                (base / r).parent.mkdir(parents=True, exist_ok=True)
                                shutil.move(str(tmp_out), base / r)
                                achados[r] = base / r
                        finally:
                            if tf is not None:
                                tf.close()
                    break
        finally:
            con.close()
    return [achados[r] for r in sorted(achados)]


def _nascimento(pid: int) -> str | None:
    """Hora em que o processo nasceu (campo 22 de /proc/<pid>/stat); None = não existe mais."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def _tmp_base() -> str:
    """Pasta de trabalho DESTE processo (`p<pid>-<nascimento>`): o nome diz de quem é, e quem morreu perde a pasta na
    próxima chamada de qualquer processo."""
    d = HOME / ".zelador" / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    _varrer_tmp(d)
    meu = d / f"p{os.getpid()}-{_nascimento(os.getpid())}"
    meu.mkdir(exist_ok=True)
    return str(meu)


def _varrer_tmp(d: Path, horas: float = 3.0) -> int:
    """Tira a pasta de processo morto no meio (SIGKILL, tempo esgotado, queda). Por idade (24 h) não bastava: 22/12/2026
    havia 32 GB no it-campo e 24/12 31 GB na VM-2, de um dia só, com o disco a 97,9%. Agora sai assim que o dono morre.
    As pastas `tmp*` antigas não dizem o dono: saem com `horas` sem mudança (nenhuma transferência leva isso)."""
    limite, n = time.time() - horas * 3600, 0
    for x in d.iterdir():
        try:
            if not x.is_dir():
                continue
            m = re.fullmatch(r"p(\d+)-(\d+)", x.name)
            if (_nascimento(int(m[1])) != m[2]) if m else (x.name.startswith("tmp") and x.stat().st_mtime < limite):
                shutil.rmtree(x, ignore_errors=True)
                n += 1
        except OSError:                       # outro processo tirou antes
            continue
    return n


# ── importar o que já existia (manifestos de mudanças anteriores) ─────────────────────────────────────
def importar_manifestos(con: sqlite3.Connection, zelador: Path = HOME / ".zelador") -> dict:
    n = {"nuvem": 0, "itcampo": 0, "frio_vm2": 0}
    mn = zelador / "manifesto-nuvem.tsv"            # data, original, bytes, sha256, r2, b2
    if mn.exists():
        for ln in mn.read_text(encoding="utf-8").splitlines():
            c = ln.split("\t")
            if len(c) < 6 or c[0] == "data":
                continue
            for onde_ in (c[4], c[5]):
                con.execute("INSERT OR REPLACE INTO externos VALUES(?,?,?,?,?,?,?,?)",
                            ("manifesto-nuvem", c[1], onde_, "sha256", c[3], int(c[2] or 0), c[0], "importado"))
                n["nuvem"] += 1
    mi = zelador / "manifesto-itcampo.tsv"          # original, destino, md5, bytes, data
    if mi.exists():
        for ln in mi.read_text(encoding="utf-8").splitlines():
            c = ln.split("\t")
            if len(c) < 5:
                continue
            con.execute("INSERT OR REPLACE INTO externos VALUES(?,?,?,?,?,?,?,?)",
                        ("manifesto-itcampo", c[0], "itcampo:" + c[1], "md5", c[2], int(c[3] or 0), c[4],
                         "so_no_itcampo"))
            n["itcampo"] += 1
    jf = REPO / "data" / "sei_arquivo_frio.jsonl"   # pasta → vm2/itcampo (lane horária da VM-1)
    if jf.exists():
        for ln in jf.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if "pasta" in d and "destino" in d:
                con.execute("INSERT OR REPLACE INTO externos VALUES(?,?,?,?,?,?,?,?)",
                            ("sei_arquivo_frio", d["pasta"], d["destino"], "", "", 0, d.get("em", ""),
                             "rc=" + str(d.get("rc"))))
                n["frio_vm2"] += 1
    con.commit()
    return n


def _prefixo_frio(nome: str) -> str:
    """'b2:jfn-backup-jorge/frio' com raiz 'b2:jfn-backup-jorge' → 'frio/' (o caminho do frio dentro da raiz)."""
    c = NUVENS["remotos"][nome]
    raiz, frio = c["raiz"].rstrip("/"), c["frio"].rstrip("/")
    rel = frio[len(raiz):].lstrip("/") if frio.startswith(raiz) else frio.split(":", 1)[1]
    return (rel + "/") if rel else ""


def _guarda_copia(con: sqlite3.Connection, destino: str, prefixo: str = "") -> bool:
    return con.execute("SELECT 1 FROM copias WHERE destino=? AND status='ok' AND substr(chave, 1, ?)=? LIMIT 1",
                       (destino, len(prefixo), prefixo)).fetchone() is not None


def inventariar_nuvens(con: sqlite3.Connection, rc: Rclone, bases: dict[str, str] | None = None) -> dict:
    """Foto do que existe em cada remoto (rclone lsjson -R) e marca cópias do índice que sumiram/divergem."""
    bases = bases or {n: c["raiz"] for n, c in NUVENS["remotos"].items()}
    out, inicio = {}, {}
    for nome, base in bases.items():
        inicio[nome] = agora()
        if rc.orcamento is not None and nome in NUVENS["remotos"]:
            motivo = rc.orcamento.recusa(nome, custo_operacao(NUVENS["remotos"][nome].get("tipo", ""), "listar"))
            if motivo:                      # limite grátis do dia: não lista, não é "erro" — é recusa escalada
                rc.orcamento.recusas.append(f"listar {base}: {motivo}")
                out[nome] = "recusado: " + motivo
                continue
        # HD externo (tipo local, via sftp): --hash relê cada byte pelo PowerShell (~5 MB/s) — 90 GB do HD1 passavam
        # das 2 h do timeout e o «inventário de hd falhou» abortava o zelador da VM-1 antes de liberar (5/12/2026).
        # A divergência abaixo é por tamanho; hash da cópia é conferido no download da recuperação.
        itens = rc.listar(base, hash=NUVENS["remotos"].get(nome, {}).get("tipo") != "local")
        if itens is None or (not itens and _guarda_copia(con, nome)):    # vazio com cópias no índice = disco ou raiz fora
            out[nome] = "erro"
            # 28/12/2026: a foto do HD2 caiu depois de 55 min e só ficou «falhou», sem a causa
            out.setdefault("motivos", {})[nome] = (
                getattr(rc, "sem_resposta", "") if itens is None else "a listagem veio vazia e o índice tem cópias lá")
            continue
        con.execute("DELETE FROM remotos WHERE remoto=?", (nome,))
        con.executemany("INSERT OR REPLACE INTO remotos VALUES(?,?,?,?,?,?)",
                        [(nome, i["Path"], i.get("Size"), (i.get("Hashes") or {}).get("md5"),
                          (i.get("Hashes") or {}).get("sha1"), agora()) for i in itens])
        # nuvem a nuvem: listar a próxima leva até 2 h, e a gravação aberta travava o índice para todos («database is
        # locked» no zelador do it-campo, 24 a 26/12/2026)
        con.commit()
        out[nome] = len(itens)
    # divergências: cópia 'ok' no índice que não aparece no inventário do remoto
    sumidas = []
    for c in con.execute("SELECT c.chave, c.destino, c.bytes, c.url, c.conferido_em FROM copias c WHERE c.status='ok'").fetchall():
        if not isinstance(out.get(c["destino"]), int) or c["destino"] not in NUVENS["remotos"]:
            continue
        if (c["conferido_em"] or "") > inicio[c["destino"]]:      # conferida depois de a listagem começar: a foto é mais velha que ela
            continue
        # pela url (16/12/2026: a cópia repetida pode ter sido reapontada para a igual que fica); a chave é o recuo
        cam = _relativo(c["destino"], c["url"] or "") or _prefixo_frio(c["destino"]) + c["chave"]
        r = con.execute("SELECT bytes FROM remotos WHERE remoto=? AND caminho=?", (c["destino"], cam)).fetchone()
        if r is None or (-1 if r["bytes"] is None else int(r["bytes"])) != (-2 if c["bytes"] is None else int(c["bytes"])):
            sumidas.append((c["chave"], c["destino"]))
            con.execute("UPDATE copias SET status=?, detalhe=? WHERE chave=? AND destino=?",
                        ("sumida" if r is None else "divergente", "inventário " + agora(), c["chave"], c["destino"]))
    con.commit()
    out["copias_sumidas_ou_divergentes"] = sumidas
    out["orfaos"] = registrar_orfaos(con, [n for n, v in out.items() if isinstance(v, int)])
    return out


def _relativo(nome: str, url: str) -> str | None:
    raiz = NUVENS["remotos"][nome]["raiz"].rstrip("/")
    return url[len(raiz):].lstrip("/") if url.startswith(raiz) else None


def _rel_do_disco(caminho: str, marca: str) -> str | None:
    """'F:/JFN-Frio/sei/x.pdf' ou 'D:/JFN-Frio/sei/x.pdf' → 'sei/x.pdf' (a marca é o nome da pasta raiz do disco)."""
    c, m = caminho.replace("\\", "/"), marca.rstrip("/") + "/"
    i = c.find(m)
    return c[i + len(m):] if i >= 0 else None


def _manifestos_do_disco(pasta: Path, marca: str, nome: str):
    """Linhas de `externos` lidas, uma a uma, dos manifestos que as cópias deixaram no disco (`_indice/*.jsonl`):
    HD1→HD2 (`de`/`para`), o índice do HD (`caminho_hd`/`origem`/`origem_rel`) e os pacotes do C: do it-campo
    (`pacote`/`membro`). Gerador: 1,2 milhão de linhas em lista passavam de 1 GB (teto do recurso `disco`)."""
    for mf in sorted(pasta.glob("*.jsonl")):
        with open(mf, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(r, dict):
                    continue
                if r.get("pacote") and r.get("membro"):
                    pr = _rel_do_disco(str(r["pacote"]), marca)
                    if pr:
                        onde_ = f"{nome}:{pr}#{r['membro']}"
                        yield (f"disco:{nome}:pacote", str(r.get("origem") or onde_), onde_,
                               "md5" if r.get("md5") else None, r.get("md5"), r.get("bytes"), r.get("em"), "no_pacote")
                    continue
                alvo = r.get("para") or r.get("caminho_hd")
                rel = _rel_do_disco(str(alvo), marca) if alvo else None
                origem = r.get("de") or (f"{str(r['origem']).rstrip('/')}/{r['origem_rel']}" if r.get("origem") and
                                         r.get("origem_rel") else r.get("origem"))
                if rel and origem:
                    yield (f"disco:{nome}", str(origem), f"{nome}:{rel}", "md5" if r.get("md5") else None,
                           r.get("md5"), r.get("bytes"), r.get("em"), "no_disco")


def indexar_discos(con: sqlite3.Connection, maq: str | None = None) -> dict[str, dict]:
    """16/12/2026, dono: «indexa o HD2 inteiro» · «indexa absolutamente tudo». O CAMINHO de cada arquivo do disco já
    está no PG (`tools.inventario`, nó `itcampo-hd`, diário) e o `onde` o consulta; o que nenhum índice tinha é o que
    só os manifestos que as cópias deixaram no disco sabem: DE ONDE veio cada arquivo copiado (VM-2, HD1, C: do
    it-campo) e o que há DENTRO de cada pacote `.tar.gz`. Cada disco de `discos_inteiros` (config única) que esta
    máquina enxerga vira `externos` — arquivo solto com origem (`disco:<nome>`, onde = `<nome>:<rel>`) e membro de
    pacote (`disco:<nome>:pacote`, onde = `<nome>:<pacote>#<membro>`), com md5 —, refeito inteiro a cada ciclo, numa
    transação só, em lotes. Nada é apagado do disco. Disco desmontado: índice anterior mantido."""
    maq = maq or maquina()
    out: dict[str, dict] = {}
    for d in NUVENS.get("discos_inteiros", []):
        if maq not in d.get("so_no", []):
            continue
        raiz, nome = Path(d["raiz_local"]), d["nome"]
        pasta = raiz / d.get("manifestos", "_indice")
        if not pasta.is_dir():
            out[nome] = {"erro": f"{pasta} ausente (disco desmontado?) — índice anterior mantido"}
            continue
        n = {"no_disco": 0, "no_pacote": 0}
        # lê o disco (lento) para uma tabela temporária, que não trava o índice; a troca no fim é uma transação curta
        con.execute("CREATE TEMP TABLE IF NOT EXISTS disco_lido AS SELECT * FROM externos WHERE 0")
        with con:
            con.execute("DELETE FROM temp.disco_lido")
            lote: list[tuple] = []
            for linha in _manifestos_do_disco(pasta, d.get("marca", raiz.name), nome):
                lote.append(linha)
                n[linha[7]] += 1
                if len(lote) >= 5000:
                    con.executemany("INSERT INTO temp.disco_lido VALUES(?,?,?,?,?,?,?,?)", lote)
                    lote.clear()
            con.executemany("INSERT INTO temp.disco_lido VALUES(?,?,?,?,?,?,?,?)", lote)
        with con:
            con.execute("DELETE FROM externos WHERE origem IN (?, ?)", (f"disco:{nome}", f"disco:{nome}:pacote"))
            con.execute("INSERT OR REPLACE INTO externos SELECT * FROM temp.disco_lido ORDER BY rowid")
        out[nome] = {"arquivos_com_origem": n["no_disco"], "membros_de_pacote": n["no_pacote"]}
    return out


def _conhecidos(con: sqlite3.Connection, nomes: list[str]) -> dict[str, set[str]]:
    """remoto → caminhos (relativos à raiz) que algum índice (o local + os das outras máquinas) referencia."""
    conhecidos: dict[str, set[str]] = {n: set() for n in nomes if n in NUVENS["remotos"]}
    for db in bancos():
        c = con if Path(db).resolve() == caminho_indice().resolve() else conectar(db)
        try:
            for chave, destino, url in c.execute("SELECT chave, destino, url FROM copias").fetchall():
                if destino in conhecidos:          # pela url; a chave só quando não há url (cópia reapontada, 16/12)
                    conhecidos[destino].add(_relativo(destino, url or "") or _prefixo_frio(destino) + chave)
        finally:
            if c is not con:
                c.close()
    return conhecidos


def _ordem_de_manter(caminho: str) -> tuple:
    """Entre cópias iguais sem referência, fica a do caminho canônico (fora de `.cache/`), depois a mais curta."""
    return ("/.cache/" in f"/{caminho}", len(caminho), caminho)


def reapontar_repetidos(con: sqlite3.Connection, nome: str, ciclo: str = "") -> int:
    """16/12/2026 (dono: «Apagar repetições»): 1.099 das 1.100 repetições do Drive (2,6 GB) eram referenciadas por
    índices — a mesma íntegra arquivada pelo it-campo e pela VM-2, ou duas vezes pelo mesmo nó. Cada máquina corrige
    SÓ o próprio índice: a cópia repetida passa a apontar para a igual que fica, e o `apagar_repetidos` (na VM-1, que
    tem a foto fresca) apaga o que nenhum índice referencia mais. Quem fica: a cópia canônica (`_ordem_de_manter`)
    entre as que a ÂNCORA (`ancora_repetidos` do remoto: o it-campo, que referencia ao menos uma em quase todo grupo)
    referencia; sem nenhuma, a canônica entre as minhas. A âncora reaponta só entre as próprias. Assim o alvo de um
    reapontamento é sempre uma cópia já referenciada — um índice velho em outra máquina só faz guardar mais, nunca
    apagar o que alguém usa. Devolve quantas cópias reapontou."""
    cfg = NUVENS["remotos"].get(nome) or {}
    proprio = caminho_indice().resolve()
    foto: list[tuple] = []
    refs: dict[str, set[str]] = {}
    for db in bancos():
        c = con if Path(db).resolve() == proprio else conectar(db)
        try:
            dono = maquina() if c is con else Path(db).stem
            refs[dono] = {r for (u,) in c.execute("SELECT url FROM copias WHERE destino=?", (nome,))
                          if (r := _relativo(nome, u or ""))}
            if not foto:
                foto = c.execute("SELECT caminho, bytes, md5 FROM remotos WHERE remoto=? AND md5 IS NOT NULL "
                                 "AND bytes > 0", (nome,)).fetchall()
        finally:
            if c is not con:
                c.close()
    eu, ancora = maquina(), cfg.get("ancora_repetidos", "")
    meus, da_ancora = refs.get(eu, set()), refs.get(ancora, set())
    grupos: dict[tuple, list[str]] = {}
    for cam, b, m in foto:
        grupos.setdefault((m, int(b)), []).append(cam)
    raiz = cfg["raiz"] if cfg["raiz"].endswith(":") else cfg["raiz"].rstrip("/") + "/"
    n = 0
    for cams in grupos.values():
        mine = [c for c in cams if c in meus]
        if len(cams) < 2 or not mine:
            continue
        base = [c for c in cams if c in da_ancora] if eu != ancora else []
        alvo = min(base or mine, key=_ordem_de_manter)
        if not base and len(mine) < 2:
            continue
        for c in mine:
            if c == alvo:
                continue
            journal(con, "reapontar_repetido", f"{nome}:{c}", f"→ {nome}:{alvo} (mesmo md5 e tamanho)", ciclo)
            n += con.execute("UPDATE copias SET url=? WHERE destino=? AND url=?", (raiz + alvo, nome, raiz + c)).rowcount
    con.commit()
    return n


def apagar_repetidos(con: sqlite3.Connection, rc: "Rclone", nome: str, aplicar: bool = True, ciclo: str = "",
                     limite: int | None = None) -> dict:
    """16/12/2026, dono: «Apagar repetições» (no Drive: 677 grupos, 1.100 repetições, 2,61 GB — a mesma íntegra em
    `frio/itcampo/.cache/jfn-frio/...` e `frio/itcampo/JFN-worker/...`). Pela foto do inventário (`remotos`), em cada
    grupo de md5 + tamanho iguais FICA toda cópia que algum índice referencia (ou, sem nenhuma, uma só, pelo caminho
    canônico) e SAI o resto, sem lixeira (`sem_lixeira_flags` do remoto): uma cópia idêntica sempre fica. Sem md5 na
    listagem não decide nada. Cada exclusão vai ao journal antes; a foto e os órfãos são atualizados.
    `limite` (16/12/2026): ~16 s por exclusão no Drive (um rclone por arquivo, --tpslimit 4) — 1.070 levariam ~5 h;
    a rotina diária apaga até `limite` por rodada e o resto fica para a seguinte."""
    cfg = NUVENS["remotos"].get(nome) or {}
    sabidos = _conhecidos(con, [nome]).get(nome, set())
    ind = (_relativo(nome, cfg.get("indice", "")) or "\0").rstrip("/") + "/"
    raiz = cfg["raiz"] if cfg["raiz"].endswith(":") else cfg["raiz"].rstrip("/") + "/"
    grupos: dict[tuple, list[str]] = {}
    for c, b, m in con.execute("SELECT caminho, bytes, md5 FROM remotos WHERE remoto=? AND md5 IS NOT NULL "
                               "AND bytes > 0", (nome,)).fetchall():
        if not c.startswith(ind):
            grupos.setdefault((m, int(b)), []).append(c)
    out = {"grupos": 0, "repetidos": 0, "bytes": 0, "apagados": 0, "falhas": []}
    extra = tuple(str(x) for x in cfg.get("sem_lixeira_flags") or [])
    for (md5, nbytes), cams in grupos.items():
        if len(cams) < 2:
            continue
        manter = {c for c in cams if c in sabidos} or {min(cams, key=_ordem_de_manter)}
        sai = sorted(set(cams) - manter)
        out["grupos"] += 1
        out["repetidos"] += len(sai)
        out["bytes"] += nbytes * len(sai)
        if not aplicar:
            continue
        fica = min(manter, key=_ordem_de_manter)
        for c in sai:
            if limite is not None and out["apagados"] + len(out["falhas"]) >= limite:
                break
            journal(con, "apagar_repetido", f"{nome}:{c}", f"md5 {md5} · {nbytes} B · fica {nome}:{fica}", ciclo)
            ok, msg = rc.apagar(raiz + c, extra)
            # 16/12/2026: a repetição já sumida do remoto («object not found») é o efeito querido, não falha — virava
            # rc 2 e a rotina inteira voltava à fila. Sai do índice como as apagadas (a cópia que fica não é tocada).
            if not ok and "object not found" not in msg:
                out["falhas"].append(f"{c}: {msg[:200]}")
                continue
            con.execute("DELETE FROM remotos WHERE remoto=? AND caminho=?", (nome, c))
            con.execute("DELETE FROM externos WHERE origem=? AND caminho_original=?", (f"orfao:{nome}", c))
            con.commit()
            out["apagados"] += 1
    return out


_RX_FICA = re.compile(r"md5 ([0-9a-f]{32}) .*? fica (\S.*)$")


def seguir_apagados(con: sqlite3.Connection, ciclo: str = "") -> int:
    """A cópia repetida que a VM-1 apagou passa a apontar para a igual que ficou, pelo diário dela (hash conferido aqui).
    31/12/2026: 43 cópias do it-campo, apagadas em 25/12 antes de o índice dele chegar à VM-1, seguiam «ok»; o teste de recuperação
    sorteava uma delas, o ciclo abortava e o it-campo passou a noite sem liberar disco."""
    ficou: dict[str, tuple[str, str]] = {}
    for db in bancos():
        c = con if Path(db).resolve() == caminho_indice().resolve() else conectar(db)
        try:
            for alvo, det in c.execute("SELECT alvo, detalhe FROM journal WHERE acao='apagar_repetido' ORDER BY id"):
                if m := _RX_FICA.search(det or ""):
                    ficou[alvo] = (m[1], m[2])
        finally:
            if c is not con:
                c.close()
    n = 0
    for r in con.execute("SELECT c.chave, c.destino, c.url, u.md5 FROM copias c JOIN unidades u USING(chave) "
                         "WHERE c.status IN ('ok', 'sumida')").fetchall() if ficou else ():
        alvo, vistos = r["url"], set()
        while alvo in ficou and alvo not in vistos and ficou[alvo][0] == r["md5"]:      # a que ficou pode ter saído depois
            vistos.add(alvo)
            alvo = ficou[alvo][1]
        if alvo != r["url"] and alvo not in vistos:
            journal(con, "seguir_apagado", r["url"], f"→ {alvo} (md5 {r['md5']})", ciclo)
            n += con.execute("UPDATE copias SET url=?, status='ok', detalhe='' WHERE chave=? AND destino=?",
                             (alvo, r["chave"], r["destino"])).rowcount
    con.commit()
    return n


def registrar_orfaos(con: sqlite3.Connection, nomes: list[str]) -> dict[str, dict]:
    """16/12/2026, dono: «há vários lixos guardados em vários lugares». Medido: 38 GB no Drive em 694 arquivos que
    nenhum índice (o local + os das outras máquinas em `bancos()`) conhecia — 301 pacotes eram a ÚNICA cópia da
    captura do processo. Arquivo do remoto fora de todos os índices vira `externos` com status 'orfao' (origem
    `orfao:<remoto>`), achável pelo `onde` — nunca apagado aqui. Refeito a cada inventário: o que um índice passou
    a conhecer sai da lista. A pasta do próprio índice exportado não conta."""
    out: dict[str, dict] = {}
    conhecidos = _conhecidos(con, nomes)
    for nome, sabidos in conhecidos.items():
        ind = _relativo(nome, NUVENS["remotos"][nome].get("indice", "")) or "\0"
        orfaos = [r for r in con.execute("SELECT caminho, bytes, md5, visto_em FROM remotos WHERE remoto=?", (nome,))
                  if r["caminho"] not in sabidos and not r["caminho"].startswith(ind.rstrip("/") + "/")]
        con.execute("DELETE FROM externos WHERE origem=?", (f"orfao:{nome}",))
        raiz = NUVENS["remotos"][nome]["raiz"]
        raiz = raiz if raiz.endswith(":") else raiz.rstrip("/") + "/"
        con.executemany("INSERT OR REPLACE INTO externos VALUES(?,?,?,?,?,?,?,?)",
                        [(f"orfao:{nome}", r["caminho"], raiz + r["caminho"], "md5" if r["md5"] else None, r["md5"],
                          r["bytes"], r["visto_em"], "orfao") for r in orfaos])
        out[nome] = {"arquivos": len(orfaos), "bytes": sum(int(r["bytes"] or 0) for r in orfaos)}
    con.commit()
    return out


SEM_ARQUIVO = "rclone saiu 0 sem gravar o arquivo (provedor recusou o HEAD/download — cota do dia?)"


def testar_recuperacao(con: sqlite3.Connection, rc: Rclone, amostra: int = 3, maximo_mb: int = 300) -> list[dict]:
    """A cópia que não volta não é cópia — mas sem queimar o grátis (dono 21/11):

    1. Por destino, `amostra` cópias conferidas pela LISTAGEM (tamanho + md5/sha1 que o provedor devolve, sem
       baixar nada; no B2 cada uma custa 1 Classe B).
    2. Por destino, UM download de verdade (a menor cópia da amostra, ≤ `maximo_mb`), só se o pré-voo deixar
       (B2: teto de amostra `amostra_download_mb_dia` da config, ex. 50 MB/dia). Remoto sem hash na listagem
       (MEGA) só se confere por download — o mesmo teto vale.
    Recusa do pré-voo não é falha (o hash da listagem já provou a cópia); hash errado é."""
    rows = con.execute("SELECT c.chave, c.destino, c.url, u.md5, u.sha1, u.bytes FROM copias c JOIN unidades u "
                       "USING(chave) WHERE c.status='ok' AND u.bytes <= ?", (maximo_mb << 20,)).fetchall()
    por_destino: dict[str, list] = {}
    for r in rows:
        if r["destino"] in DESTINOS:
            por_destino.setdefault(r["destino"], []).append(r)
    res = []
    for d, lst in por_destino.items():
        escolhidos = random.sample(lst, min(amostra, len(lst)))
        sem_hash = []
        for r in escolhidos:
            # limite grátis do dia (pré-voo, ou o 403 que o provedor acabou de dar e o orçamento registrou): a
            # listagem não aconteceu — adiada, não «sumida» (3/12/2026: B2 esgotado abortava o zelador da VM-1)
            if (motivo := rc.pode("stat", url(d, r["chave"]))) is not None:
                res.append({"chave": r["chave"], "destino": d, "ok": True, "modo": "listagem adiada",
                            "detalhe": motivo})
                continue
            st, _, det = conferir_copia(rc, d, r["chave"], r["bytes"], r["md5"], r["sha1"], permitir_download=False,
                                        remoto=r["url"])
            motivo = rc.pode("stat", r["url"]) if st == "sumida" else None
            if st == "nao_conferida" or motivo is not None:
                res.append({"chave": r["chave"], "destino": d, "ok": True, "modo": "listagem adiada",
                            "detalhe": motivo or det})
                continue
            if st == "sem_hash":
                sem_hash.append(r)
                continue
            res.append({"chave": r["chave"], "destino": d, "ok": st == "ok", "modo": "listagem",
                        "detalhe": det if st != "ok" else ""})
        # UM download: a menor cópia que CABE no saldo do dia (consulta pura, sem recusa). Nenhuma cabe →
        # adiado para amanhã (o contador zera 00:00 UTC): a listagem já provou as cópias com hash; não escala.
        cands = sorted(sem_hash or lst, key=lambda x: int(x["bytes"] or 0))
        cabe = [r for r in cands if rc.pode("baixar", r["url"], int(r["bytes"] or 0), amostra=True) is None][:1]
        if not cabe and cands:
            res.append({"chave": cands[0]["chave"], "destino": d, "ok": True, "modo": "download adiado",
                        "detalhe": "nenhuma cópia cabe no saldo de amostra de hoje — fica para o próximo dia "
                                   "(zera 00:00 UTC); " + (rc.pode("baixar", cands[0]["url"], int(cands[0]["bytes"]
                                                                                              or 0), True) or "")})
        for r in cabe:
            with tempfile.TemporaryDirectory(dir=_tmp_base()) as td:
                p = Path(td) / "t"
                ok, err = rc.baixar(r["url"], p, nbytes=int(r["bytes"] or 0), amostra=True)
                if err == SEM_ARQUIVO:
                    # o provedor recusou o download; a cópia só passa se a LISTAGEM provar tamanho e hash dela
                    st, _, det = conferir_copia(rc, d, r["chave"], r["bytes"], r["md5"], r["sha1"],
                                                permitir_download=False, remoto=r["url"])
                    res.append({"chave": r["chave"], "destino": d, "ok": st == "ok", "modo": "download adiado",
                                "detalhe": SEM_ARQUIVO + ("" if st == "ok" else f"; listagem: {st} {det}")})
                    continue
                if not ok and not rc.acessivel(DESTINOS[d]):
                    # 25/12/2026: it-campo desligado = HD2 fora; a VM-2 abortava todo ciclo e parou de liberar disco
                    res.append({"chave": r["chave"], "destino": d, "ok": True, "modo": "download adiado",
                                "detalhe": "destino fora do ar — " + (err or "")[-200:]})
                    continue
                h = hashes(p)[0] if ok and p.exists() else None
                res.append({"chave": r["chave"], "destino": d, "ok": h == r["md5"], "modo": "download",
                            "detalhe": "" if h == r["md5"] else (err or f"hash {h} ≠ {r['md5']}")[-300:]})
    return res


def exportar_indice(con: sqlite3.Connection, rc: Rclone, maq: str | None = None) -> dict[str, str]:
    """Cópia do índice em DOIS provedores: o principal + o 1º remoto de `segunda_copia` que o pré-voo aceitar
    (o índice é insubstituível e não pode morar só numa máquina). Ver `indice_exportado`."""
    maq = maq or maquina()
    principal = NUVENS["principal"]
    with tempfile.TemporaryDirectory(dir=_tmp_base()) as td:
        snap = Path(td) / f"{maq}.db"
        dst = sqlite3.connect(str(snap))
        con.backup(dst)
        dst.close()
        md5, sha1 = hashes(snap)
        out = {}
        for vaga in POLITICA["insubstituivel"]:
            for d in vaga:
                if d not in INDICE_REMOTO:
                    continue
                u = f"{INDICE_REMOTO[d]}/{maq}.db"
                pulo = rc.pode_enviar(d, snap.stat().st_size, alvo=u) if len(vaga) > 1 else None
                if pulo:
                    out[d] = "pulado: " + pulo[:250]
                    continue
                # 25/12/2026: no disco externo a troca do índice em uso por outra máquina dá «permission denied» e a gravação
                # de 2 GB às vezes dá «cannot allocate memory»; sem a 2ª cópia, 11 dos 19 ciclos do it-campo abortaram sem liberar o
                # que já estava guardado. O segundo lugar nunca é lido por ninguém: a troca lá não disputa com leitor.
                lugares, em_disco = [u], (NUVENS["remotos"].get(d) or {}).get("tipo") == "local"
                if em_disco:
                    lugares.append(f"{INDICE_REMOTO[d]}/{maq}.reserva.db")
                for u in lugares:
                    ok, err = rc.enviar(snap, u, sem_comparar=True) if em_disco else rc.enviar(snap, u)
                    if not ok and err.startswith("RECUSADO"):
                        break
                    bom = conferir_copia(rc, d, "", snap.stat().st_size, md5, sha1, remoto=u)[0] == "ok"
                    if bom:
                        break
                if not ok and err.startswith("RECUSADO"):
                    out[d] = err[:300]
                    continue
                out[d] = "ok" if bom else f"falhou {err[-200:]}"
                if bom:
                    if (NUVENS["remotos"].get(d) or {}).get("limpar_versoes"):     # 16/12/2026: B2 versiona
                        ok_v, err_v = rc.limpar_versoes(INDICE_REMOTO[d])
                        if not ok_v:
                            out[f"{d} versões antigas"] = f"não limpas: {err_v[-200:]}"
                    break
        out.setdefault(principal, "não tentado")
    return out


def indice_exportado(out: dict[str, str]) -> bool:
    """Principal 'ok' e pelo menos um remoto de `segunda_copia` 'ok'."""
    return vagas_satisfeitas("insubstituivel", {d for d, s in out.items() if s == "ok"})


def _copia_integra(p: Path) -> bool:
    """Tira o diário que sobrou da versão anterior e confere a cópia nova; estragada, ela sai (a fonte continua na nuvem)."""
    for aux in ("-wal", "-shm"):
        Path(f"{p}{aux}").unlink(missing_ok=True)
    try:
        con = _abrir_copia(p)
        try:
            bom = con.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.DatabaseError:
        bom = False
    if not bom:
        p.unlink(missing_ok=True)
    return bom


def sincronizar_indices(rc: Rclone | None = None) -> dict[str, str]:
    """Baixa os índices das outras máquinas. O principal vem primeiro: é o único que recebe TODA exportação; a 2ª cópia muda de
    provedor e envelhece (25/12/2026: VM-2 e VM-3 usavam o índice da VM-1 de 21/12, do HD2, com o de hoje no Drive).
    Cópia interrompida deixa um `.partial` do tamanho do índice (5,3 GB na VM-2): sai na sincronização seguinte."""
    rc = rc or Rclone()
    out = {}
    d = dir_indices_outros()
    d.mkdir(parents=True, exist_ok=True)
    for resto in d.glob("*.db.*.partial"):
        if resto.stat().st_mtime < time.time() - PARTIAL_VELHO_S:
            resto.unlink(missing_ok=True)
    principal = NUVENS["principal"]
    bases = [INDICE_REMOTO[n] for n in dict.fromkeys((principal, *DISCOS_DO_INDICE, *PREFERENCIA_DOWNLOAD)) if n in INDICE_REMOTO]
    for maq in ("vm1", "vm2", "vm3", "itcampo"):
        if maq == maquina():
            continue
        alvo, falta = d / f"{maq}.db", d / f"{maq}.por_conferir"      # a marca sobrevive à morte entre baixar e conferir
        for base in bases:
            antes = alvo.stat().st_mtime_ns if alvo.exists() else 0
            devia = falta.exists()
            falta.touch()
            ok, _ = rc.baixar(f"{base}/{maq}.db", alvo)
            igual = alvo.exists() and alvo.stat().st_mtime_ns == antes
            bom = ok and (igual and not devia or _copia_integra(alvo))              # sem mudança, já foi conferida
            if bom or (igual and not devia):
                falta.unlink(missing_ok=True)
            if bom:
                out[maq] = base
                break
        else:
            out[maq] = "não encontrado"
    return out


def resumo(con: sqlite3.Connection | None = None) -> dict:
    out: dict = {"indices": [str(b) for b in bancos()], "por_maquina_classe": [], "copias": [], "externos": []}
    for db in bancos():
        c = conectar(db)
        out["por_maquina_classe"] += [dict(r) for r in c.execute(
            "SELECT maquina, classe, natureza, COUNT(*) unidades, SUM(n_membros) arquivos, "
            "ROUND(SUM(bytes)/1e9,2) gb FROM unidades GROUP BY 1,2,3 ORDER BY gb DESC")]
        out["copias"] += [dict(r) for r in c.execute(
            "SELECT destino, status, COUNT(*) n, ROUND(SUM(bytes)/1e9,2) gb FROM copias GROUP BY 1,2")]
        out["externos"] += [dict(r) for r in c.execute(
            "SELECT origem, status, COUNT(*) n, ROUND(SUM(bytes)/1e9,2) gb FROM externos GROUP BY 1,2")]
        out.setdefault("remotos", []).extend(dict(r) for r in c.execute(
            "SELECT remoto, COUNT(*) objetos, ROUND(SUM(bytes)/1e9,2) gb FROM remotos GROUP BY 1"))
        c.close()
    return out


def conferir(con: sqlite3.Connection, rc: Rclone, amostra: int = 20) -> list[dict]:
    rows = con.execute("SELECT c.chave, c.destino, c.url, u.bytes, u.md5, u.sha1 FROM copias c JOIN unidades u "
                       "USING(chave) WHERE c.status='ok'").fetchall()
    res = []
    for r in random.sample(rows, min(amostra, len(rows))):
        st, ht, det = conferir_copia(rc, r["destino"], r["chave"], r["bytes"], r["md5"], r["sha1"],
                                     permitir_download=False, remoto=r["url"])
        if st == "nao_conferida":
            res.append({"chave": r["chave"], "destino": r["destino"], "status": st, "detalhe": det})
            continue
        if st not in ("ok", "sem_hash"):
            con.execute("UPDATE copias SET status=?, detalhe=? WHERE chave=? AND destino=?",
                        (st, det, r["chave"], r["destino"]))
        else:
            con.execute("UPDATE copias SET conferido_em=? WHERE chave=? AND destino=?",
                        (agora(), r["chave"], r["destino"]))
        con.commit()                        # antes da próxima consulta à nuvem, que não pode segurar a trava do índice
        res.append({"chave": r["chave"], "destino": r["destino"], "status": st, "detalhe": det})
    return res


def reabilitar_copias(con: sqlite3.Connection, rc: Rclone, limite: int = 60, prazo_s: int = 600) -> dict[str, int]:
    """Olha de novo as cópias dadas como sumidas ou não conferidas, das que esperam há mais tempo para as mais novas. A que
    está lá com tamanho e hash certos volta a 'ok' (25/12/2026: 159 de 276 «sumidas» do Drive e do HD2 estavam inteiras,
    e 54 delas eram a única cópia do índice). Não marca o ciclo: isto nunca autoriza apagar o arquivo local."""
    fim, out = time.time() + prazo_s, {"olhadas": 0, "voltaram": 0}
    for r in con.execute("SELECT c.chave, c.destino, c.url, u.bytes, u.md5, u.sha1 FROM copias c JOIN unidades u "
                         "USING(chave) WHERE c.status IN ('sumida','nao_conferida') "
                         "ORDER BY c.conferido_em LIMIT ?", (limite,)).fetchall():
        if time.time() > fim:
            break
        if r["destino"] not in DESTINOS or rc.pode("stat", r["url"]) is not None:
            continue
        st, htipo, det = conferir_copia(rc, r["destino"], r["chave"], r["bytes"], r["md5"], r["sha1"],
                                        permitir_download=False, remoto=r["url"])
        out["olhadas"] += 1
        if st == "ok":
            out["voltaram"] += 1
            con.execute("UPDATE copias SET status='ok', hash_tipo=?, hash=?, conferido_em=?, detalhe='estava lá' "
                        "WHERE chave=? AND destino=?", (htipo, r["md5"] if htipo.startswith("md5") else r["sha1"],
                                                        agora(), r["chave"], r["destino"]))
        else:
            con.execute("UPDATE copias SET conferido_em=? WHERE chave=? AND destino=?",
                        (agora(), r["chave"], r["destino"]))
        con.commit()
    return out


# ── consolidação do frio legado (R2 × B2 iguais, 21/11) ────────────────────────────────────────────────
def classe_por_caminho(caminho: str) -> str:
    c, nome = caminho.lower(), caminho.rsplit("/", 1)[-1].lower()
    if "compliance" in nome and (".db" in nome or nome.endswith(".zst")):
        return "backup_db"
    if "/sei_cache/" in c or "/sei_pdfs/" in c:
        return "sei_cache"
    if "/sei_texto/" in c:
        return "sei_texto"
    if "/tse_cache/" in c:
        return "tse"
    if any(k in c for k in ("/contasrio/", "/ajovem_folhas/", "/tfe_cache/", "/pcrj_opendata/", "/cge_paineis/")):
        return "coleta_cache"
    if "/vm2_quarentena/" in c:
        return "quarentena"
    if "/vm2_substituidos/" in c or "/sei_arquivo_substituido/" in c or "/_substituido" in c:
        return "substituido"
    return "trabalho"                    # na dúvida, insubstituível (duas cópias)


def consolidar_legado(con: sqlite3.Connection, rc: Rclone, aplicar: bool = False,
                      ignorar: set[str] | None = None, maq: str | None = None) -> list[dict]:
    """`frio/` do R2 e do B2 eram cópias iguais (offload-nuvem.sh) e o R2 recebeu o re-obtível da VM-2 em 21/11:
    os dois passaram dos 10 GB grátis. Política: re-obtível → só o principal (Drive); insubstituível → principal
    + o que couber no grátis (fica onde está). Só o prefixo desta máquina (`<maq>/…`: o índice dela é quem sabe
    dos pacotes). Conferência pela LISTAGEM (uma `lsjson -R --hash` por remoto, antes e depois da cópia — o
    `stat` de um objeto no Drive leva 1–2 min com o cliente OAuth compartilhado): só o re-obtível cuja cópia no
    principal tem o MESMO tamanho e o MESMO md5 da listagem é apagado do R2 e do B2. `ignorar`: caminhos que
    não vão ao Drive nem ficam (duplicata provada à parte)."""
    maq = maq or maquina()
    principal = NUVENS["principal"]
    pref = f"{maq}/"

    def lista(d: str) -> dict | None:
        itens = rc.listar(f"{DESTINOS[d]}/{maq}")
        if d == principal and not itens and _guarda_copia(con, d, pref):
            raise ErroArmazenamento(f"listagem do principal ({d}) falhou ou veio vazia, e o índice tem cópias lá — nada muda")
        return None if itens is None else {pref + i["Path"]: i for i in itens}

    def hs(i: dict) -> dict:
        return {k.lower(): (v or "").lower() for k, v in ((i or {}).get("Hashes") or {}).items()}

    def no_principal(gd: dict, path: str, tam: int, md5: str) -> str:
        g = gd.get(path)
        if g is None:
            return "sumida"
        if int(g.get("Size", -1)) != tam:
            return "divergente"
        h = hs(g).get("md5")
        return "ok" if h == md5 else ("divergente" if h else "sem_hash")

    r2, b2, gd = lista("r2"), lista("b2"), lista(principal)
    if not r2:
        raise ErroArmazenamento("listagem do R2 vazia ou falhou — nada a consolidar")
    if gd is None:
        raise ErroArmazenamento(f"listagem do principal ({principal}) falhou — sem ela nada sai do R2/B2")
    regs = []
    for path, o in sorted(r2.items()):
        if ignorar and path in ignorar:
            continue
        ja = con.execute("SELECT classe FROM unidades WHERE chave=?", (path,)).fetchone()
        classe = ja["classe"] if ja else classe_por_caminho(path)
        tam = int(o.get("Size", -1))
        md5 = hs(o).get("md5") or rc.hash_baixando(url("r2", path), "md5", tam) or ""
        reg = {"path": path, "classe": classe, "natureza": CLASSES[classe], "bytes": tam, "md5": md5,
               "_no_indice": bool(ja)}
        if not md5:
            reg[principal] = "sem md5 no R2"
        else:
            reg[principal] = no_principal(gd, path, tam, md5)
        b = (b2 or {}).get(path)
        reg["b2"] = "não listado" if b2 is None else ("ausente" if not b else
                                                       ("ok" if int(b.get("Size", -2)) == tam else "divergente"))
        reg["_b2_sha1"] = hs(b).get("sha1", "") if b else ""
        regs.append(reg)
    if aplicar:
        faltam = [r for r in regs if r["md5"] and r[principal] != "ok"]
        copiados = len(faltam)
        for i in range(0, len(faltam), 100):              # lotes de 100: uma falha não perde a rodada inteira
            lote = faltam[i:i + 100]
            ok, err = rc.copiar_lote(f"{DESTINOS['r2']}/{maq}", f"{DESTINOS[principal]}/{maq}",
                                     [(r["path"][len(pref):], r["bytes"]) for r in lote])
            if not ok:
                for r in lote:
                    r["erro_copia"] = err[-200:]
        if copiados:
            gd = lista(principal)
            if gd is None:
                raise ErroArmazenamento("relistagem do principal falhou depois da cópia — nada sai do R2/B2")
            for reg in regs:
                if reg["md5"]:
                    reg[principal] = no_principal(gd, reg["path"], reg["bytes"], reg["md5"])
    out = []
    for reg in regs:
        path, tam, md5, nat, classe = reg["path"], reg["bytes"], reg["md5"], reg["natureza"], reg["classe"]
        if not reg.pop("_no_indice"):        # o que o índice não conhecia entra como arquivo (nunca rebaixa pacote)
            con.execute("INSERT OR IGNORE INTO unidades(chave, maquina, origem, tipo, classe, natureza, processo, "
                        "cnpj, bytes, md5, sha1, n_membros, criado_em, ciclo, assinatura) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (path, maq, "/home/ubuntu/" + path.split("/", 1)[1], "arquivo", classe, nat,
                         processo_de(path), cnpj_de(path), tam, md5, reg["_b2_sha1"], 1, agora(),
                         "consolidacao-legado", ""))
            con.execute("INSERT OR IGNORE INTO membros VALUES(?,?,?,?,?,?,?,?,?)",
                        (maq, "/home/ubuntu/" + path.split("/", 1)[1], path, "", tam, md5,
                         processo_de(path), cnpj_de(path), "antes de 21/11 (offload-nuvem.sh)"))
        b2sha = reg.pop("_b2_sha1")
        for d, s_ in ((principal, reg[principal]), ("b2", reg["b2"]), ("r2", "ok")):
            if s_ in ("ausente", "não listado") or (d == principal and not md5):
                continue
            con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (path, d, url(d, path), s_, "sha1" if d == "b2" else "md5", b2sha if d == "b2" else md5,
                         tam, None, agora(), "consolidacao-legado" if s_ == "ok" else None, "listagem"))
        con.commit()
        sai = []
        if nat == "reobtivel" and reg[principal] == "ok":
            sai = ["r2"] + (["b2"] if reg["b2"] in ("ok", "divergente") else [])
        reg["sai"] = sai
        if aplicar:
            for d in sai:
                journal(con, "apagar_nuvem", url(d, path), f"fica: {principal} (tamanho e md5 da listagem conferidos)",
                        "consolidacao-legado")
                ok, err = rc.apagar(url(d, path))
                if ok:
                    con.execute("DELETE FROM copias WHERE chave=? AND destino=?", (path, d))
                    con.commit()
                    if rc.orcamento is not None:
                        rc.orcamento.somar_uso(d, -tam)
                else:
                    reg.setdefault("erros", []).append(f"{d}: {err[-200:]}")
        out.append(reg)
    return out


# ── retenção de uma série de backups (tools/backup_compliance.sh diário, 24/11) ──────────────────────────────
_RX_DATA_CHAVE = re.compile(r"(\d{8})-\d{6}")


def idade_da_chave(chave: str, hoje: dt.date | None = None) -> int | None:
    """Dias desde o carimbo AAAAMMDD-HHMMSS do nome; None se a chave não tem carimbo (não se sabe a idade)."""
    m = _RX_DATA_CHAVE.search(chave.rsplit("/", 1)[-1])
    if not m:
        return None
    try:
        d = dt.datetime.strptime(m.group(1), "%Y%m%d").date()
    except ValueError:
        return None
    return ((hoje or dt.date.today()) - d).days


def podar(con: sqlite3.Connection, rc: Rclone, prefixo: str, manter_principal: int, manter_outros: int,
          aplicar: bool = False, dias_principal: int = 0, arquivo: str | None = None) -> list[dict]:
    """Retenção de uma SÉRIE (uma unidade por execução, chaves com o mesmo `prefixo` e carimbo no nome, então a
    ordem da chave é a do tempo): no principal ficam as `manter_principal` mais novas E toda unidade com até
    `dias_principal` dias; em cada outro remoto, as `manter_outros` mais novas DAQUELE remoto. TRAVA: se a unidade
    mais nova da série não tem a política cumprida (cópias `ok` que satisfazem a natureza dela), nada sai — backup
    de hoje que falhou não apaga os de ontem.
    `arquivo` (15/12/2026, dono: «isso não é pra acontecer» + «mais de 30 dias deve ir pro hd2»): o remoto de
    arquivamento. Antes de a unidade sair do principal ela é copiada para lá e o hash é conferido; sem cópia `ok`
    no arquivo, nada sai do principal. No arquivo nada é podado. E nenhuma cópia sai se for a última `ok` da
    unidade — retenção nunca apaga um backup inteiro.
    Journal antes de cada apagar; a cópia sai do índice só depois que o remoto confirmou; unidade sem cópia
    nenhuma sai do índice. Sem `aplicar`: só o plano."""
    if manter_principal < 1 or manter_outros < 1:
        raise ValueError("manter_principal e manter_outros têm de ser ≥ 1")
    if arquivo is not None and arquivo not in DESTINOS:
        raise ValueError(f"remoto de arquivamento desconhecido: {arquivo}")
    like = prefixo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    serie = con.execute("SELECT chave, natureza FROM unidades WHERE chave LIKE ? ESCAPE '\\' ORDER BY chave DESC",
                        (like,)).fetchall()
    if not serie:
        return []
    ok_de = {r["chave"]: {c["destino"] for c in con.execute(
        "SELECT destino FROM copias WHERE chave=? AND status='ok'", (r["chave"],))} for r in serie}
    nova = serie[0]
    # o remoto de arquivamento vale pelo principal, como no `guardar` (reserva_principal, dono 15/12/2026): o Drive recusa
    # 2 em cada 3 envios de 3 GB e, sem isto, nada era podado em remoto nenhum
    vale = ok_de[nova["chave"]] | ({NUVENS["principal"]} if arquivo and arquivo in ok_de[nova["chave"]] else set())
    if nova["natureza"] not in POLITICA or not vagas_satisfeitas(nova["natureza"], vale):
        return [{"chave": nova["chave"], "acao": "nada sai",
                 "motivo": f"a mais nova não cumpre a política (cópias ok: {sorted(ok_de[nova['chave']])})"}]
    principal = NUVENS["principal"]
    ciclo = "podar-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = []
    # o principal por último: o arquivamento dele é o que garante que a unidade continua existindo
    destinos = sorted({c["destino"] for c in con.execute(
        "SELECT DISTINCT destino FROM copias WHERE chave LIKE ? ESCAPE '\\'", (like,))} - {arquivo},
        key=lambda d: (d == principal, d))
    for d in destinos:
        n = manter_principal if d == principal else manter_outros
        com = [r for r in serie if con.execute("SELECT 1 FROM copias WHERE chave=? AND destino=?",
                                               (r["chave"], d)).fetchone()]
        for r in com[n:]:
            if d == principal and dias_principal:
                idade = idade_da_chave(r["chave"])
                if idade is None or idade <= dias_principal:
                    continue
            c = con.execute("SELECT url, bytes FROM copias WHERE chave=? AND destino=?", (r["chave"], d)).fetchone()
            reg = {"chave": r["chave"], "destino": d, "url": c["url"], "acao": "sai"}
            out.append(reg)
            outras_ok = {x["destino"] for x in con.execute(
                "SELECT destino FROM copias WHERE chave=? AND status='ok' AND destino<>?", (r["chave"], d))}
            if d == principal and arquivo and arquivo not in outras_ok:
                reg["arquivar"] = arquivo
            elif not outras_ok:
                reg.update(acao="fica", motivo="última cópia ok da unidade")
                continue
            if not aplicar:
                continue
            if reg.get("arquivar"):
                u = con.execute("SELECT bytes, md5, sha1 FROM unidades WHERE chave=?", (r["chave"],)).fetchone()
                journal(con, "arquivar", r["chave"], f"{d} → {arquivo} antes da retenção", ciclo)
                ok, err = rc.copiar(c["url"], url(arquivo, r["chave"]), int(u["bytes"] or 0))
                st, htipo, det = conferir_copia(rc, arquivo, r["chave"], int(u["bytes"] or 0), u["md5"], u["sha1"])
                con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (r["chave"], arquivo, url(arquivo, r["chave"]), st, htipo,
                             u["md5"] if htipo.startswith("md5") else u["sha1"], u["bytes"], agora(), agora(),
                             ciclo if st == "ok" else None, det if ok else f"rclone falhou: {err[-200:]} | {det}"))
                con.commit()
                if st != "ok":
                    reg.update(acao="fica", motivo=f"arquivamento em {arquivo} não conferido: {st} {det}"[:300])
                    continue
            journal(con, "apagar_nuvem", c["url"], f"retenção: {d} guarda as {n} mais novas de {prefixo}", ciclo)
            ok, err = rc.apagar(c["url"])
            if not ok:
                reg.update(acao="erro", erro=err[-200:])
                continue
            con.execute("DELETE FROM copias WHERE chave=? AND destino=?", (r["chave"], d))
            if rc.orcamento is not None:
                rc.orcamento.somar_uso(d, -int(c["bytes"] or 0))
            if not con.execute("SELECT 1 FROM copias WHERE chave=?", (r["chave"],)).fetchone():
                con.execute("DELETE FROM membros WHERE chave=?", (r["chave"],))
                con.execute("DELETE FROM unidades WHERE chave=?", (r["chave"],))
            con.commit()
            reg["acao"] = "saiu"
    return out


# ── o grátis que sobra: encher os remotos de `segunda_copia` até o alvo, por prioridade (dono 21/11) ──────────
def estado_nuvens(rc: Rclone) -> dict:
    """Uso real + alvo + consumo do dia/mês de cada remoto da config (o pré-voo, visível)."""
    out = {}
    for nome, cfg in NUVENS["remotos"].items():
        au = rc.orcamento.alvo_e_usado(nome, rc) if rc.orcamento else None
        u = (rc.orcamento.uso.get(nome) or {}) if rc.orcamento else {}
        cons = rc.orcamento.consumo(nome) if rc.orcamento else {}
        out[nome] = {"usado_gb": round(au[1] / 1e9, 2) if au else None,
                     "alvo_gb": round(au[0] / 1e9, 2) if au else None,
                     "total_gb": round((cfg.get("armazenamento_gb") or 0) or (u.get("total") or 0) / 1e9, 2),
                     "medido_por": u.get("como"),
                     "hoje": {k: v for k, v in (cons.get("dia") or {}).items() if k != "chave"},
                     "mes": {k: v for k, v in (cons.get("mes") or {}).items() if k != "chave"},
                     "esgotado_ate": cons.get("esgotado_ate")}
    return out


def snapshot_sqlite_gz(origem: Path, destino_gz: Path) -> Path:
    """Cópia CONSISTENTE de um banco vivo (API de backup do SQLite, em lotes com pausa: não trava escritores),
    `quick_check` e gzip -1 (nice/ionice). Nunca toca o original.
    Em WAL a leitura fica aberta do começo ao fim: sem isso, cada gravação de outro processo entre dois lotes faz o SQLite
    RECOMEÇAR a cópia do zero (23/12/2026: 13,9 GB escritos para uma base de 9,7 GB; o backup estourava 3 h). Fora do WAL
    a leitura aberta travaria quem grava: ali segue lote a lote."""
    cru = destino_gz.with_suffix("")
    cru.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(str(origem), timeout=120)
    b = sqlite3.connect(str(cru))
    if s.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
        s.execute("BEGIN")
        s.execute("SELECT count(*) FROM sqlite_master").fetchone()      # é a 1ª leitura que fixa o instante
    with b:
        s.backup(b, pages=4000, sleep=0.02)
    b.close()
    s.close()
    chk = sqlite3.connect(str(cru)).execute("PRAGMA quick_check(1)").fetchone()[0]
    if chk != "ok":
        cru.unlink(missing_ok=True)
        raise ErroArmazenamento(f"quick_check do snapshot de {origem}: {chk}")
    pre = [x for x in (["nice", "-n", "19"], ["ionice", "-c3"]) if shutil.which(x[0])]
    subprocess.run([*sum(pre, []), "gzip", "-1", "-f", str(cru)], check=True)
    return destino_gz


def encher(con: sqlite3.Connection, rc: Rclone, aplicar: bool = False, itens: list | None = None,
           remotos: list | None = None) -> list[dict]:
    """Ocupa o grátis que sobra nos remotos de `enchimento.remotos` (B2, R2) com os itens da config, NA ORDEM
    (insubstituível primeiro), até o alvo de cada um (limite − margem − reserva, medido no remoto). Cada item
    também fica no principal. Chave estável por item (`<maq>/<caminho>.gz`): o snapshot novo substitui o velho
    (espaço limitado não acumula). Item que não cabe num remoto é pulado nele (um menor depois ainda pode
    caber) — isso não é recusa; recusa de operação (dia/mês) é, e vai para `orcamento.recusas`.
    Sem `aplicar`: só o plano, pelo tamanho CRU do arquivo (teto: o .gz é menor)."""
    cfg = NUVENS.get("enchimento", {})
    itens = itens if itens is not None else cfg.get("itens", [])
    remotos = [r for r in (remotos or cfg.get("remotos", [])) if r in NUVENS["remotos"]]
    principal = NUVENS["principal"]
    maq = maquina()
    ciclo = "encher-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = []
    todos = remotos
    for it in itens:
        remotos = [r for r in it.get("remotos", todos) if r in todos]     # item pode excluir um remoto
        src = Path(it["caminho"]).expanduser()
        src = src if src.is_absolute() else HOME / src
        reg = {"item": it["nome"], "origem": str(src)}
        out.append(reg)
        if not src.is_file():
            reg["status"] = "ausente"
            continue
        sqlite_ = it.get("tipo") == "sqlite"
        original = Path(str(src) + ".gz") if sqlite_ else src
        chave = chave_de(original, maq)
        # o que a mesma chave já ocupa em cada remoto (o novo substitui): pelo índice, sem `stat` (1–2 min no Drive)
        antigos = {d: int((con.execute("SELECT bytes FROM copias WHERE chave=? AND destino=? AND status='ok'",
                                       (chave, d)).fetchone() or [0])[0] or 0) for d in [principal, *remotos]}
        estimado = src.stat().st_size
        cabem = [d for d in remotos if rc.pode_enviar(d, estimado, substitui=antigos[d]) is None]
        # o .gz de um banco SQLite raramente fica abaixo de 1/4 do cru: abaixo disso nem vale gerar o snapshot
        talvez = cabem + [d for d in remotos if d not in cabem and sqlite_
                          and rc.pode_enviar(d, estimado // 4, antigos[d]) is None]
        reg.update(chave=chave, estimado_gb=round(estimado / 1e9, 3), destinos_plano=[principal, *cabem],
                   talvez_comprimido=[d for d in talvez if d not in cabem])
        if not talvez:
            reg["status"] = "não cabe em nenhum remoto grátis"
            continue
        if not aplicar:
            reg["status"] = "plano"
            continue
        with tempfile.TemporaryDirectory(dir=_tmp_base()) as td:
            arq = snapshot_sqlite_gz(src, Path(td) / (src.name + ".gz")) if sqlite_ else src
            n = arq.stat().st_size
            u = unidade_arquivo(arq, it.get("classe", "backup_db"), original=original, maq=maq)
            u.chave = chave
            destinos = [principal] + [d for d in remotos if rc.pode_enviar(d, n, substitui=antigos[d]) is None]
            registrar_unidade(con, u, ciclo)
            res = {}
            for d in destinos:
                res[d] = _enviar_a(con, rc, u, d, ciclo, substitui=antigos[d] if d != principal else 0)
            reg.update(bytes_gb=round(n / 1e9, 3), copias=res,
                       status="ok" if res.get(principal) == "ok" and len(copias_ok(res)) >= 2 else "incompleto")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m compliance_agent.armazenamento", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("onde"); p.add_argument("consulta")
    p = sub.add_parser("obter"); p.add_argument("caminho"); p.add_argument("--restaurar", action="store_true")
    p = sub.add_parser("guardar"); p.add_argument("arquivo"); p.add_argument("--classe", required=True)
    p.add_argument("--apagar-local", action="store_true")
    p.add_argument("--reserva-principal", default=None, help="remoto que ocupa a vaga do principal se ele recusar")
    sub.add_parser("resumo")
    p = sub.add_parser("conferir"); p.add_argument("--amostra", type=int, default=20)
    sub.add_parser("sincronizar")
    sub.add_parser("importar")
    sub.add_parser("inventariar")
    p = sub.add_parser("consolidar-legado"); p.add_argument("--aplicar", action="store_true")
    p.add_argument("--ignorar", nargs="*", default=[])
    sub.add_parser("nuvens")
    p = sub.add_parser("podar", help="retenção de uma série de backups (chaves com o mesmo prefixo)")
    p.add_argument("--prefixo", required=True); p.add_argument("--manter-principal", type=int, required=True)
    p.add_argument("--manter-outros", type=int, required=True); p.add_argument("--aplicar", action="store_true")
    p.add_argument("--dias-principal", type=int, default=0, help="no principal fica também tudo com até N dias")
    p.add_argument("--arquivo", default=None, help="remoto que recebe (hash conferido) o que sai do principal")
    p = sub.add_parser("repassar", help="envia ao destino, pelo it-campo, a unidade que já está no HD de lá")
    p.add_argument("chave"); p.add_argument("--para", default="gdrive")
    p = sub.add_parser("encher"); p.add_argument("--aplicar", action="store_true")
    p.add_argument("--item", nargs="*", default=None, help="só estes itens da config (nome)")
    p = sub.add_parser("repetidos", help="apaga do remoto as cópias idênticas que nenhum índice referencia")
    p.add_argument("--aplicar", action="store_true"); p.add_argument("--limite", type=int, default=None)
    a = ap.parse_args(argv)
    if a.cmd == "onde":
        rs = onde(a.consulta)
        for r in rs[:200]:
            print(json.dumps(r, ensure_ascii=False, default=str))
        print(f"# {len(rs)} registro(s) no índice das nuvens", file=sys.stderr)
        nos = _onde_nos(a.consulta)
        for r in nos:
            print(json.dumps({**r, "indice": "inventario_arquivo"}, ensure_ascii=False, default=str))
        return 0 if rs or nos else 1
    if a.cmd == "obter":
        print(obter(a.caminho, restaurar=a.restaurar))
        return 0
    if a.cmd == "guardar":
        print(json.dumps(guardar(a.arquivo, a.classe, apagar_local=a.apagar_local,
                                     reserva_principal=a.reserva_principal), ensure_ascii=False))
        return 0
    if a.cmd == "resumo":
        print(json.dumps(resumo(), ensure_ascii=False, indent=1, default=str))
        return 0
    con = conectar()
    if a.cmd == "conferir":
        r = conferir(con, Rclone(), a.amostra)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if all(x["status"] in ("ok", "sem_hash") for x in r) else 2
    if a.cmd == "sincronizar":
        print(json.dumps(sincronizar_indices(), ensure_ascii=False))
        return 0
    if a.cmd == "importar":
        print(json.dumps(importar_manifestos(con), ensure_ascii=False))
        return 0
    if a.cmd == "nuvens":
        print(json.dumps(estado_nuvens(Rclone()), ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "repassar":
        status = repassar(con, Rclone(), a.chave, a.para)
        print(json.dumps({"chave": a.chave, a.para: status}, ensure_ascii=False))
        return 0 if status == "ok" else 2
    if a.cmd == "podar":
        rc = Rclone()
        r = podar(con, rc, a.prefixo, a.manter_principal, a.manter_outros, aplicar=a.aplicar,
                  dias_principal=a.dias_principal, arquivo=a.arquivo)
        for x in r:
            print(json.dumps(x, ensure_ascii=False))
        return 2 if any(x["acao"] == "erro" for x in r) else 0
    if a.cmd in ("consolidar-legado", "encher"):
        rc = Rclone()
        if a.cmd == "encher":
            its = [i for i in NUVENS.get("enchimento", {}).get("itens", []) if not a.item or i["nome"] in a.item]
            r = encher(con, rc, aplicar=a.aplicar, itens=its)
        else:
            r = consolidar_legado(con, rc, aplicar=a.aplicar, ignorar=set(a.ignorar))
        for x in r:
            print(json.dumps(x, ensure_ascii=False))
        for m in (rc.orcamento.recusas if rc.orcamento else []):
            print("RECUSADO", m, file=sys.stderr)
        return 0 if not (rc.orcamento and rc.orcamento.recusas) else 3
    if a.cmd == "repetidos":
        # 16/12/2026: antes só no `zelador_vm1_aplicar` (1º domingo do mês) — 1.070 repetições / 2,58 GB esperando
        rc, falhou = Rclone(), False
        for nome in [n for n, v in NUVENS["remotos"].items() if v.get("apagar_repetidos")]:
            r = apagar_repetidos(con, rc, nome, aplicar=a.aplicar, ciclo=f"repetidos-{maquina()}-{time.strftime('%Y%m%d-%H%M%S')}",
                                 limite=a.limite)
            falhou = falhou or bool(r["falhas"])
            print(json.dumps({"remoto": nome, **{k: v for k, v in r.items() if k != "falhas"},
                              "falhas": r["falhas"][:5]}, ensure_ascii=False))
        return 2 if falhou else 0
    if a.cmd == "inventariar":
        r = inventariar_nuvens(con, Rclone())
        print(json.dumps({k: (v if k != "copias_sumidas_ou_divergentes" else len(v)) for k, v in r.items()},
                         ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
