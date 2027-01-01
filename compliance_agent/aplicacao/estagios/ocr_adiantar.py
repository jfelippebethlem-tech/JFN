"""Traz para o it-campo o arquivo dos PRÓXIMOS documentos da fila do OCR, antes de a vaga da placa ser ocupada.

27/12/2026, medido: em 6 de cada 10 amostras o trabalho de OCR segurava a vaga da placa esperando o `rsync` de outra
máquina (documentos de 20 MB a 4 Mb/s), com a GPU a 39%. A busca é a mesma do estágio (`ocr.localizar_pdf`): o arquivo
trazido entra no índice `binario_onde` e o trabalho o acha no disco. Falha aqui não gasta tentativa de ninguém.
28/12/2026: também os índices do armazenamento das outras máquinas (até 890 MB) são baixados aqui, antes do prazo de `obter`: era
o 1º trabalho a não achar um arquivo que os baixava, 12 min com a vaga da placa na mão.
28/12/2026, medido: os 3 trabalhos em curso seguravam a vaga havia mais de 100 s esperando pacotes de 1 GB da nuvem, com 48.959
documentos da fila já aqui. Agora o estágio devolve à fila o que não está na máquina (`ocr.A_CAMINHO`) e é ESTA rotina que busca,
um processo por braço (um pacote entrega dezenas). Chegou: volta já. Não veio: volta já com `buscar_na_vaga`, e o estágio segue o
caminho completo, com as tentativas e o erro à vista.

Uso: python -m compliance_agent.aplicacao.estagios.ocr_adiantar [--quantos 60] [--segundos 270] [--paralelo 4]
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from compliance_agent import armazenamento as A
from compliance_agent.aplicacao.estagios import ErroPermanente
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo.fila import Adiado

logger = logging.getLogger(__name__)

INDICES_ANTES_S = A.INDICES_VELHOS_S - 3600      # uma hora antes de `obter` achar que estão velhos

# a janela de 5 × N sai do índice da fila do OCR antes do filtro do payload, que o banco não sabe estimar (17,7 s → 0,02 s);
# a ordem é a da reserva em `fluxo/fila.py`; item legado (`rel`, sem versão no PG) já mora no it-campo
_SQL = """SELECT chave, payload FROM (SELECT chave, payload, prioridade, disponivel_em, id FROM fluxo.jobs
  WHERE tipo = 'ocr' AND estado = 'fila' AND disponivel_em <= now() ORDER BY prioridade, disponivel_em, id LIMIT 5 * %(n)s) j
WHERE NOT payload ? 'rel' AND payload->'nos' ? %(no)s ORDER BY prioridade, disponivel_em, id LIMIT %(n)s"""


_SQL_A_CAMINHO = """SELECT chave, payload FROM fluxo.jobs
WHERE tipo = 'ocr' AND estado = 'fila' AND disponivel_em > now() AND erro_resumo LIKE %s AND payload->'nos' ? %s
ORDER BY prioridade, disponivel_em, id LIMIT %s"""
_SQL_VOLTA = ("UPDATE fluxo.jobs SET disponivel_em = now(), payload = payload || %s::jsonb "
              "WHERE chave = %s AND estado = 'fila' AND erro_resumo LIKE %s")
MARCA = f"%{O.A_CAMINHO}%"


def adiantar(con, no: str, quantos: int, segundos: float, relogio=time.monotonic, abrir=None, paralelo: int = 1) -> dict:
    """`abrir` = uma conexão por braço (sem ele, um braço só, na `con`)."""
    fim = relogio() + segundos
    conta = {"na_fila": 0, "ja_aqui": 0, "ja_lidos": 0, "trazidos": 0, "falhas": 0}
    grupos: dict[str, list] = {}
    vistos = set()
    for sql, par in ((_SQL_A_CAMINHO, (MARCA, no, quantos)), (_SQL, {"no": no, "n": quantos})):
        for chave, payload in con.execute(sql, par).fetchall():
            if chave not in vistos:
                vistos.add(chave)
                grupos.setdefault(str(payload["processo"]), []).append((chave, payload))

    def um(c, chave: str, payload: dict) -> None:
        conta["na_fila"] += 1
        processo, doc_id, sha = str(payload["processo"]), str(payload["doc_id"]), str(payload["sha256"])
        veio = True
        if BO.neste_no(c, sha, T.A.RAIZ) is not None:
            conta["ja_aqui"] += 1
        elif O.ja_lido(c, sha):                      # cópia de arquivo já lido: o estágio reusa a leitura, sem o PDF
            conta["ja_lidos"] += 1
        else:
            try:
                O.localizar_pdf(c, processo, doc_id, sha, payload, no)
                conta["trazidos"] += 1
            except Adiado as e:                      # outro braço ou outra máquina: espera conhecida, não é falta
                logger.info("%s %s: %s", processo, doc_id, str(e)[:200])
                return
            except (RuntimeError, OSError, ValueError, subprocess.SubprocessError, ErroPermanente) as e:   # quem decide é o estágio
                conta["falhas"] += 1
                veio = False
                logger.warning("%s %s: %s", processo, doc_id, str(e)[:200])
        c.execute(_SQL_VOLTA, ("{}" if veio else '{"buscar_na_vaga": true}', chave, MARCA))

    def braco(itens: list) -> None:
        if relogio() >= fim:
            return
        c = abrir() if abrir else con
        try:
            for chave, payload in itens:
                if relogio() >= fim:
                    break
                um(c, chave, payload)
        finally:
            if abrir:
                c.close()
    if abrir is None:
        for itens in grupos.values():
            braco(itens)
    else:
        with ThreadPoolExecutor(paralelo) as ex:
            for f in [ex.submit(braco, g) for g in grupos.values()]:
                f.result()
    return conta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--quantos", type=int, default=60)
    ap.add_argument("--segundos", type=float, default=270)
    ap.add_argument("--paralelo", type=int, default=4)
    a = ap.parse_args(argv)
    if A.indices_velhos(INDICES_ANTES_S):
        print(f"índices das outras máquinas: {A.sincronizar_indices()}")
    con = T.conectar()
    try:
        c = adiantar(con, BO.no_atual(), a.quantos, a.segundos, abrir=T.conectar, paralelo=a.paralelo)
    finally:
        con.close()
    print("ocr_adiantar: " + " ".join(f"{k}={v}" for k, v in c.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
