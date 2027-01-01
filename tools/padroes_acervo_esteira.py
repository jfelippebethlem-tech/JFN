# -*- coding: utf-8 -*-
"""Põe na réplica dos padrões o processo que só a ESTEIRA leu (24/12/2026). Roda no it-campo, antes de `padroes_varrer`.

Os detectores de `compliance_agent/padroes` leem `data/sei_arquivo`, que não recebe processo novo desde o começo de
dezembro: 3.965 dos 10.008 processos com texto da esteira (E4/E5) ficavam fora. Aqui cada um ganha, no formato que eles
já leem, um manifesto e `texto/NNN_titulo.e4.json.txt`, que é LIGAÇÃO FÍSICA para o lateral (`sei/acervo_texto.bruto` o
decodifica): nenhum texto é copiado. Processo que a VM-1 arquivou fica como está, se ela tiver ao menos tantos documentos com texto. Documento lido por OCR leva
`ocr_motor`, e o número dele que ainda não foi conferido rebaixa o achado (`padroes/_comum.travar_ocr_ia`).

Cada máquina guarda só o texto que ela leu. 31/12/2026: 194.292 documentos de 16.752 processos estavam na VM-2 ou na VM-3 e não no
it-campo; a planilha de cotações do 080002/002234/2024 (74770162), que acende `cotacoes_diferenca_fixa`, era um deles. `--texto`
recebe também a cópia do que falta (`padroes_remoto.sh`).

    python -m tools.padroes_acervo_esteira --texto ~/JFN-worker/data/sei_texto ~/jfn-replica/texto_de_fora \\
        --cache ~/JFN-worker/data/sei_cache \\
        ~/jfn-replica/manifestos/vm2 ~/jfn-replica/manifestos/vm3 \\
        --arquivo ~/jfn-replica/data/sei_arquivo --lista ~/jfn-replica/.da_esteira
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import re
from pathlib import Path

from compliance_agent.rotina_base import gravar_json
from compliance_agent.sei.documentos_alheios import numero_do_contexto
from tools.sei_arquivar_do_cache import _slug_arquivo

_TAG = re.compile(r"\d{6}_\d{6}_\d{4}")
FOLGA_S = 120            # texto que chegou enquanto o processo era montado: refazer na próxima


def _serve(p: Path) -> bool:
    """O lateral tem texto do documento? Lê só o começo: as chaves saem em ordem, e as páginas vêm depois destas."""
    with p.open("rb") as f:
        cab = f.read(4096)
    chars, invalido = re.search(rb'"chars": (\d+)', cab), re.search(rb'"invalido": "([^"]*)"', cab)
    return bool(chars and int(chars[1])) and not (invalido and invalido[1])


def _origem(p: Path) -> list:
    """Quem fez o arquivo (códigos que o E4 grava, `forense/origem_arquivos`). O lateral do OCR não tem: vale o E4 dos mesmos bytes, ao lado."""
    try:
        with p.with_name(p.name.replace(".e5.json", ".e4.json")).open("rb") as f:
            m = re.search(rb'"origem": (\[.*?\]), "pacote"|"origem": (\[.*?\]), "paginas"', f.read(65536))
        return json.loads(m[1] or m[2]) if m else []
    except (OSError, ValueError):
        return []


def laterais(*pastas: Path) -> dict[str, Path]:
    """{nº do documento: lateral que vale}: o do OCR (E5, que já traz o nativo junto) antes do nativo (E4); depois, o mais novo.
    Várias pastas = o mesmo processo lido em mais de uma máquina."""
    out: dict[str, tuple] = {}
    for p in (p for pasta in pastas if pasta.is_dir() for p in pasta.iterdir()):
        m = re.fullmatch(r"sei_(\d+)\.[0-9a-f]+\.e([45])\.json", p.name)
        if m and _serve(p):
            k = (m[2], p.stat().st_mtime, p)
            if m[1] not in out or k > out[m[1]]:
                out[m[1]] = k
    return {n: k[2] for n, k in out.items()}


def documentos(tag: str, caches: list[Path]) -> list[dict] | None:
    """Documentos do manifesto mais completo entre os caches (a captura pode ter ficado noutra máquina); None = nenhum tem."""
    achados = []
    for c in caches:
        try:
            man = json.loads((c / f"integra_{tag}" / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        achados.append(man if isinstance(man, list) else man.get("docs") or [])
    return max(achados, key=len, default=None)


def so_da_vm1(pasta: Path, da_esteira: list[dict]) -> list[dict]:
    """Documentos com texto que a pasta da VM-1 tem e a esteira não. 1º/01/2027: trocar o manifesto inteiro escondia-os das regras; a
    NF 604 do 080002/000309/2025 sumia, e com ela o achado de despesa sem prévio empenho. `vm1` marca a origem para a próxima montagem;
    o índice 200000+ não se confunde com o da esteira (`numero_doc` cita o nº SEI)."""
    def num(d: dict) -> str:
        return (re.findall(r"\d{6,}", str(d.get("titulo") or "")) or [str(d.get("titulo") or "")])[-1]
    try:
        man = json.loads((pasta / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    docs = [d for d in (man.get("docs") if isinstance(man, dict) else man) or [] if isinstance(d, dict)]
    if isinstance(man, dict) and man.get("origem") == "esteira":
        docs = [d for d in docs if d.get("vm1")]
    ja, out = {num(d) for d in da_esteira}, []
    for d in docs:
        if d.get("texto") and num(d) not in ja and (pasta / d["texto"]).is_file():
            ja.add(num(d))
            i = int(d.get("i") or 0)
            out.append({**d, "i": i if i >= 200000 else 200000 + i, "vm1": True})
    return out


def montar(tag: str, textos: list[Path], caches: list[Path], destino: Path) -> int | None:
    """Nº de documentos com texto do processo na réplica; None = sem manifesto da captura em nenhum dos caches."""
    docs = documentos(tag, caches)
    if docs is None:
        return None
    lat, processo, novos = laterais(*(t / tag for t in textos)), tag.replace("_", "/"), []
    for d in docs:
        nums, alheio = re.findall(r"\d{6,}", str(d.get("titulo") or "")), numero_do_contexto(d.get("contexto"))
        p = lat.get(nums[-1]) if nums else None
        if p and not (alheio and alheio != processo):
            i = int(d.get("i") or 0)
            nome = f"{_slug_arquivo(str(d['titulo']), i)[:-4]}.{p.name.split('.', 2)[2]}.txt"
            origem = _origem(p)
            novos.append(({"i": i, "titulo": d["titulo"], "texto": f"texto/{nome}", **({"origem": origem} if origem else {}),
                           **({"ocr_motor": "reserva (E5)"} if p.name.endswith(".e5.json") else {})}, p))
    if not novos:
        return 0
    (destino / tag / "texto").mkdir(parents=True, exist_ok=True)
    for d, p in novos:
        lig = destino / tag / d["texto"]
        if not (lig.exists() and lig.samefile(p)):
            tmp = lig.with_name(lig.name + ".tmp")
            tmp.unlink(missing_ok=True)
            try:
                os.link(p, tmp)
            except OSError as e:                          # 31/12/2026: na VM-2 os textos moram noutro volume (btrfs)
                if e.errno != errno.EXDEV:
                    raise
                os.symlink(p.resolve(), tmp)
            os.replace(tmp, lig)
    da_vm1 = so_da_vm1(destino / tag, [d for d, _ in novos])
    gravar_json(destino / tag / "manifest.json", {"processo": processo, "origem": "esteira", "docs": [d for d, _ in novos] + da_vm1,
                                                  "total_arvore": len(docs)})
    return len(novos) + len(da_vm1)


def esteira_tem_mais(tag: str, textos: list[Path], caches: list[Path], arquivo: Path) -> bool:
    """A esteira leu mais documentos do processo do que a pasta da VM-1 tem. 1º/01/2027: 3.521 pastas de lá estão vazias desde
    novembro («nada foi capturado») e tomavam o lugar do processo já lido: 1.662 processos e 115.194 documentos que regra nenhuma via."""
    lidos = {m[1] for t in textos if (t / tag).is_dir() for f in os.listdir(t / tag)
             if (m := re.fullmatch(r"sei_(\d+)\.[0-9a-f]+\.e[45]\.json", f))}
    if not lidos:
        return False
    dela = sum((re.findall(r"\d{6,}", str(d.get("titulo") or "")) or [""])[-1] in lidos for d in documentos(tag, caches) or [])
    try:
        man = json.loads((arquivo / tag / "manifest.json").read_text(encoding="utf-8"))
        da_vm1 = sum(bool(d.get("texto")) for d in (man.get("docs") if isinstance(man, dict) else man) or [])
    except (OSError, ValueError):
        da_vm1 = 0
    return dela > da_vm1


def em_dia(tag: str, textos: list[Path], caches: list[Path], destino: Path) -> bool:
    """Nada do processo mudou desde que foi montado. 31/12/2026: a rodada relia os 25.516 (26 GB) e gastava 50 min antes da 1ª regra.
    Pelo `ctime`: o rsync preserva o mtime e esconderia o texto recém-chegado."""
    def quando(p: Path) -> float:
        try:
            return p.stat().st_ctime
        except OSError:
            return 0.0
    fontes = [t / tag for t in textos] + [c / f"integra_{tag}" / "manifest.json" for c in caches] + [Path(__file__)]
    return max(map(quando, fontes)) < quando(destino / tag / "manifest.json") - FOLGA_S


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    for x in ("texto", "cache", "arquivo", "lista"):
        ap.add_argument(f"--{x}", type=Path, required=True, nargs="+" if x in ("cache", "texto") else None)
    a = ap.parse_args(argv)
    antes = set(a.lista.read_text(encoding="utf-8").split()) if a.lista.exists() else set()
    da_vm1 = {p.name for p in a.arquivo.iterdir()} - antes
    da_vm1 -= (melhores := {t for t in da_vm1 if _TAG.fullmatch(t) and esteira_tem_mais(t, a.texto, a.cache, a.arquivo)})
    alvos = sorted({p.name for t in a.texto if t.is_dir() for p in t.iterdir() if _TAG.fullmatch(p.name)} - da_vm1)
    # a lista vai ANTES de montar: o que está nela o rsync da réplica não apaga (replica_sync.sh), e o que sai dela, sim
    a.lista.write_text("\n".join(alvos) + "\n", encoding="utf-8")
    mudou = [t for t in alvos if t in melhores or not em_dia(t, a.texto, a.cache, a.arquivo)]
    n = [montar(t, a.texto, a.cache, a.arquivo) for t in mudou]
    print(json.dumps({"ev": "acervo_esteira", "iguais": len(alvos) - len(mudou), "processos": sum(bool(x) for x in n), "docs": sum(x or 0 for x in n),
                      "sem_manifesto": n.count(None), "sem_texto": n.count(0), "da_vm1": len(da_vm1),
                      "trocados_da_vm1": len(melhores)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
