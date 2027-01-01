"""A vez na placa de vídeo entre os dois servidores do OCR (o leitor de páginas e a conferência de recortes). Só biblioteca padrão:
cada servidor roda no seu ambiente. 28/12/2026, medido no it-campo com a produção parada: o leitor sozinho lê 6.264 a 6.750 páginas
por hora; com a conferência junto, 1.824, e o lote dela vai de 7 s a 34 s. Os dois modelos cabem parados nos 8 GB, não trabalhando.

Página entra com páginas; o lote da conferência entra só. Com páginas à espera, ela descansa `FOLGA` vezes o que acabou de usar.
"""
from __future__ import annotations

import contextlib
import fcntl
import tempfile
import threading
import time
from pathlib import Path

FOLGA = 2.0            # 2 = no máximo um terço da placa para a conferência enquanto houver página
SEM_PAGINA = 2.0       # segundos seguidos sem página para a conferência furar o descanso. 1º/01/2027, medido em 200 s: um respiro de 0,1 s
                       # entre duas páginas bastava; ela segurava a placa 58% do tempo, e os leitores, 73% do tempo parados
DESCANSO_MAX = 60.0    # segundos: carregar um modelo pode levar 50 s, e o cliente dela espera 300
PRESO = 240.0          # segundos: página comum leva 1 a 2; a primeira de um processo novo, com a carga do modelo, até 60


class Relogio:
    """O que está em curso e desde quando. 29/12/2026: a placa parou de responder às 8h25 e os dois servidores ficaram 23 min
    «prontos» sem ler nada; a vigia que existia só contava o lote já iniciado, e o leitor de páginas não tinha nenhuma."""

    def __init__(self, relogio=time.monotonic):
        self._relogio, self._porta, self._em_curso, self._n = relogio, threading.Lock(), {}, 0

    @contextlib.contextmanager
    def medir(self):
        with self._porta:
            self._n += 1
            n = self._n
            self._em_curso[n] = self._relogio()
        try:
            yield
        finally:
            with self._porta:
                self._em_curso.pop(n, None)

    def preso(self, prazo: float = PRESO) -> bool:
        with self._porta:
            return any(self._relogio() - t0 > prazo for t0 in self._em_curso.values())


class Vez:
    def __init__(self, pasta: str | None = None, relogio=time.monotonic, dorme=time.sleep):
        base = Path(pasta or tempfile.gettempdir())
        self._porta, self._trava = base / "jfn-placa.porta", base / "jfn-placa.trava"
        self._relogio, self._dorme, self._volta = relogio, dorme, float("-inf")

    @contextlib.contextmanager
    def pagina(self):
        with self._porta.open("a") as porta, self._trava.open("a") as trava:
            fcntl.flock(porta, fcntl.LOCK_SH)
            fcntl.flock(trava, fcntl.LOCK_SH)
            fcntl.flock(porta, fcntl.LOCK_UN)
            yield

    @contextlib.contextmanager
    def lote(self):
        """A porta barra página nova enquanto as que já estão na placa terminam. Uma thread por vez (quem chama garante)."""
        with self._porta.open("a") as porta, self._trava.open("a") as trava:
            ultima = self._relogio()                           # a última vez em que havia página na placa
            while (agora := self._relogio()) < self._volta and agora - ultima < SEM_PAGINA:
                if not _livre(trava):
                    ultima = agora
                self._dorme(0.1)
            fcntl.flock(porta, fcntl.LOCK_EX)
            fcntl.flock(trava, fcntl.LOCK_EX)
            t0 = self._relogio()
            try:
                yield
            finally:
                fim = self._relogio()
                self._volta = fim + min(FOLGA * (fim - t0), DESCANSO_MAX)


def _livre(trava) -> bool:
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(trava, fcntl.LOCK_UN)                      # só pergunta: com ela na mão, a página nova não entraria
        return True
    except BlockingIOError:
        return False
