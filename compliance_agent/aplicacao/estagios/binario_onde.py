# -*- coding: utf-8 -*-
"""Índice de ONDE está cada binário capturado (tabela `binario_onde`, captura_006 — dono 29/11/2026: «tem que ter
índice nisso tudo»).

Cada nó tem uma cópia PARCIAL da pasta de captura (e o HD externo do it-campo guarda o que saiu das VMs): o localizador
adivinhava — o próprio disco, uma cópia da VM-2 — e desistia. Agora: todo arquivo achado com sha conferido é
REGISTRADO, e o que falta aqui é BUSCADO no nó que o índice aponta, para `data/binario_cache/<sha256>.pdf` (nunca
dentro da pasta de captura: os manifestos dos nós diferem e um nome igual pode ser de outro documento). Cópia que não
confere mais (apagada, outro sha) sai do índice."""
from __future__ import annotations

import hashlib
import logging
import os
import socket
import subprocess
import time
from pathlib import Path

from compliance_agent.sinal_de_vida import pulsar

log = logging.getLogger(__name__)

# como ESTE nó alcança os outros por ssh (o it-campo não serve arquivo do WSL por ssh: o que só ele tem roda nele)
# 21/12/2026: a VM-3 captura desde 18/12 e não estava aqui: 101 de 115 textos em quarentena tinham o PDF nela.
SSH_DO_NO = {"vm1": "vm1-ts", "vm2": "vm2-ts", "vm3": "vm3-ts", "itcampo": "it-campo"}
# 16/12/2026: o it-campo é Windows — o ssh cai no PowerShell e o rsync roda no WSL. Sem ele aqui, o índice dizia onde
# estava o binário (e3 no it-campo) e o localizador não sabia buscar: 507 textos em fila com «não está no disco».
RSYNC_REMOTO = {"itcampo": "wsl -e rsync"}
NO_HD = "itcampo-hd"


def no_atual() -> str:
    """O nó que o supervisor declarou ao job (`JFN_NO`); fora do fluxo, o nome da máquina."""
    return (os.environ.get("JFN_NO") or socket.gethostname()).strip()


def _ssh_do_no(no: str) -> str | None:
    extra = dict(x.split("=", 1) for x in (os.environ.get("JFN_NO_SSH") or "").split(",") if "=" in x)
    return extra.get(no) or SSH_DO_NO.get(no)


def no_fora(no: str | None) -> bool:
    """O nó (ou o HD ligado nele) está desligado ou sem rede agora? O próprio nó e nome desconhecido nunca."""
    from compliance_agent import no_fora as NF
    no = "itcampo" if no == NO_HD else no
    host = _ssh_do_no(no) if no and no != no_atual() else None
    return bool(host) and NF.fora(host)


def nos_fora_com_copia(con, sha256: str, no_da_captura: str | None) -> list[str]:
    """Nós fora do ar onde o documento ainda pode estar: quem capturou, quem o índice aponta e o it-campo (dono do HD2, onde
    mora o arquivado). Enquanto algum estiver fora, «não achei» não quer dizer «não existe»."""
    nos = {no_da_captura, "itcampo", *(n for n, _ in (copias(con, sha256) if con is not None else ()))} - {None}
    return sorted({"itcampo" if n == NO_HD else n for n in nos if no_fora(n)})


