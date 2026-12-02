#!/usr/bin/env python3
"""Libera da VM-2 o frio que JÁ ESTÁ no HD externo do it-campo (D:\\JFN-Frio) — o passo que faltou na migração O0.2.

Dono 23/11/2026: «o HD é LUGAR, não cópia extra»; 2/12: «o it-campo não deve ficar com esses arquivos do JFN, e sim
deve ir pro HD externo» e «de um jeito de organizar e economizar storage». A migração de 23–25/11 copiou e conferiu
por md5 (`rclone check`) o `~/arquivo_frio` da VM-2 para o HD e gravou `data/hd_migracao/indice_<src>.jsonl`, mas
nada foi apagado (VM-2 a 92% em 2/12, 37,8 GB só em `sei_pdfs`).

Um arquivo só sai com QUATRO provas: (1) o índice diz `conferido` (md5 igual nos dois lados) e `sai_da_vm2`, sem OCR
pendente; (2) o inventário do nó `itcampo-hd` (PG `inventario_arquivo`, varredura semanal) ainda vê o arquivo no HD
com o mesmo tamanho; (3) o md5 RECALCULADO agora na VM-2 = o do índice; (4) o arquivo não mudou de tamanho.
Cada saída vai para `data/hd_migracao/liberado_<src>.jsonl` (o índice do HD continua dizendo onde está tudo).

    python -m tools.hd_liberar_vm2                 # ensaio: conta o que sairia
    python -m tools.hd_liberar_vm2 --aplicar       # apaga (na VM-2, com o índice copiado para data/hd_migracao)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MIG = RAIZ / "data" / "hd_migracao"
FRIO = Path.home() / "arquivo_frio"
FONTES = ("sei_pdfs", "sei_cache", "sei_fotos", "vm2_quarentena", "vm2_substituidos", "sei_arquivo_substituido")


def caminho_wsl(caminho_hd: str) -> str:
    return "/mnt/d/" + caminho_hd.split(":", 1)[1].lstrip("/") if ":" in caminho_hd[:3] else caminho_hd


def md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def motivo_para_ficar(rec: dict, local: Path, no_hd: dict[str, int]) -> str | None:
    """None = pode apagar. `no_hd` = {caminho no WSL do it-campo: bytes} do inventário do itcampo-hd."""
    if not local.is_file():
        return "já não está na VM-2"
    if not (rec.get("conferido") and rec.get("sai_da_vm2")) or rec.get("pendente_ocr"):
        return "índice: não conferido / não liberado / OCR pendente"
    if no_hd.get(caminho_wsl(rec["caminho_hd"])) != rec["bytes"]:
        return "inventário do HD não vê o arquivo com o mesmo tamanho"
    if local.stat().st_size != rec["bytes"] or md5(local) != rec["md5"]:
        return "md5/tamanho na VM-2 diferente do conferido"
    return None


def indices(src: str) -> list[Path]:
    """O índice da migração e os complementos (md5 conferido dos dois lados depois dela)."""
    return [p for p in [MIG / f"indice_{src}.jsonl", *sorted(MIG.glob(f"indice_{src}_complemento*.jsonl"))] if p.exists()]


def inventario_hd(prefixo: str) -> dict[str, int]:
    from compliance_agent import credenciais
    from compliance_agent.aplicacao.estagios import fatos as E8
    con = E8._conectar_captura({"dsn": credenciais.obter("JFN_EVIDENCIAS_DSN")})   # resolvedor da casa (VM-1 por ssh)
    try:
        return {c: b for c, b in con.execute("SELECT caminho, bytes FROM inventario_arquivo WHERE no = 'itcampo-hd' "
                                             "AND sumido_em IS NULL AND caminho LIKE %s", (prefixo + "%",))}
    finally:
        con.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hd_liberar_vm2")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--fonte", choices=FONTES, action="append")
    a = ap.parse_args(argv)
    no_hd = inventario_hd("/mnt/d/JFN-Frio/")
    total = {"apagados": 0, "bytes": 0, "ficam": {}}
    for src in a.fonte or FONTES:
        inds = indices(src)
        if not inds:
            total["ficam"][f"{src}: sem índice"] = 1
            continue
        log = open(MIG / f"liberado_{src}.jsonl", "a", encoding="utf-8") if a.aplicar else None
        for linha in (ln for ind in inds for ln in open(ind, encoding="utf-8")):
            rec = json.loads(linha)
            local = FRIO / src / rec["origem_rel"]
            m = motivo_para_ficar(rec, local, no_hd)
            if m:
                total["ficam"][m] = total["ficam"].get(m, 0) + 1
                continue
            total["apagados"] += 1
            total["bytes"] += rec["bytes"]
            if a.aplicar:
                local.unlink()
                log.write(json.dumps({"origem_rel": rec["origem_rel"], "caminho_hd": rec["caminho_hd"], "md5": rec["md5"],
                                      "bytes": rec["bytes"], "apagado_em": time.strftime("%F %T")}, ensure_ascii=False) + "\n")
        if log:
            log.close()
            for d in sorted((p for p in (FRIO / src).rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
                if not any(d.iterdir()):            # só pasta vazia
                    d.rmdir()
    total["gb"] = round(total["bytes"] / 1e9, 2)
    print(json.dumps({**total, "modo": "aplicar" if a.aplicar else "ensaio"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
