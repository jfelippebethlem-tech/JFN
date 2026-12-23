"""A fala dos vídeos e áudios juntados aos processos (23/12/2026), pelo faster-whisper large-v3, local e sem custo.

O transcritor mora num ambiente próprio (`JFN_FALA_PY`, padrão `~/fwvenv`), hoje só no it-campo. Máquina sem ele grava
`PENDENTE` na página da fala, e `python -m compliance_agent.sei.fala --reabrir` (rotina `fala_pendente`) manda esses documentos,
uma vez cada, para quem tem. Trecho que o próprio modelo diz não ser fala fica de fora: em vídeo mudo ele inventa frase
(«Legenda Adriana Zanotto», 90% de chance de não ser fala; «Vem pro nosso», 80%).
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PENDENTE = "a fala não foi transcrita"
MODELO = "large-v3"
NAO_FALA_MAX = 0.6
NO_COM_TRANSCRITOR = "itcampo"

_FILHO = r"""
import json, subprocess, sys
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


def disponivel() -> bool:
    return _python().is_file()


def filtrar(trechos: list) -> list[tuple[float, str]]:
    return [(float(t), txt) for t, nao_fala, txt in trechos if txt and nao_fala < NAO_FALA_MAX]


def transcrever(arq: Path, duracao: float) -> list[tuple[float, str]] | None:
    """[(segundo, frase)]; [] = tem som e ninguém fala; None = não deu para transcrever aqui (sem transcritor, ou ele falhou)."""
    if not disponivel():
        return None
    libs = [str(p) for p in _python().parent.parent.glob("lib/python3*/site-packages/nvidia/*/lib")]
    env = {**os.environ, "LD_LIBRARY_PATH": ":".join([*libs, "/usr/lib/wsl/lib"])}
    env.pop("PYTHONPATH", None)
    with open(Path(tempfile.gettempdir()) / "jfn_fala.lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)               # um modelo por vez na placa, que é do OCR
        try:
            r = subprocess.run([str(_python()), "-c", _FILHO, str(arq), MODELO], capture_output=True, text=True, errors="replace",
                               env=env, timeout=300 + duracao / 4)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"fala: {arq.name}: {type(e).__name__}", file=sys.stderr)
            return None
    linha = next((x for x in r.stdout.splitlines() if x.startswith("FALA")), None)
    if r.returncode or linha is None:
        print(f"fala: {arq.name}: rc {r.returncode} {r.stderr.strip()[-300:]}", file=sys.stderr)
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
