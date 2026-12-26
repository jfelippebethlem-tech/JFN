"""Texto de PDF pesado em processo à parte, com teto de memória: um anexo de 20 MB e 9 páginas chegou a 763 MB no PyMuPDF e derrubou o
coletor. Se o arquivo estourar o teto, morre só o filho, e quem chama recebe None (não lido), nunca texto vazio.

Uso interno: python pdf_isolado.py <arquivo.pdf> → páginas em JSON na saída."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile

PESADO_BYTES = 5 * 1024 * 1024
MEMORIA_BYTES = 1536 * 1024 * 1024      # a rotina tem 3 GB
TEMPO_S = 300


def paginas(blob: bytes, memoria: int = MEMORIA_BYTES, tempo: int = TEMPO_S) -> list[str] | None:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(blob)
        f.flush()
        try:
            r = subprocess.run([sys.executable, __file__, f.name, str(memoria)], capture_output=True, timeout=tempo)
            return json.loads(r.stdout) if r.returncode == 0 else None
        except (subprocess.TimeoutExpired, ValueError):
            return None


if __name__ == "__main__":
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (int(sys.argv[2]),) * 2)
    import pymupdf
    saida = []
    with pymupdf.open(sys.argv[1]) as doc:
        for pagina in doc:
            saida.append(pagina.get_text() or "")
            pymupdf.TOOLS.store_shrink(100)
    print(json.dumps(saida))
