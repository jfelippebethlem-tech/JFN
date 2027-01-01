# -*- coding: utf-8 -*-
"""Canal aberto com a VM-2 para os laterais do texto: um `ssh` por trabalhador, muitos arquivos.

1º/01/2027, medido no it-campo: um `rsync` por documento custa 0,25 s (dois processos aqui e dois lá), 15% do tempo do texto; a
ida e volta da rede custa 0,02 s. Aqui o arquivo segue pela conexão já aberta e quem recebe devolve o sha256 do que RELEU do
disco. Só com o sha igual o lateral conta como entregue, antes do registro no PG, como sempre foi. Qualquer falha fecha o
canal e devolve False: quem chamou usa o `rsync` de antes.
"""
from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import threading

logger = logging.getLogger(__name__)
PRAZO_S = 60.0

# Roda na outra ponta (`python3 -c`), só com a biblioteca padrão. Cabeçalho JSON numa linha, depois os bytes. Queda no meio do
# arquivo: o provisório sai e o nome final nunca aparece pela metade.
RECEBEDOR = r"""
import hashlib, json, os, sys
e, s = sys.stdin.buffer, sys.stdout
while linha := e.readline():
    c = json.loads(linha)
    corpo = e.read(c["bytes"])
    if len(corpo) != c["bytes"]:
        break
    p = c["caminho"]
    tmp = f"{p}.tmp{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(corpo)
        with open(tmp, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        if sha == c["sha256"]:
            os.replace(tmp, p)
        else:
            os.unlink(tmp)
        print(sha, file=s, flush=True)
    except OSError as x:
        if os.path.exists(tmp):
            os.unlink(tmp)
        print("erro " + str(x).replace("\n", " "), file=s, flush=True)
"""


def comando(host: str) -> list[str]:
    import shlex
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=3", host, f"python3 -c {shlex.quote(RECEBEDOR)}"]


class Canal:
    def __init__(self) -> None:
        self._p: subprocess.Popen | None = None
        self._host = ""
        self._vez = threading.Lock()

    def enviar(self, host: str, caminho: str, corpo: bytes) -> bool:
        """True = a outra ponta releu do disco os mesmos bytes."""
        with self._vez:
            sha = hashlib.sha256(corpo).hexdigest()
            try:
                if self._p is None or self._p.poll() is not None or self._host != host:
                    self.fechar()
                    self._p, self._host = subprocess.Popen(comando(host), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                           stderr=subprocess.DEVNULL), host
                p = self._p
                prazo = threading.Timer(PRAZO_S, p.kill)      # vale para a escrita e para a resposta
                prazo.start()
                try:
                    cab = json.dumps({"caminho": caminho, "bytes": len(corpo), "sha256": sha})
                    p.stdin.write(cab.encode() + b"\n" + corpo)
                    p.stdin.flush()
                    resposta = p.stdout.readline().decode("utf-8", "replace").strip()
                finally:
                    prazo.cancel()
            except OSError as e:
                resposta = f"{type(e).__name__}: {e}"
            if resposta == sha:
                return True
            logger.warning("canal com %s: %s não confirmado (%s)", host, caminho.rpartition("/")[2], resposta[:160] or "conexão caiu")
            self.fechar()
            return False

    def fechar(self) -> None:
        if (p := self._p) is None:
            return
        self._p = None
        p.kill()
        p.wait()
        for f in (p.stdin, p.stdout):
            try:
                f.close()
            except OSError:                  # o que sobrou na escrita não tem mais para onde ir
                pass
