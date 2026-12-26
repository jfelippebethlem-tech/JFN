# -*- coding: utf-8 -*-
"""Pacote (tar) gravado DIRETO no disco externo montado nesta máquina, com uma leitura de cada original (26/12/2026).

O caminho do `rclone` lia cada byte oito vezes: hash do arquivo, hash e cópia para um tar temporário no disco do sistema, hash do
tar, duas leituras do `copyto --checksum`, hash no destino e hash antes de apagar. Medido no zelador do it-campo: 722 GB lidos
para entregar 90 GB, e 110 GB gravados no C:. Aqui o hash sai da mesma leitura que grava o tar no lugar final, e o tar é relido
inteiro DE LÁ: cada membro tem de dar o md5 lido na origem. Quem apaga continua relendo a origem antes (E7 e zelador)."""
from __future__ import annotations

import hashlib
import os
import tarfile
import time
from pathlib import Path

from compliance_agent import armazenamento as AR

BLOCO = 1 << 20


class PacoteCorrompido(AR.ErroArmazenamento):
    """O tar relido não devolve o que foi lido na origem: nada é apagado."""


class Lendo:
    """Leitura que soma os hashes do que passa."""

    def __init__(self, f, *nomes: str):
        self.f, self.h = f, {n: hashlib.new(n) for n in nomes}

    def read(self, n: int = -1) -> bytes:
        b = self.f.read(n)
        for h in self.h.values():
            h.update(b)
        return b


def nada() -> None:
    return None


def gravar(arquivos: list[tuple[Path, str]], alvo: Path, pulso=nada, original_de=None) -> dict[Path, tuple[AR.Membro, str]]:
    """Grava o tar com os `(arquivo, nome no tar)` e devolve {arquivo: (membro, sha256)}. Quem sumiu antes da vez fica de fora."""
    out: dict[Path, tuple[AR.Membro, str]] = {}
    alvo.parent.mkdir(parents=True, exist_ok=True)
    with alvo.open("wb") as f:
        with tarfile.open(fileobj=f, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for p, nome in arquivos:
                pulso()
                try:
                    origem = p.open("rb")
                except FileNotFoundError:
                    continue
                with origem:
                    st = os.fstat(origem.fileno())
                    ti = tarfile.TarInfo(nome)
                    ti.size, ti.mtime, ti.mode = st.st_size, st.st_mtime, 0o644
                    lido = Lendo(origem, "sha256", "md5")
                    tf.addfile(ti, lido)                   # origem que encolheu no meio: OSError, o pacote não vale
                out[p] = (AR.Membro(p, original_de(p) if original_de else p, nome, st.st_size, lido.h["md5"].hexdigest(),
                                    st.st_mtime), lido.h["sha256"].hexdigest())
        f.flush()
        os.fsync(f.fileno())
    return out


def reler(tar: Path, pulso=nada) -> tuple[dict[str, str], str, str]:
    """({nome: md5 de cada membro}, md5 e sha1 do tar) numa leitura só, do disco e não da memória."""
    out: dict[str, str] = {}
    with tar.open("rb") as f:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        tudo = Lendo(f, "md5", "sha1")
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


def conferir_membros(lidos: dict[str, str], membros: list[AR.Membro]) -> None:
    ruins = [m.nome for m in membros if lidos.get(m.nome) != m.md5]
    if ruins:
        raise PacoteCorrompido(f"{len(ruins)} de {len(membros)} membro(s) não conferem depois de gravados: {ruins[0]}")


def no_disco(chave: str) -> tuple[str, Path] | None:
    """(destino, caminho) quando o disco do re-obtível está montado NESTA máquina; None = vai pelo `rclone`."""
    d = AR.POLITICA["reobtivel"][0][0]
    nome, _, resto = AR.url(d, chave).partition(":")
    for disco in AR.NUVENS.get("discos_inteiros", []):
        if disco["nome"] == nome and AR.maquina() in disco.get("so_no", []):
            porta = Path(disco["raiz_local"]) / "porta"
            if not porta.is_dir():
                raise AR.ErroArmazenamento(f"{nome} não está montado ({porta}) — os originais ficam")
            return d, porta / resto
    return None


def marcar_ok(con, destino: str, chave: str, nbytes: int, md5: str, ciclo: str) -> None:
    con.execute("INSERT OR REPLACE INTO copias VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (chave, destino, AR.url(destino, chave), "ok", "md5", md5, nbytes, AR.agora(), AR.agora(), ciclo,
                 "gravado no disco e relido membro a membro"))
    con.commit()


def guardar_pasta(con, rc: AR.Rclone, pasta: Path, arquivos: list[Path], classe: str, ciclo: str, original_de=None,
                  sufixo: str = "", assinatura: str = "") -> tuple[AR.Unidade, dict[str, str]] | None:
    """O pacote do zelador (`unidade_pacote` + `enviar_unidade`), mesma chave e mesmo índice, sem tar no disco do sistema. None = este
    destino não é um disco desta máquina ou está sem espaço: segue o caminho comum."""
    if AR.CLASSES[classe] != "reobtivel":
        return None
    orig = original_de(pasta) if original_de else pasta
    base = AR.chave_de(orig, AR.maquina()) + (f"__lote_{sufixo}" if sufixo else "")
    disco = no_disco(base)
    tam = sum(p.stat().st_size for p in arquivos)
    if disco is None or rc.pode_enviar(disco[0], tam) is not None:
        return None
    parcial = disco[1].with_name(disco[1].name + ".direto.partial")
    if parcial.parent.is_dir():
        for velho in parcial.parent.glob("*.direto.partial"):             # gravação que caiu; os originais não foram tocados
            if time.time() - velho.stat().st_mtime > AR.PARTIAL_VELHO_S:
                velho.unlink(missing_ok=True)
    try:
        feitos = gravar([(p, p.relative_to(pasta).as_posix()) for p in sorted(arquivos)], parcial, original_de=original_de)
        if len(feitos) != len(arquivos):
            raise FileNotFoundError(2, "saiu durante o pacote", str(next(p for p in arquivos if p not in feitos)))
        membros = [m for m, _ in feitos.values()]
        lidos, md5, sha1 = reler(parcial)
        conferir_membros(lidos, membros)
        chave = f"{base}__{md5[:12]}.tar"
        u = AR.Unidade(chave, str(orig), "pacote", classe, Path(""), membros, parcial.stat().st_size, md5, sha1, assinatura)
        AR.journal(con, "enviar", chave, f"{disco[0]}: direto, {len(membros)} membros", ciclo)
        AR.registrar_unidade(con, u, ciclo)
        os.replace(parcial, disco[1].with_name(Path(chave).name))
        marcar_ok(con, disco[0], chave, u.bytes, md5, ciclo)
    finally:
        parcial.unlink(missing_ok=True)
    return u, {disco[0]: "ok"}
