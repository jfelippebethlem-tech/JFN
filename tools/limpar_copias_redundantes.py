# -*- coding: utf-8 -*-
"""Tira do disco quente a CÓPIA REDUNDANTE de PDF SEI — a que o E7 já guardou no frio com md5 conferido.

Plano de storage de 3/12/2026 (vault/refatoracao/PLANO-STORAGE-20261203.md, passo 3): o E4/E5 de um nó que não é o
dono do original TRAZ a pasta da captura (`texto.trazer_captura`) e registra a cópia em `binario_onde`; o E7
(`arquivar`) roda só na VM-2/it-campo e apaga só a cópia do nó onde roda ⇒ a cópia trazida nunca saía (32 GB
repetidos VM-1 × VM-2 medidos em 3/12). Nada sobe para nuvem aqui: só sai o que JÁ está no frio.

Regras (cada uma testada):
  1. candidato = linha de `binario_onde` DESTE nó cujo sha256 tem `arquivamento` com `apagado` (o E7 conferiu a cópia
     no frio pelo md5 antes de apagar o original);
  2. a pasta não foi mexida há `--idade-dias` (job em curso não perde o arquivo);
  3. ANTES de apagar: o arquivo existe, o tamanho bate e o sha256 RELIDO é o da linha; senão fica;
  4. apagou ⇒ `binario_onde.esquecer` e uma linha em `data/limpeza_copias/<ciclo>.jsonl` (o índice do que saiu e
     onde está a cópia: `arquivamento.chave`). Quem precisar do PDF de novo acha pelo `localizador` (porta única).
Ensaio é o padrão; `--aplicar` apaga.

    python -m tools.limpar_copias_redundantes --no vm1                # ensaio: conta e mede
    python -m tools.limpar_copias_redundantes --no vm1 --aplicar --teto-gb 40
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from compliance_agent.aplicacao.estagios import binario_onde as BO  # noqa: E402

SQL = ("SELECT b.sha256, b.caminho, b.bytes, a.chave FROM binario_onde b "
       "JOIN LATERAL (SELECT chave FROM arquivamento a WHERE a.sha256 = b.sha256 AND a.apagado LIMIT 1) a ON true "
       "WHERE b.no = %s ORDER BY b.caminho")


# 15/12/2026: sem índice por sha256 esta consulta ficou 1h49 aberta na VM-2 e o snapshot dela impediu o vacuum do PG
# inteiro (fila do fluxo inchada, reserva de 8–14 s em todos os nós). O índice veio no texto_ocr_003; o teto é a garantia
# de que nenhum plano ruim volte a segurar o banco: passou disso, o PG cancela e a rotina tenta no próximo ciclo.
TETO_CONSULTA = "5min"


def candidatos(con, no: str) -> list[tuple[str, str, int | None, str]]:
    with con.transaction():
        con.execute(f"SET LOCAL statement_timeout = '{TETO_CONSULTA}'")
        return [tuple(r) for r in con.execute(SQL, (no,)).fetchall()]


def _parada(p: Path, idade_s: float, agora: float, pastas: dict) -> bool:
    """Pasta parada = o arquivo MAIS NOVO dentro dela tem mais de `idade_s` (lido uma vez por pasta). O mtime da própria
    pasta não serve: o unlink o muda (3/12: na 1ª rodada real só 647 de 29 mil saíram, e na 2ª as 647 pastas
    tocadas pareciam «recentes»)."""
    try:
        if p.parent not in pastas:
            pastas[p.parent] = max((f.stat().st_mtime for f in p.parent.iterdir() if f.is_file()), default=0.0)
        return agora - max(p.stat().st_mtime, pastas[p.parent]) >= idade_s
    except OSError:
        return False


def rodar(con, no: str, aplicar: bool, idade_dias: float = 3.0, teto_gb: float = 40.0,
          saida: Path | None = None) -> dict:
    agora, idade_s, teto = time.time(), idade_dias * 86400, teto_gb * 1e9
    rel = {"no": no, "modo": "aplicar" if aplicar else "ensaio", "candidatos": 0, "sumidos": 0, "recentes": 0,
           "divergentes": 0, "apagados": 0, "bytes": 0, "teto": False}
    log, pastas = None, {}
    if aplicar:
        saida = saida or RAIZ / "data" / "limpeza_copias"
        saida.mkdir(parents=True, exist_ok=True)
        log = (saida / f"{no}-{dt.datetime.now():%Y%m%d-%H%M%S}.jsonl").open("a", encoding="utf-8")
    try:
        for sha, caminho, bytes_, chave in candidatos(con, no):
            rel["candidatos"] += 1
            p = Path(caminho)
            if not p.is_file():
                rel["sumidos"] += 1
                if aplicar:
                    BO.esquecer(con, sha, no, caminho)          # o índice deixa de apontar para o que não existe
                continue
            if not _parada(p, idade_s, agora, pastas):
                rel["recentes"] += 1
                continue
            tam = p.stat().st_size
            if rel["bytes"] + tam > teto:
                rel["teto"] = True
                break
            if not aplicar:
                rel["apagados"] += 1
                rel["bytes"] += tam
                continue
            if (bytes_ is not None and tam != int(bytes_)) or BO.sha256_arquivo(p) != sha:
                rel["divergentes"] += 1                         # outro arquivo no lugar: fica
                continue
            p.unlink()
            BO.esquecer(con, sha, no, caminho)
            log.write(json.dumps({"sha256": sha, "caminho": caminho, "bytes": tam, "copia_no_frio": chave,
                                  "em": dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False) + "\n")
            rel["apagados"] += 1
            rel["bytes"] += tam
    finally:
        if log:
            log.close()
    rel["gb"] = round(rel["bytes"] / 1e9, 2)
    return rel


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no", required=True)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--idade-dias", type=float, default=3.0)
    ap.add_argument("--teto-gb", type=float, default=40.0)
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import arvore as A
    con = A.conectar()
    try:
        rel = rodar(con, a.no, a.aplicar, a.idade_dias, a.teto_gb)
    finally:
        con.close()
    print("limpar_copias_redundantes: " + json.dumps(rel, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
