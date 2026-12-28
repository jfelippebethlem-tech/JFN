"""Traz para o it-campo o arquivo dos PRÓXIMOS documentos da fila do OCR, antes de a vaga da placa ser ocupada.

27/12/2026, medido: em 6 de cada 10 amostras o trabalho de OCR segurava a vaga da placa esperando o `rsync` de outra
máquina (documentos de 20 MB a 4 Mb/s), com a GPU a 39%. A busca é a mesma do estágio (`ocr.localizar_pdf`): o arquivo
trazido entra no índice `binario_onde` e o trabalho o acha no disco. Falha aqui não gasta tentativa de ninguém.
28/12/2026: também os índices do armazenamento das outras máquinas (até 890 MB) são baixados aqui, antes do prazo de `obter`: era
o 1º trabalho a não achar um arquivo que os baixava, 12 min com a vaga da placa na mão.

Uso: python -m compliance_agent.aplicacao.estagios.ocr_adiantar [--quantos 60] [--segundos 270]
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time

from compliance_agent import armazenamento as A
from compliance_agent.aplicacao.estagios import ErroPermanente
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T

logger = logging.getLogger(__name__)

INDICES_ANTES_S = A.INDICES_VELHOS_S - 3600      # uma hora antes de `obter` achar que estão velhos

# a ordem é a da reserva em `fluxo/fila.py`; item legado (`rel`, sem versão no PG) já mora no it-campo
_SQL = """SELECT chave, payload FROM fluxo.jobs
WHERE tipo = 'ocr' AND estado = 'fila' AND disponivel_em <= now() AND NOT payload ? 'rel' AND payload->'nos' ? %s
ORDER BY prioridade, disponivel_em, id LIMIT %s"""


def adiantar(con, no: str, quantos: int, segundos: float, relogio=time.monotonic) -> dict:
    fim = relogio() + segundos
    conta = {"na_fila": 0, "ja_aqui": 0, "trazidos": 0, "falhas": 0}
    for _chave, payload in con.execute(_SQL, (no, quantos)).fetchall():
        if relogio() >= fim:
            break
        conta["na_fila"] += 1
        processo, doc_id, sha = str(payload["processo"]), str(payload["doc_id"]), str(payload["sha256"])
        if BO.neste_no(con, sha, T.A.RAIZ) is not None:
            conta["ja_aqui"] += 1
            continue
        try:
            O.localizar_pdf(con, processo, doc_id, sha, payload, no)
            conta["trazidos"] += 1
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError, ErroPermanente) as e:   # quem decide o destino é o estágio
            conta["falhas"] += 1
            logger.warning("%s %s: %s", processo, doc_id, str(e)[:200])
    return conta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--quantos", type=int, default=60)
    ap.add_argument("--segundos", type=float, default=270)
    a = ap.parse_args(argv)
    if A.indices_velhos(INDICES_ANTES_S):
        print(f"índices das outras máquinas: {A.sincronizar_indices()}")
    con = T.conectar()
    try:
        c = adiantar(con, BO.no_atual(), a.quantos, a.segundos)
    finally:
        con.close()
    print("ocr_adiantar: " + " ".join(f"{k}={v}" for k, v in c.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