ESPERA_NO_S = 3600
ENTRE_VARREDURAS_S = 600
JANELA_SEM_ALCANCE = 50_000
_SQL_SEM_ALCANCE = """
WITH na_fila AS MATERIALIZED (
  SELECT j.id, j.prioridade, j.disponivel_em, j.payload->>'sha256' AS sha, j.payload ? 'rel' AS legado FROM jobs j
  WHERE j.estado = 'fila' AND j.tipo = ANY(%(tipos)s::text[]) AND j.disponivel_em <= now()),
x AS MATERIALIZED (SELECT * FROM na_fila ORDER BY prioridade, disponivel_em, id LIMIT %(janela)s),
copias AS MATERIALIZED (
  SELECT sha256, bool_or(no <> ALL(%(fora)s::text[])) AS perto FROM {cap}.binario_onde GROUP BY sha256),
guardados AS MATERIALIZED (
  SELECT a.sha256, bool_or(jsonb_path_exists(CASE WHEN %(hd_fora)s THEN a.copias - 'hd2' - 'hd' ELSE a.copias END,
                                             '$.* ? (@ == "ok")')) AS perto
  FROM {cap}.arquivamento a WHERE a.apagado GROUP BY a.sha256)
SELECT x.id FROM x LEFT JOIN copias c ON c.sha256 = x.sha LEFT JOIN guardados g ON g.sha256 = x.sha
WHERE CASE WHEN x.sha IS NULL THEN x.legado AND %(hd_fora)s
           ELSE (c.sha256 IS NOT NULL OR g.sha256 IS NOT NULL) AND NOT coalesce(c.perto, false) AND NOT coalesce(g.perto, false) END"""


def adiar_sem_alcance(fora: list[str], tipos: tuple[str, ...], con=None, captura: str | None = None) -> int:
    """Os jobs de `tipos` que TAMBÉM só têm cópia nos nós fora do ar esperam juntos (1 h, sem gastar tentativa).
    25/12/2026: 25 mil dos 41 mil OCR estão só no it-campo; adiados um a um e reabertos de hora em hora, voltavam sempre à
    frente e a VM não chegava nos 13 mil que ela consegue ler. Uma máquina por vez; ocupada, segue sem esperar. Em blocos
    pequenos: a reserva, que espera a linha travada, segura os 4 nós.
    No mesmo dia: a VM-2, sem conseguir abrir o ssh da VM-3 cheia, adiou para TODOS os nós 870 mil jobs que a própria VM-3
    lê do disco dela. Quem tem batimento recente no banco está vivo e não entra aqui."""
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo.trava_disco import HEARTBEAT_MAX_S
    propria = con is None
    con = con if con is not None else fila.conectar()
    vivos = {r[0] for r in con.execute("SELECT no FROM nos WHERE heartbeat_em > now() - make_interval(secs => %s)",
                                       (HEARTBEAT_MAX_S,)).fetchall()}
    fora = [n for n in fora if n not in vivos]
    hd_fora, trava, n = "itcampo" in fora, fila.CHAVE_RESERVA + 1, 0
    try:
        if not fora or not con.execute("SELECT pg_try_advisory_lock(%s)", (trava,)).fetchone()[0]:
            return 0
        try:
            with con.transaction():
                con.execute("SET LOCAL jit = off")
                ids = [r[0] for r in con.execute(_SQL_SEM_ALCANCE.format(cap=f'"{captura or A.esquema_vigente(None)}"'), {
                    "tipos": list(tipos), "janela": JANELA_SEM_ALCANCE, "hd_fora": hd_fora,
                    "fora": [*fora, *([NO_HD] if hd_fora else [])]}).fetchall()]
            for i in range(0, len(ids), 200):
                n += con.execute(
                    "UPDATE jobs SET disponivel_em = now() + make_interval(secs => %s), erro_tipo = 'adiado', erro_resumo = %s "
                    "WHERE id IN (SELECT id FROM jobs WHERE id = ANY(%s) AND estado = 'fila' FOR UPDATE SKIP LOCKED)",
                    (ESPERA_NO_S, f"binário só em {', '.join(fora)} (fora do ar)", ids[i:i + 200])).rowcount
        finally:
            con.execute("SELECT pg_advisory_unlock(%s)", (trava,))
        return n
    finally:
        if propria:
            con.close()


