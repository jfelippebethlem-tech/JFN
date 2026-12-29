"""A fala dos vídeos e áudios juntados aos processos (23/12/2026), pelo faster-whisper large-v3, local e sem custo.

O transcritor mora num ambiente próprio (`JFN_FALA_PY`, padrão `~/fwvenv`), hoje só no it-campo. Máquina sem ele grava
`PENDENTE` na página da fala, e `python -m compliance_agent.sei.fala --reabrir` (rotina `fala_pendente`) manda esses documentos,
uma vez cada, para quem tem. Trecho que o próprio modelo diz não ser fala fica de fora: em vídeo mudo ele inventa frase
(«Legenda Adriana Zanotto», 90% de chance de não ser fala; «Vem pro nosso», 80%).
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from compliance_agent.sinal_de_vida import pulsar

PENDENTE = "a fala não foi transcrita"
MODELO = "large-v3"
NAO_FALA_MAX = 0.6
NO_COM_TRANSCRITOR = "itcampo"
ESPERA_S = 5.0
_VEZ = Path(__file__).resolve().parents[2] / "deploy" / "itcampo" / "ocr_gpu" / "vez_da_placa.py"

_FILHO = r"""
import ctypes, json, subprocess, sys
ctypes.CDLL(None).prctl(1, 9)     # quem pediu morreu: sai junto. Órfão, ele segurava 3 GB da placa e o seguinte abria outro
import numpy as np
from faster_whisper import WhisperModel
som = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", sys.argv[1], "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le",
                                    "-"], capture_output=True, check=True).stdout, np.float32)
m = WhisperModel(sys.argv[2], device="cuda", compute_type="int8_float16", local_files_only=True)
seg, _ = m.transcribe(som, language="pt", vad_filter=True, condition_on_previous_text=False)
print("FALA" + json.dumps([[s.start, s.no_speech_prob, s.text.strip()] for s in seg]))
"""


def _python() -> Path:
    return Path(os.environ.get("JFN_FALA_PY") or Path.home() / "fwvenv" / "bin" / "python")


def _com_memoria() -> list[str]:
    """O modelo tem 3 GB e o trabalho da esteira, 1 GB de teto: ele trocava memória com o disco por minutos, com a placa presa e
    a 0% (29/12/2026, 19h56). Escopo próprio, no mesmo PID (`--scope` faz exec): quem pediu morreu, ele sai junto."""
    from compliance_agent.fluxo.supervisor import systemd_disponivel
    if not systemd_disponivel():
        return []
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", "MemoryMax=4G", "-p", "MemorySwapMax=0"]


def disponivel() -> bool:
    return _python().is_file()


def filtrar(trechos: list) -> list[tuple[float, str]]:
    return [(float(t), txt) for t, nao_fala, txt in trechos if txt and nao_fala < NAO_FALA_MAX]


@contextlib.contextmanager
def _placa_livre():
    """A vez exclusiva dos leitores do OCR, com a memória da conferência devolvida. 29/12/2026: o modelo entrava com os dois
    carregados (7,6 de 8 GB); um vídeo de 1 min passava de 5 min e ia à quarentena. Com a placa livre, 62 s."""
    from compliance_agent.aplicacao.estagios.ocr_recorte import soltar_vlm
    spec = importlib.util.spec_from_file_location("vez_da_placa", _VEZ)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    with modulo.Vez().lote():
        soltar_vlm()
        yield


def transcrever(arq: Path, duracao: float) -> list[tuple[float, str]] | None:
    """[(segundo, frase)]; [] = tem som e ninguém fala; None = não deu para transcrever aqui (sem transcritor, ou ele falhou)."""
    if not disponivel():
        return None
    libs = [str(p) for p in _python().parent.parent.glob("lib/python3*/site-packages/nvidia/*/lib")]
    env = {**os.environ, "LD_LIBRARY_PATH": ":".join([*libs, "/usr/lib/wsl/lib"])}
    env.pop("PYTHONPATH", None)
    with open(Path(tempfile.gettempdir()) / "jfn_fala.lock", "w") as trava:
        while True:                                     # um modelo por vez na placa, que é do OCR
            pulsar()
            try:
                fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(ESPERA_S)
        with _placa_livre(), tempfile.TemporaryFile("w+", errors="replace") as saida, \
                tempfile.TemporaryFile("w+", errors="replace") as erros:
            try:
                p = subprocess.Popen([*_com_memoria(), str(_python()), "-c", _FILHO, str(arq), MODELO], stdout=saida, stderr=erros, env=env)
            except OSError as e:
                print(f"fala: {arq.name}: {type(e).__name__}", file=sys.stderr)
                return None
            fim = time.monotonic() + 300 + duracao / 4
            while p.poll() is None and time.monotonic() < fim:
                pulsar()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=ESPERA_S)
            if p.poll() is None:
                p.kill()
                p.wait()
                print(f"fala: {arq.name}: passou do tempo", file=sys.stderr)
                return None
            saida.seek(0)
            erros.seek(0)
            texto, erro = saida.read(), erros.read()
    linha = next((x for x in texto.splitlines() if x.startswith("FALA")), None)
    if p.returncode or linha is None:
        print(f"fala: {arq.name}: rc {p.returncode} {erro.strip()[-300:]}", file=sys.stderr)
        return None
    return filtrar(json.loads(linha[4:]))


def pagina(trechos: list[tuple[float, str]] | None) -> list[str]:
    """As linhas da página da fala. É SEMPRE uma página: a numeração das seguintes não muda de uma máquina para outra."""
    if trechos is None:
        return ["--- FALA ---", f"({PENDENTE})"]
    if not trechos:
        return ["--- FALA ---", "(há som, sem fala reconhecida)"]
    return ["--- FALA (transcrição automática; conferir no vídeo antes de citar) ---",
            *(f"{int(t // 60):02d}:{int(t % 60):02d} {x}" for t, x in trechos)]


def reabrir(con) -> int:
    """Documento lido em máquina sem transcritor volta à fila, uma vez, só para o nó que tem."""
    return con.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = 0, dono = NULL, prazo = NULL, concluido_em = NULL, disponivel_em = now(), "
        "prioridade = 30, no_preferido = %s, payload = payload || jsonb_build_object('nos', jsonb_build_array(%s::text), "
        "'fala', 1) WHERE tipo = 'texto' AND estado = 'feito' AND concluido_em > now() - interval '3 days' "
        "AND efeito->>'fala_pendente' = 'true' AND payload->>'fala' IS NULL", (NO_COM_TRANSCRITOR, NO_COM_TRANSCRITOR)).rowcount


if __name__ == "__main__":
    if sys.argv[1:] != ["--reabrir"]:
        raise SystemExit("uso: python -m compliance_agent.sei.fala --reabrir")
    from compliance_agent.fluxo.fila import conectar
    _con = conectar()
    try:
        print(f"fala_pendente: ok — {reabrir(_con)} documento(s) mandado(s) ao transcritor")
    finally:
        _con.close()
