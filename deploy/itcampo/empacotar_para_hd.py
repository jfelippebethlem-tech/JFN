"""JFN 2/12/2026 — C:\\JFN-Arquivo → HD externo (D:\\JFN-Frio\\itcampo_c_tar) em pacotes de ~1 GB, pelo Windows.

Dono: «tem que liberar storage no C:»; «o it-campo não deve ficar com esses arquivos do JFN, e sim deve ir pro HD
externo»; «pode comprimir, pode zipar». Por quê pacote: robocopy de arquivo pequeno para o HD USB fez 23 arquivos/s.
Regras: cada arquivo é lido UMA vez (o md5 sai da mesma leitura que vai ao pacote); o pacote é RELIDO do HD e cada membro
conferido; só com o lote 100% igual ele entra no manifesto e os originais saem do C:. Retomável: lote que caiu no meio é
refeito (os originais só saem depois da conferência).
Manifesto (uma linha por arquivo): D:\\JFN-Frio\\_indice\\itcampo_c_tar_20261202.jsonl
  {"origem": "it-campo:C:/JFN-Arquivo/<pasta>/<rel>", "pacote": "D:/JFN-Frio/itcampo_c_tar/<pasta>/<nome>.tar[.gz]",
   "membro": "<rel>", "bytes": N, "md5": "...", "em": "..."}
Uso: py -3 empacotar_para_hd.py [pasta ...]
"""
import hashlib
import io
import json
import os
import sys
import tarfile
import time
from pathlib import Path

ORIGEM = Path(r"C:\JFN-Arquivo"); DESTINO = Path(r"F:\JFN-Frio\itcampo_c_tar"); IDX = Path(r"F:\JFN-Frio\_indice")   # 5/12/2026: HD2
MANIF = IDX / "itcampo_c_tar_20261202.jsonl"; LOG = IDX / "empacotar.log"
LOTE = 1024 * 1024 * 1024
COMPRIMIR = {"sei_arquivo_substituido", "vm2_quarentena", "vm2_substituidos"}     # JSON/texto: gz rende
PASTAS = ["sei_arquivo_substituido", "vm2_substituidos", "vm2_quarentena", "sei_fotos_orig", "sei_fotos", "sei_pdfs"]


def diga(t):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {t}\n")


def arquivos(raiz: Path):
    for d, _, fs in os.walk(raiz):
        for n in sorted(fs):
            yield Path(d) / n


def fechar_lote(pasta, n, itens):
    """Escreve o pacote, relê e confere; devolve True se o lote inteiro bateu (manifesto gravado, originais apagados)."""
    gz = pasta in COMPRIMIR
    while True:                     # nunca sobrescreve um pacote já conferido (rodada anterior no mesmo dia)
        nome = f"{pasta}_{time.strftime('%Y%m%d')}_{n:05d}.tar" + (".gz" if gz else "")
        alvo = DESTINO / pasta / nome
        if not alvo.exists():
            break
        n += 1
    alvo.parent.mkdir(parents=True, exist_ok=True)
    esperado = {}
    with (tarfile.open(alvo, "w:gz", compresslevel=6) if gz else tarfile.open(alvo, "w")) as tf:
        for p, rel in itens:
            dado = p.read_bytes()
            esperado[rel] = (hashlib.md5(dado).hexdigest(), len(dado), p)
            ti = tarfile.TarInfo(rel); ti.size = len(dado); ti.mtime = p.stat().st_mtime
            tf.addfile(ti, io.BytesIO(dado))
    vistos = {}
    with tarfile.open(alvo, "r:*") as tf:
        for m in tf:
            if m.isfile():
                vistos[m.name] = hashlib.md5(tf.extractfile(m).read()).hexdigest()
    ruins = [r for r, (h, _, _) in esperado.items() if vistos.get(r) != h]
    if ruins:
        diga(f"{pasta}: LOTE {nome} NÃO CONFERIU ({len(ruins)} membros) — originais ficam; ex.: {ruins[:3]}")
        return False
    em = time.strftime("%Y-%m-%d %H:%M")
    with open(MANIF, "a", encoding="utf-8") as f:
        for rel, (h, b, _) in esperado.items():
            f.write(json.dumps({"origem": f"it-campo:C:/JFN-Arquivo/{pasta}/{rel}", "pacote": alvo.as_posix(),
                                "membro": rel, "bytes": b, "md5": h, "em": em}, ensure_ascii=False) + "\n")
        f.flush(); os.fsync(f.fileno())
    for rel, (_, _, p) in esperado.items():
        p.unlink()
    return True


def main(pastas):
    IDX.mkdir(parents=True, exist_ok=True)
    for pasta in pastas:
        raiz = ORIGEM / pasta
        if not raiz.is_dir():
            continue
        diga(f"{pasta}: início")
        n, itens, tam, tot, bytes_tot, falhas = 0, [], 0, 0, 0, 0
        for p in arquivos(raiz):
            rel = p.relative_to(raiz).as_posix()
            itens.append((p, rel)); tam += p.stat().st_size
            if tam >= LOTE:
                n += 1
                if fechar_lote(pasta, n, itens): tot += len(itens); bytes_tot += tam
                else: falhas += 1
                itens, tam = [], 0
                if n % 10 == 0: diga(f"{pasta}: {n} lotes, {tot} arquivos, {bytes_tot / 1e9:.1f} GB")
        if itens:
            n += 1
            if fechar_lote(pasta, n, itens): tot += len(itens); bytes_tot += tam
            else: falhas += 1
        for d, _, _ in sorted(os.walk(raiz), key=lambda x: -len(x[0])):
            if d != str(raiz) and not os.listdir(d):
                os.rmdir(d)
        diga(f"{pasta}: FIM — {n} lotes, {tot} arquivos, {bytes_tot / 1e9:.2f} GB fora do C:, {falhas} lote(s) sem conferir")
    diga("TUDO FIM")


if __name__ == "__main__":
    main(sys.argv[1:] or PASTAS)
