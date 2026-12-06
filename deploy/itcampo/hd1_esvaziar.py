"""JFN 5/12/2026 — esvazia o HD1 (D:) depois da cópia para o HD2 (F:), pelo Windows do it-campo.

Dono 5/12: «libera todo o hd1 jogando tudo pro 2 que é maior». A cópia (`hd1_para_hd2.py`) leu cada arquivo uma vez,
gravou no HD2 e RELEU o que gravou conferindo o md5; o manifesto guarda o resultado. Aqui só sai do HD1 o arquivo que:
  1. está no manifesto como `copiado`/`ja_igual`, com md5;
  2. tem no HD1 o MESMO tamanho registrado (não mudou depois da cópia);
  3. existe no HD2 com o mesmo tamanho;
e, antes de apagar QUALQUER coisa, uma amostra de 1 a cada 200 arquivos (no mínimo 50) é relida no HD2 e o md5 tem de
bater com o manifesto — um erro na amostra = nada é apagado.
Qualquer arquivo das pastas copiadas que NÃO esteja assim (fora do manifesto, conflito, tamanho mudou) = nada é apagado:
a lista sai no relatório para decidir. Fora das pastas copiadas (Seagate, System Volume Information…) nada é tocado.
No fim o HD1 recebe `LEIAME-HD1-ESVAZIADO.md` (para onde foi e o manifesto) e as pastas vazias saem.

Uso (Windows): py -3 hd1_esvaziar.py             # ensaio: diz o que apagaria, apaga nada
               py -3 hd1_esvaziar.py --aplicar
               py -3 hd1_esvaziar.py --manter manter.json [--aplicar]
`--manter`: lista JSON de {"arquivo": "D:/...", "motivo": "..."} que FICAM no HD1 sem bloquear o resto (o problema
foi explicado fora daqui, ex.: arquivado depois na porta do HD2 pelo E7, ou índice ainda exportado ao HD1). Só faz
apagar MENOS — nunca transforma um problema em exclusão.
"""
import json
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hd1_para_hd2 import IDX, MANIF, OK, PARES, arquivos, md5_de  # noqa: E402

RELATORIO = IDX / "hd1_esvaziar.json"
LEIAME_HD1 = Path(r"D:\LEIAME-HD1-ESVAZIADO.md")


def ler_manifesto(manif: Path) -> dict:
    """`de` → último registro (a cópia só acrescenta; linha cortada é ignorada)."""
    out = {}
    with open(manif, encoding="utf-8") as f:
        for ln in f:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get("de"):
                out[r["de"]] = r
    return out


def planejar(pares, man: dict, manter: dict | None = None) -> dict:
    apagar, problemas, mantidos = [], [], []
    manter = manter or {}
    for de, para in pares:
        if not de.exists():
            continue
        for src in arquivos(de):
            chave = src.as_posix()
            if chave in manter:
                mantidos.append({"arquivo": chave, "motivo": manter[chave]})
                continue
            r = man.get(chave)
            dst = para / src.relative_to(de)
            if not r or r.get("estado") not in OK or not r.get("md5"):
                problemas.append({"arquivo": chave, "motivo": f"fora do manifesto ou {r and r.get('estado')}"})
            elif src.stat().st_size != int(r["bytes"]):
                problemas.append({"arquivo": chave, "motivo": "tamanho no HD1 mudou depois da cópia"})
            elif not dst.is_file() or dst.stat().st_size != int(r["bytes"]):
                problemas.append({"arquivo": chave, "motivo": "ausente ou de outro tamanho no HD2"})
            else:
                apagar.append((src, dst, r["md5"], int(r["bytes"])))
    return {"apagar": apagar, "problemas": problemas, "mantidos": mantidos}


def amostra_confere(apagar, n_min=50, fracao=200, md5=md5_de) -> list:
    k = min(len(apagar), max(n_min, len(apagar) // fracao))
    return [dst.as_posix() for _, dst, m, _ in random.sample(apagar, k) if md5(dst) != m]


def apagar_vazias(raiz: Path) -> int:
    n = 0
    for d, subs, fs in os.walk(raiz, topdown=False):
        if not os.listdir(d):
            os.rmdir(d)
            n += 1
    return n


def main(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    aplicar = "--aplicar" in args
    manter = {}
    if "--manter" in args:
        i = args.index("--manter") + 1
        if i >= len(args) or args[i].startswith("--"):
            print("uso: --manter <arquivo.json> (lista de {arquivo, motivo})", file=sys.stderr)
            return 2
        manter = {m["arquivo"]: m["motivo"] for m in json.loads(Path(args[args.index("--manter") + 1]).read_text(
            encoding="utf-8"))}
    plano = planejar(PARES, ler_manifesto(MANIF), manter)
    ap, pb = plano["apagar"], plano["problemas"]
    rel = {"em": time.strftime("%Y-%m-%d %H:%M:%S"), "modo": "aplicar" if aplicar else "ensaio",
           "a_apagar": len(ap), "bytes": sum(b for *_, b in ap), "problemas": len(pb), "exemplos_problema": pb[:200],
           "mantidos_no_hd1": plano["mantidos"]}
    if pb:
        rel["recusado"] = "há arquivo das pastas copiadas sem prova de cópia no HD2 — nada apagado"
    else:
        ruins = amostra_confere(ap)
        rel["amostra_md5_ruins"] = ruins
        if ruins:
            rel["recusado"] = "md5 da amostra relida no HD2 não bate com o manifesto — nada apagado"
    if aplicar and "recusado" not in rel:
        for src, *_ in ap:
            src.unlink()
        rel["pastas_vazias_removidas"] = sum(apagar_vazias(de) for de, _ in PARES if de.exists())
        LEIAME_HD1.write_text(
            "# HD1 (JFN-HD1, 932 GB) — esvaziado em " + rel["em"] + "\n\n"
            "Pedido do dono (5/12/2026): «libera todo o hd1 jogando tudo pro 2». Todo o conteúdo de D:\\JFN-Frio e\n"
            "D:\\Dossies está no HD2 (JFN-HD2, 4 TB, F:) no MESMO caminho (F:\\JFN-Frio, F:\\Dossies), copiado e\n"
            f"conferido por md5. Manifesto: {MANIF} ({len(ap)} arquivos). Relatório: {RELATORIO}.\n"
            + ("\nFicaram aqui de propósito (motivo no relatório):\n" + "".join(f"- {m['arquivo']}\n" for m in plano["mantidos"])
               if plano["mantidos"] else ""), encoding="utf-8")
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in rel.items() if k != "exemplos_problema"}, ensure_ascii=False))
    return 0 if "recusado" not in rel else 2


if __name__ == "__main__":
    raise SystemExit(main())
