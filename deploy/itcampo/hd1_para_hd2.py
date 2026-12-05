"""JFN 5/12/2026 — HD1 (JFN-HD1, 932 GB, D:) → HD2 (JFN-HD2, 4 TB, F:), pelo Windows do it-campo.

Dono 5/12: «não estou vendo sentido em usar 2 HDs externos [...] jogar tudo que tá no HD1 pro HD2 e fazer dele o
principal de tudo» e «tem que reindexar tudo pro sistema saber onde os arquivos todos foram parar».

Este passo só COPIA e CONFERE; nunca apaga nada do HD1 (o que fazer com ele é decisão do dono). Cada arquivo:
  1. lido uma vez do HD1 (o md5 sai da mesma leitura que grava `<destino>.parcial` no HD2);
  2. o `.parcial` é RELIDO do HD2 e o md5 comparado; o tamanho no HD1 não pode ter mudado durante a cópia;
  3. só então vira o nome final e entra no manifesto com estado `copiado`.
Destino que já existe: tamanho igual → confere md5 dos dois lados (`ja_igual`); diferente → `conflito`, NÃO sobrescreve.
Retomável: o que já está `copiado`/`ja_igual` no manifesto é pulado.
Manifesto (uma linha por arquivo): F:\\JFN-Frio\\_indice\\hd1_para_hd2_20261205.jsonl
  {"de": "D:/JFN-Frio/<rel>", "para": "F:/JFN-Frio/<rel>", "bytes": N, "md5": "...", "estado": "...", "em": "..."}
Uso (Windows): py -3 hd1_para_hd2.py            # roda tudo
               py -3 hd1_para_hd2.py --contar   # só conta arquivos e bytes por pasta
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

PARES = [(Path(r"D:\JFN-Frio"), Path(r"F:\JFN-Frio")), (Path(r"D:\Dossies"), Path(r"F:\Dossies"))]
IDX = Path(r"F:\JFN-Frio\_indice")
MANIF = IDX / "hd1_para_hd2_20261205.jsonl"
LOG = IDX / "hd1_para_hd2.log"
BLOCO = 8 * 1024 * 1024
OK = {"copiado", "ja_igual"}


def diga(t, log=None):
    log = log or LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {t}\n")


def md5_de(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(BLOCO), b""):
            h.update(b)
    return h.hexdigest()


def ja_feitos(manif: Path) -> set:
    feitos = set()
    if manif.exists():
        with open(manif, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue                     # linha cortada por queda: o arquivo é refeito
                if r.get("estado") in OK:
                    feitos.add(r["de"])
    return feitos


def copiar_um(src: Path, dst: Path) -> dict:
    """Copia e confere UM arquivo; devolve o registro do manifesto (sem 'de'/'para'/'em')."""
    tam = src.stat().st_size
    if dst.exists():
        if dst.stat().st_size != tam:
            return {"bytes": tam, "estado": "conflito", "nota": f"destino já existe com {dst.stat().st_size} bytes"}
        m1, m2 = md5_de(src), md5_de(dst)
        return {"bytes": tam, "md5": m1, "estado": "ja_igual" if m1 == m2 else "conflito",
                **({} if m1 == m2 else {"nota": f"mesmo tamanho, md5 do destino {m2}"})}
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".parcial")
    h = hashlib.md5()
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        for b in iter(lambda: fi.read(BLOCO), b""):
            h.update(b)
            fo.write(b)
        fo.flush()
        os.fsync(fo.fileno())
    m1 = h.hexdigest()
    m2 = md5_de(tmp)
    if m1 != m2 or src.stat().st_size != tam or tmp.stat().st_size != tam:
        tmp.unlink(missing_ok=True)
        return {"bytes": tam, "md5": m1, "estado": "divergente", "nota": f"releitura {m2}"}
    os.replace(tmp, dst)
    reg = {"bytes": tam, "md5": m1, "estado": "copiado"}
    try:
        st = src.stat()
        os.utime(dst, (st.st_atime, st.st_mtime))
    except OSError as e:                     # conteúdo já conferido; só a data ficou a da cópia
        reg["nota"] = f"data não copiada: {e}"[:200]
    return reg


def arquivos(raiz: Path):
    for d, subs, fs in os.walk(raiz):
        subs.sort()
        for n in sorted(fs):
            if not n.endswith(".parcial"):
                yield Path(d) / n


def rodar(pares=None, manif=None, log=None) -> dict:
    pares, manif = pares or PARES, manif or MANIF
    manif.parent.mkdir(parents=True, exist_ok=True)
    feitos = ja_feitos(manif)
    cont = {"copiado": 0, "ja_igual": 0, "conflito": 0, "divergente": 0, "erro": 0, "pulado": 0, "bytes": 0}
    t0 = time.time()
    with open(manif, "a", encoding="utf-8") as out:
        for de, para in pares:
            if not de.exists():
                diga(f"origem ausente: {de}", log)
                continue
            for src in arquivos(de):
                rel = src.relative_to(de)
                chave = (de / rel).as_posix()
                if chave in feitos:
                    cont["pulado"] += 1
                    continue
                dst = para / rel
                try:
                    reg = copiar_um(src, dst)
                except OSError as e:
                    reg = {"estado": "erro", "nota": str(e)[:300]}
                reg = {"de": chave, "para": dst.as_posix(), **reg, "em": time.strftime("%Y-%m-%dT%H:%M:%S")}
                out.write(json.dumps(reg, ensure_ascii=False) + "\n")
                out.flush()
                cont[reg["estado"]] += 1
                cont["bytes"] += reg.get("bytes", 0) if reg["estado"] in OK else 0
                n = sum(cont[k] for k in ("copiado", "ja_igual", "conflito", "divergente", "erro"))
                if n % 2000 == 0:
                    diga(f"{n} arquivos · {cont['bytes'] / 1e9:.1f} GB · {cont} · {time.time() - t0:.0f} s", log)
    diga(f"FIM {cont} em {time.time() - t0:.0f} s", log)
    return cont


def contar(pares=None) -> None:
    for de, _ in pares or PARES:
        n = b = 0
        for p in arquivos(de):
            n += 1
            b += p.stat().st_size
        print(f"{de}: {n} arquivos, {b / 1e9:.1f} GB")


def prioridade_baixa() -> None:
    if os.name == "nt":                     # BELOW_NORMAL: não disputa CPU/disco com os workers do it-campo
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)


if __name__ == "__main__":
    if "--contar" in sys.argv:
        contar()
    else:
        prioridade_baixa()
        diga("INÍCIO")
        print(json.dumps(rodar(), ensure_ascii=False))
