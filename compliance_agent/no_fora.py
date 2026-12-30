# -*- coding: utf-8 -*-
"""O nó responde na porta do ssh? (25/12/2026, F3: it-campo desligado)

Com o it-campo desligado, cada `rsync` das VMs esperava 137 s (medido) só para desistir de conectar, até três vezes por
documento, e o documento terminava em «não está no disco»: erro que gasta tentativa e leva à quarentena e à recaptura. A
pergunta agora é feita antes, custa milissegundos com o nó ligado, e a resposta «fora» vale 2 minutos para a máquina toda."""
from __future__ import annotations

import socket
import subprocess
import tempfile
import time
from pathlib import Path

CONEXAO_S = 5.0
FORA_VALE_S = 120.0


def _endereco(host: str) -> tuple[str, int]:
    """O endereço real do apelido do ssh (`ssh -G` só lê a configuração; não conecta)."""
    r = subprocess.run(["ssh", "-G", host], capture_output=True, text=True, timeout=10)
    d = dict(ln.split(" ", 1) for ln in r.stdout.splitlines() if " " in ln)
    return d.get("hostname", host), int(d.get("port", 22))


def _marca(host: str) -> Path:
    return Path(tempfile.gettempdir()) / f"jfn-no-fora-{host}"


def anotar_rsync(host: str, r) -> None:
    """rc 2 = quem respondeu não foi o rsync. 29/12/2026: o Windows do it-campo atende o ssh com o Linux parado para compactar o
    disco, e 20 textos das VMs foram à quarentena em 15 min. Vale como nó fora: o documento espera, sem gastar tentativa."""
    if r.returncode == 2 and "protocol" in (getattr(r, "stderr", "") or ""):
        _marca(host).touch()


def fora(host: str) -> bool:
    """Duas tentativas de conexão: uma só, em máquina cheia, daria por desligado um nó que está no ar."""
    marca = _marca(host)
    try:
        if time.time() - marca.stat().st_mtime < FORA_VALE_S:
            return True
    except OSError:                       # sem marca: ninguém achou o nó fora
        pass
    try:
        destino = _endereco(host)
    except (subprocess.TimeoutExpired, ValueError):     # máquina cheia não prova que o outro nó caiu
        return False
    for _ in range(2):
        try:
            socket.create_connection(destino, timeout=CONEXAO_S).close()
            return False
        except socket.gaierror:           # apelido sem configuração aqui (o próprio nó): não prova queda
            return False
        except OSError:
            continue
    marca.touch()
    return True