def _vez_da_varredura(tipos: tuple[str, ...]) -> bool:
    """No máximo uma varredura a cada 10 min por máquina (marca em arquivo: cada job é um processo). 28/12/2026: ~mil textos de
    endereço desconhecido, no topo da fila, disparavam um a um os 11 s de banco sem afastar ninguém; a leitura da VM-3 caiu
    de 140 para 5 por minuto."""
    import tempfile
    import time
    m = Path(tempfile.gettempdir()) / f"jfn-sem-alcance-{os.getuid()}-{'-'.join(sorted(tipos))}"
    try:
        if time.time() - m.stat().st_mtime < ENTRE_VARREDURAS_S:
            return False
    except FileNotFoundError:
        pass
    m.touch()
    return True


def esperar_no(fora: list[str], tipos: tuple[str, ...], motivo: str) -> None:
    """Levanta `Adiado` por nó fora do ar, depois de afastar os outros jobs na mesma situação."""
    import psycopg
    from datetime import datetime, timedelta, timezone

    from compliance_agent.fluxo.fila import Adiado
    try:
        if _vez_da_varredura(tipos):
            adiar_sem_alcance(fora, tipos)
    except (psycopg.Error, RuntimeError) as e:            # a espera deste job não depende disso
        log.warning("não adiou os outros jobs sem alcance: %s: %s", type(e).__name__, str(e)[:200])
    raise Adiado(motivo, datetime.now(timezone.utc) + timedelta(seconds=ESPERA_NO_S))


