# -*- coding: utf-8 -*-
"""E7 em PACOTES: os originais de muitos `arquivar` saem num tar só (26/12/2026).

Um arquivo por job lia o original seis vezes, abria três `rclone` e gravava o índice de 2 GB a cada PDF, num disco já saturado:
461 mil na fila. Aqui o original é lido UMA vez, direto para o tar no destino final (o HD2 montado neste nó; sem ele, tar
local e `armazenamento.enviar_unidade`), e o tar gravado é relido inteiro: cada membro tem de dar o md5 lido na origem.

Ordem, e o que sobra se cair em cada ponto:
  1. grava `<chave>.tar.partial` + fsync ........ sobra um `.partial`; nenhum original foi tocado
  2. relê o tar, membro a membro ................ idem; membro que não confere derruba o pacote inteiro
  3. índice: unidade e membros .................. `retomar` relê o tar e o confirma, se ele chegou ao nome final
  4. nome final e cópia `ok` no índice .......... a próxima vez acha o membro no índice, relê o tar e só apaga
  5. PG `arquivamento` (apagado=false), journal, md5 da origem relido, unlink, apagado=true ... a retomada do E7 termina
A trava de OCR é a do E7 (`ocr_pendente`). `armazenamento.obter()` traz um membro isolado, como nos lotes do zelador.
O que não cabe aqui (item legado, original fora deste nó, versão trocada) segue pelo E7 avulso.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path

from compliance_agent import armazenamento as AR
from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente
from compliance_agent.aplicacao.estagios import arquivar as E7
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo import fila

PASTA = "pacotes_e7"
MAX_BYTES = 300 * 1000 * 1000
BLOCO = 1 << 20


class PacoteCorrompido(RuntimeError):
    """O tar relido não devolve o que foi lido na origem: nada é apagado."""


@dataclass
class Item:
    job: fila.Job
    processo: str
    doc_id: str
    sha: str
    pdf: Path
    bytes: int = 0
    md5: str = ""
    chave: str = ""                       # do pacote; vazio = não entrou


class _Lendo:
    """Leitura que soma os hashes do que passa."""

    def __init__(self, f, *nomes: str):
        self.f, self.h = f, {n: hashlib.new(n) for n in nomes}

    def read(self, n: int = -1) -> bytes:
        b = self.f.read(n)
        for h in self.h.values():
            h.update(b)
        return b


def _nada() -> None:
    return None


# ── o tar ────────────────────────────────────────────────────────────
def nome_no_pacote(p: Path) -> str:
    try:
        return p.relative_to(AR.HOME).as_posix()
    except ValueError:
        return str(p).lstrip("/")


def escrever(itens: list[Item], alvo: Path, pulso=_nada) -> list[AR.Membro]:
    """Grava o tar lendo cada original uma vez. Quem sumiu ou não é a versão (sha256) não vira membro."""
    membros: dict[Path, AR.Membro | None] = {}
    alvo.parent.mkdir(parents=True, exist_ok=True)
    with alvo.open("wb") as f:
        with tarfile.open(fileobj=f, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for it in itens:
                pulso()
                if it.pdf not in membros:
                    membros[it.pdf] = None
                    try:
                        origem = it.pdf.open("rb")
                    except FileNotFoundError:
                        continue
                    with origem:
                        st = os.fstat(origem.fileno())
                        ti = tarfile.TarInfo(nome_no_pacote(it.pdf))
                        ti.size, ti.mtime, ti.mode = st.st_size, st.st_mtime, 0o644
                        lido = _Lendo(origem, "sha256", "md5")
                        tf.addfile(ti, lido)              # origem que encolheu no meio: OSError, o pacote não vale
                    if lido.h["sha256"].hexdigest() == it.sha:
                        membros[it.pdf] = AR.Membro(it.pdf, it.pdf, ti.name, st.st_size, lido.h["md5"].hexdigest(), st.st_mtime)
                m = membros[it.pdf]
                if m is not None:
                    it.bytes, it.md5 = m.bytes, m.md5
        f.flush()
        os.fsync(f.fileno())
    return [m for m in membros.values() if m is not None]


def reler(tar: Path, pulso=_nada) -> tuple[dict[str, str], str, str]:
    """({nome: md5 de cada membro}, md5 e sha1 do tar) numa leitura só, do disco e não da memória."""
    out: dict[str, str] = {}
    with tar.open("rb") as f:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        tudo = _Lendo(f, "md5", "sha1")
        with tarfile.open(fileobj=tudo, mode="r|", bufsize=BLOCO) as tf:
            for ti in tf:
                pulso()
                h, src = hashlib.md5(), tf.extractfile(ti)
                while src is not None and (b := src.read(BLOCO)):
                    h.update(b)
                out[ti.name] = h.hexdigest()
        while tudo.read(BLOCO):
            pass
    return out, tudo.h["md5"].hexdigest(), tudo.h["sha1"].hexdigest()


# ── o destino ──────────────────────────────────────────────────────────
def no_disco(chave: str) -> tuple[str, Path] | None:
    """(destino, caminho) quando o disco do re-obtível está montado NESTA máquina; None = vai pelo `rclone`."""
    d = AR.POLITICA["reobtivel"][0][0]
    nome, _, resto = AR.url(d, chave).partition(":")
    for disco in AR.NUVENS.get("discos_inteiros", []):
        if disco["nome"] == nome and AR.maquina() in disco.get("so_no", []):
            porta = Path(disco["raiz_local"]) / "porta"
            if not porta.is_dir():
                raise RuntimeError(f"{nome} não está montado ({porta}) — os originais ficam")
            return d, porta / resto
    return None


def _marcar_ok(con, destino: str, chave: str, nbytes: int, md5: str, ciclo: str) -> None:
    con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (chave, destino, AR.url(destino, chave), "ok", "md5", md5, nbytes, AR.agora(), AR.agora(), ciclo,
                 "gravado no disco e relido membro a membro"))
    con.commit()


def _faixa() -> tuple[str, str]:
    p = f"{AR.maquina()}/{PASTA}/"
    return p, p + "\uffff"


def retomar(con, ciclo: str, pulso=_nada) -> int:
    """Pacote que caiu entre o registro no índice e a cópia `ok`: relido por inteiro, passa a valer. `.partial` velho sai (é
    gravação que não terminou; os originais dela não foram tocados)."""
    n = 0
    for u in con.execute("SELECT chave, bytes, md5 FROM unidades u WHERE chave >= ? AND chave < ? AND NOT EXISTS "
                         "(SELECT 1 FROM copias c WHERE c.chave = u.chave AND c.status = 'ok')", _faixa()).fetchall():
        d = no_disco(u["chave"])
        if d and d[1].is_file() and reler(d[1], pulso)[1] == u["md5"]:
            _marcar_ok(con, d[0], u["chave"], u["bytes"], u["md5"], ciclo)
            n += 1
    d = no_disco(_faixa()[0] + "x")
    if d and d[1].parent.is_dir():
        for p in d[1].parent.glob("*/*.partial"):
            if time.time() - p.stat().st_mtime > AR.PARTIAL_VELHO_S:
                p.unlink(missing_ok=True)
    return n


def guardar(con, itens: list[Item], ciclo: str, pulso=_nada, rc: AR.Rclone | None = None) -> dict[str, str]:
    """Guarda os itens num pacote e devolve {destino: 'ok'}. Só volta sem erro com cada membro relido do lugar final."""
    ass = hashlib.sha1("\n".join(sorted(f"{i.pdf}\t{i.sha}" for i in itens)).encode()).hexdigest()
    chave = f"{_faixa()[0]}{ass[:2]}/{ass}.tar"
    disco = no_disco(chave)
    alvo = disco[1].with_name(disco[1].name + ".partial") if disco else Path(AR._tmp_base()) / f"{ass}.tar"
    margem = float(AR.NUVENS["remotos"][disco[0]].get("margem_gb") or 0) * 1e9 if disco else 1e9
    alvo.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(alvo.parent).free < margem + sum(i.pdf.stat().st_size for i in itens if i.pdf.is_file()):
        raise RuntimeError(f"sem espaço em {alvo.parent} para o pacote")
    try:
        membros = escrever(itens, alvo, pulso)
        if not membros:
            return {}
        lidos, md5, sha1 = reler(alvo, pulso)
        ruins = [m.nome for m in membros if lidos.get(m.nome) != m.md5]
        if ruins:
            raise PacoteCorrompido(f"{len(ruins)} de {len(membros)} membro(s) não conferem depois de gravados: {ruins[0]}")
        origem = os.path.commonpath([str(m.original.parent) for m in membros])
        u = AR.Unidade(chave, origem, "pacote", E7.CLASSE, alvo, membros, alvo.stat().st_size, md5, sha1, ass)
        if disco:
            AR.journal(con, "enviar", chave, f"{disco[0]}: {len(membros)} membros", ciclo)
            AR.registrar_unidade(con, u, ciclo)
            os.replace(alvo, disco[1])
            _marcar_ok(con, disco[0], chave, u.bytes, md5, ciclo)
            res = {disco[0]: "ok"}
        else:
            res = AR.enviar_unidade(con, rc or AR.Rclone(), u, ciclo)
            if not AR.liberado_para_apagar(con, chave, ciclo):
                raise RuntimeError(f"a porta única não confirmou o pacote: {res}")
    finally:
        alvo.unlink(missing_ok=True)                       # no caminho feliz já tem o nome final
    for it in itens:
        it.chave = chave if it.md5 else ""
    return res


def ja_em_pacote(con, it: Item, relidos: dict[str, dict[str, str]], pulso=_nada) -> bool:
    """O original que uma vez anterior já pôs num pacote e não chegou a apagar. O tar é relido antes de valer."""
    r = con.execute("SELECT m.chave, m.nome, m.md5, m.bytes FROM membros m JOIN copias c ON c.chave = m.chave AND c.status = 'ok' "
                    "WHERE m.caminho = ? AND m.chave >= ? AND m.chave < ? LIMIT 1", (str(it.pdf), *_faixa())).fetchone()
    disco = no_disco(r["chave"]) if r else None
    if not disco or not disco[1].is_file():
        return False
    if r["chave"] not in relidos:
        try:
            relidos[r["chave"]] = reler(disco[1], pulso)[0]
        except (tarfile.TarError, OSError):
            relidos[r["chave"]] = {}
    if relidos[r["chave"]].get(r["nome"]) != r["md5"] or T.sha256_arquivo(it.pdf) != it.sha or E7.md5_arquivo(it.pdf) != r["md5"]:
        return False
    it.chave, it.md5, it.bytes = r["chave"], r["md5"], r["bytes"]
    return True


# ── a origem ───────────────────────────────────────────────────────────�
def liberar(cap, con, itens: list[Item], copias: dict[str, str], ciclo: str, pulso=_nada) -> set[int]:
    """Registra no PG e apaga a origem de quem está no pacote conferido. Devolve as fichas que saíram do disco."""
    with cap.transaction():
        for it in itens:
            cap.execute(E7.INS_ARQUIVAMENTO, (it.processo, it.doc_id, it.sha, it.md5, it.bytes, E7.PortaUnica.nome, it.chave,
                                              json.dumps(copias), str(it.pdf), False, it.job.chave, it.job.ficha))
    saem = [it for it in itens if (it.job.payload or {}).get("apagar", True) is not False]
    con.executemany("INSERT INTO journal(quando, maquina, ciclo, acao, alvo, detalhe) VALUES(?,?,?,?,?,?)",
                    [(AR.agora(), AR.maquina(), ciclo, "apagar_local", str(it.pdf), f"E7 em pacote: {it.chave}") for it in saem])
    con.commit()
    fora: list[Item] = []
    for it in saem:
        pulso()
        try:
            if E7.md5_arquivo(it.pdf) != it.md5:           # relido imediatamente antes de apagar
                continue
            it.pdf.unlink()
        except FileNotFoundError:                          # o mesmo arquivo serve a dois documentos
            pass
        fora.append(it)
    con.executemany("UPDATE membros SET local_apagado_em = ? WHERE chave = ? AND caminho = ?",
                    [(AR.agora(), it.chave, str(it.pdf)) for it in fora])
    con.commit()
    with cap.transaction():
        for it in fora:
            E7.marcar_apagado(cap, it.processo, it.doc_id, it.sha, E7.PortaUnica.nome)
    return {it.job.ficha for it in fora}


# ── os jobs ───────────────────────────────────────────────────────────
def original_daqui(cap, sha: str, payload: dict) -> Path | None:
    """O arquivo que o índice diz estar neste nó (o sha é conferido na leitura do pacote): o da captura ou, sem ele, o trazido de
    outro nó (`binario_cache`). O do cache da porta não: ele veio de lá."""
    if payload.get("arquivo"):
        p = Path(payload["arquivo"])
        return p if p.is_absolute() and p.is_file() else None
    aqui = BO.no_atual()
    ha = [Path(cam) for no, cam in BO.copias(cap, sha) if no == aqui and "/jfn-frio/" not in cam and Path(cam).is_file()]
    return min(ha, key=lambda p: "binario_cache" in p.parts, default=None)


def lotes(itens: list[Item], max_bytes: int) -> list[list[Item]]:
    """Por processo (vizinhos ficam juntos: quem busca um costuma pedir os outros) até `max_bytes`."""
    out: list[list[Item]] = []
    soma = 0
    for it in sorted(itens, key=lambda i: (i.processo, str(i.pdf))):
        n = it.pdf.stat().st_size if it.pdf.is_file() else 0
        if not out or soma + n > max_bytes:
            out.append([])
            soma = 0
        out[-1].append(it)
        soma += n
    return out


def atender(fila_con, jobs: list[fila.Job], no: str, avulso, pulso=_nada, max_bytes: int = MAX_BYTES,
            rc: AR.Rclone | None = None) -> dict[str, int]:
    """Atende os jobs reservados: os que cabem saem em pacote, o resto pelo `avulso(job)`. Devolve a conta por desfecho."""
    conta: dict[str, int] = {}

    def soma(estado: str | None) -> None:
        conta[estado or "recusado"] = conta.get(estado or "recusado", 0) + 1

    ciclo = f"e7p-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    p0 = jobs[0].payload or {}
    cap, con = T.conectar(p0.get("dsn"), p0.get("esquema")), AR.conectar()
    try:
        legada, novos, prontos, resto = E7.obter_fila_legada(), [], [], []
        relidos: dict[str, dict[str, str]] = {}
        retomar(con, ciclo, pulso)
        for job in jobs:
            pulso()
            pl = job.payload or {}
            ctx = Contexto(no=no, tipo=job.tipo, chave=job.chave, ficha=job.ficha, tentativa=job.tentativas,
                           correlation_id=job.correlation_id)
            pdf = None
            if not pl.get("rel"):
                try:
                    processo, doc_id, sha = T.alvo_do(pl, ctx)
                    pdf = original_daqui(cap, sha, pl)
                except ErroPermanente:                      # o avulso dá o desfecho dele
                    pass
            if pdf is None:
                resto.append(job)
                continue
            raiz = Path(pl["raiz_texto"]) if pl.get("raiz_texto") else None
            if motivo := E7.ocr_pendente(cap, processo, doc_id, sha, None, raiz, legada):
                e = E7.OcrPendente(f"{processo} {doc_id}: {motivo} — o original fica no disco")
                soma(fila.adiar(fila_con, job.ficha, f"OcrPendente: {e}", e.reabre_em))
                continue
            it = Item(job, processo, doc_id, sha, pdf)
            (prontos if ja_em_pacote(con, it, relidos, pulso) else novos).append(it)
        grupos = [(prontos, None)] if prontos else []
        grupos += [(g, "guardar") for g in lotes(novos, max_bytes)]
        for grupo, fazer in grupos:
            try:
                copias = guardar(con, grupo, ciclo, pulso, rc) if fazer else {AR.POLITICA["reobtivel"][0][0]: "ok"}
            except (OSError, RuntimeError, tarfile.TarError) as e:      # nada foi apagado: espera e tenta de novo
                for it in grupo:
                    soma(fila.adiar(fila_con, it.job.ficha, f"pacote não fechou: {type(e).__name__}: {str(e)[:300]}"))
                conta["pacotes_falhos"] = conta.get("pacotes_falhos", 0) + 1
                continue
            conta["pacotes"] = conta.get("pacotes", 0) + bool(copias and fazer)
            dentro = [it for it in grupo if it.chave]
            resto += [it.job for it in grupo if not it.chave]
            fora = liberar(cap, con, dentro, copias, ciclo, pulso)
            for it in dentro:
                pulso()
                saiu = it.job.ficha in fora
                ef = {"processo": it.processo, "doc_id": it.doc_id, "sha256": it.sha, "destino": E7.PortaUnica.nome, "md5": it.md5,
                      "bytes": it.bytes, "chave": it.chave, "copias": copias, "origem": str(it.pdf), "conferido": True,
                      "apagado": saiu, "pedido_apagar": (it.job.payload or {}).get("apagar", True) is not False,
                      "liberado_bytes": it.bytes if saiu else 0, "ja_arquivado": False, "em_pacote": True, "versao": E7.VERSAO,
                      "em": time.strftime("%Y-%m-%d %H:%M:%S")}
                ef["conferencia"] = c = E7.conferir(cap, ef)
                ev = [{"fonte": "arquivar", "tipo": "arquivado", "chave": f"{it.processo}|{it.doc_id}",
                       "detalhe": {"sha256": it.sha, "apagado": saiu, "liberado_bytes": ef["liberado_bytes"]}}]
                soma(fila.concluir(fila_con, it.job.ficha, fila.Resultado(efeito=ef, efeito_conferido=bool(c["ok"]), eventos=ev),
                                   None if c["ok"] else "efeito não conferido: " + json.dumps(c, ensure_ascii=False)))
                conta["bytes"] = conta.get("bytes", 0) + ef["liberado_bytes"]
    finally:
        con.close()
        cap.close()
    for job in resto:
        pulso()
        soma(avulso(job))
    return conta