def sha256_arquivo(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def registrar(con, sha256: str, no: str, caminho: Path | str, fonte: str, bytes_: int | None = None) -> None:
    con.execute("INSERT INTO binario_onde(sha256, no, caminho, bytes, fonte) VALUES (%s,%s,%s,%s,%s) "
                "ON CONFLICT (sha256, no, caminho) DO UPDATE SET visto_em = now(), bytes = excluded.bytes",
                (sha256, no, str(caminho), bytes_, fonte))


def esquecer(con, sha256: str, no: str, caminho: Path | str) -> None:
    con.execute("DELETE FROM binario_onde WHERE sha256 = %s AND no = %s AND caminho = %s", (sha256, no, str(caminho)))


def copias(con, sha256: str) -> list[tuple[str, str]]:
    return [(n, c) for n, c in con.execute("SELECT no, caminho FROM binario_onde WHERE sha256 = %s "
                                          "ORDER BY visto_em DESC", (sha256,))]


def tamanhos(con, sha256: str) -> dict[str, int | None]:
    return {str(c): b for c, b in con.execute("SELECT caminho, bytes FROM binario_onde WHERE sha256 = %s", (sha256,))}


def cache_local(raiz: Path) -> Path:
    return Path(raiz) / "data" / "binario_cache"


def na_guarda(caminho: Path | str) -> bool:
    """A porta tem cópia boa deste caminho exato? 01/01/2027: a linha do arquivo que o zelador levou à guarda era apagada na
    primeira procura, e 1.341 originais de 771 processos ficaram sem endereço (os 906 de nome conhecido, todos na guarda)."""
    from compliance_agent import armazenamento as ARM
    proc = ARM.processo_de(str(caminho))
    for db in (ARM.indices_para([proc]) if proc else ARM.bancos()):
        c = ARM.conectar(db)
        try:
            if c.execute("SELECT 1 FROM membros m JOIN copias k ON k.chave = m.chave WHERE m.caminho = ? AND k.status = 'ok' LIMIT 1",
                         (str(caminho),)).fetchone():
                return True
        finally:
            c.close()
    return False


def da_nuvem(caminho: Path | str, sha256: str, obter=None) -> Path | None:
    """A porta ÚNICA de armazenamento (`compliance_agent.armazenamento.obter`: índice próprio + Drive/B2/R2/MEGA)
    traz o arquivo arquivado a partir de `caminho`; vale só com o sha256 da versão."""
    if obter is None:
        from compliance_agent.armazenamento import obter
    try:
        p = Path(obter(caminho))
    except (OSError, RuntimeError, ValueError, LookupError):
        return None
    return p if p.is_file() and sha256_arquivo(p) == sha256 else None


def do_arquivo(con, sha256: str, obter=None) -> Path | None:
    """O MESMO conteúdo já arquivado pelo E7, por qualquer processo. 21/12/2026: PDF igual juntado em dois processos —
    um arquivou e apagou, o outro dizia «não está no disco» (12 binários, todos no frio sob o processo irmão)."""
    for (origem,) in con.execute("SELECT DISTINCT origem FROM arquivamento WHERE sha256 = %s AND apagado "
                                 "AND origem IS NOT NULL", (sha256,)).fetchall():
        if (p := da_nuvem(origem, sha256, obter)) is not None:
            registrar(con, sha256, no_atual(), p, "nuvem", p.stat().st_size)
            return p
    return None


def guardado_fora_de_alcance(con, sha256: str) -> str | None:
    """Onde o índice diz que o original arquivado está, quando ele existe e só não veio agora. 29/12/2026: na mudança do
    Drive para o HD2 (e quando o Google limita as descargas) o arquivo guardado virava «não está no disco» e ia à quarentena.
    Cópia dada como «sumida» não conta: essa é perda e tem de aparecer."""
    from compliance_agent import armazenamento as ARM
    linhas = con.execute("SELECT chave, em > now() - interval '1 day' FROM arquivamento WHERE sha256 = %s AND apagado "
                         "AND chave IS NOT NULL", (sha256,)).fetchall()
    for chave, _ in linhas:
        for db in ARM.bancos():
            c = ARM.conectar(db)
            try:
                r = c.execute("SELECT destino FROM copias WHERE chave = ? AND status = 'ok' LIMIT 1", (chave,)).fetchone()
            finally:
                c.close()
            if r:
                return f"{r[0]}:{chave}"
    return next((f"{chave} (índice ainda sem a cópia de hoje)" for chave, novo in linhas if novo), None)


PROCURA_VALE_S = 12 * 3600.0
PARCIAL_VALE_S = 1800.0


def _procura_vale(marca: Path, processo: str) -> bool:
    """A procura anterior ainda responde por este processo? 28/12/2026: o it-campo procurou com o índice da VM-3 de antes do
    pacote e marcou «completa»; o índice novo chegou, e 190 documentos guardados no HD2 foram à quarentena mesmo assim."""
    from compliance_agent import armazenamento as ARM
    try:
        idade, (conhecidos, _, estado) = time.time() - marca.stat().st_mtime, marca.read_text().partition(" ")
    except OSError:
        return False
    if idade >= (PARCIAL_VALE_S if estado == "parcial" else PROCURA_VALE_S):
        return False
    return conhecidos == str(ARM.quantos_guardados(processo))


def do_processo(con, processo: str, sha256: str, guardados=None) -> Path | None:
    """O conteúdo dentro de qualquer pacote que a porta guardou do processo, tenha o nome que tiver. Um job por processo
    de cada vez: ele põe no índice TUDO o que vê, e os outros documentos (`Adiado`) já o acham por `buscar`.
    24/12/2026: ~820 documentos perdidos de 5 processos reabriam todos os pacotes, um por um, na frente de 558 mil textos (o
    texto caiu de 7.000 para 600 por hora). Procura COMPLETA e sem achado vale 12 h para os irmãos: o que existia já está no
    índice, e o que falta vai logo à recaptura."""
    import fcntl
    from compliance_agent import armazenamento as ARM
    from compliance_agent.fluxo.fila import Adiado
    trava = ARM.cache_frio() / "conteudo" / f".{processo.replace('/', '_')}.trava"
    trava.parent.mkdir(parents=True, exist_ok=True)
    visto_em = trava.with_suffix(".visto")
    if _procura_vale(visto_em, processo):
        return None
    with open(trava, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Adiado(f"{processo}: outro trabalho já procura nos pacotes deste processo") from None
        achado, conhecidos = None, ARM.quantos_guardados(processo)      # antes: índice que chegar no meio reabre a procura
        try:
            for p in (guardados or ARM.guardados_do_processo)(processo):
                pulsar()
                visto = sha256_arquivo(p)
                registrar(con, visto, no_atual(), p, "nuvem", p.stat().st_size)
                # 23/12/2026: parava no achado, e cada documento relia e regravava no índice todos os anteriores ao dele
                if visto == sha256 and achado is None:
                    achado = p
            visto_em.write_text(f"{conhecidos} completa")
        except ARM.Indisponivel as e:
            log.warning("procura incompleta: %s", e)
            visto_em.write_text(f"{conhecidos} parcial")
        except (OSError, RuntimeError, ValueError, LookupError) as e:
            log.warning("%s: a procura nos pacotes parou: %s: %s", processo, type(e).__name__, str(e)[:200])
        return achado


def neste_no(con, sha256: str, raiz: Path) -> Path | None:
    """O binário que o índice diz estar NESTE nó (sha conferido), sem tocar a rede. Sai do índice a linha de
    arquivo trocado e a do que sumiu sem ir à guarda; a do que está na guarda fica, é por ela que `buscar` o traz."""
    destino = cache_local(raiz) / f"{sha256}.pdf"
    if destino.is_file() and sha256_arquivo(destino) == sha256:
        return destino
    aqui = no_atual()
    for no, caminho in copias(con, sha256):
        if no == aqui or (no == NO_HD and aqui == "itcampo"):
            p = Path(caminho)
            if p.is_file() and sha256_arquivo(p) == sha256:
                return p
            if p.is_file() or not na_guarda(caminho):
                esquecer(con, sha256, no, caminho)
    return None


def buscar(con, sha256: str, raiz: Path, rodar=subprocess.run, obter=None) -> Path | None:
    """Acha o binário pelo índice: cópia local (este nó ou o HD montado aqui) ou rsync de UM arquivo do nó que o
    tem para `data/binario_cache/<sha>.pdf`. Sha conferido sempre; cópia que não confere sai do índice."""
    from compliance_agent import no_fora as NF
    aqui = no_atual()
    destino = cache_local(raiz) / f"{sha256}.pdf"
    if (local := neste_no(con, sha256, raiz)) is not None:                               # local antes da rede
        return local
    for no, caminho in copias(con, sha256):                                              # as daqui que ficaram estão na guarda
        host = _ssh_do_no(no)
        if no == aqui or not host or no_fora(no):
            nuvem = da_nuvem(caminho, sha256, obter)
            if nuvem is not None:
                registrar(con, sha256, aqui, nuvem, "nuvem", nuvem.stat().st_size)
                return nuvem
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        rs = [f"--rsync-path={RSYNC_REMOTO[no]}"] if no in RSYNC_REMOTO else []
        r = rodar(["rsync", "-a", "--timeout=120", *rs, f"{host}:{caminho}", str(destino)], capture_output=True,
                  text=True, timeout=900)
        NF.anotar_rsync(host, r)
        if r.returncode == 0 and destino.is_file():
            if sha256_arquivo(destino) == sha256:
                registrar(con, sha256, aqui, destino, "localizador", destino.stat().st_size)
                return destino
            destino.unlink()
        nuvem = da_nuvem(caminho, sha256, obter)          # o nó não tem mais: foi para a nuvem pela porta única
        if nuvem is not None:
            registrar(con, sha256, aqui, nuvem, "nuvem", nuvem.stat().st_size)
            return nuvem
        if r.returncode == 23 and "No such file" in (r.stderr or "") and not na_guarda(caminho):   # sumiu de vez: a linha
            esquecer(con, sha256, no, caminho)                           # velha impedia a R6 de pedir a recaptura
    return None
