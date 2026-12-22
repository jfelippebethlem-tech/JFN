"""Índice de ATIVOS das máquinas: o que é, para que serve, quem usa e se pode sair (dono, 22/12/2026: «o second brain tem que
ter um indice pra vc perfeito»). O inventário (`tools/inventario.py`) diz ONDE está cada arquivo; este diz PARA QUE serve.

Fonte única: `~/vault/indices/ativos.yaml`. `ATIVOS.md` é gerado.
    python -m tools.ativos nota              regenera ~/vault/indices/ATIVOS.md
    python -m tools.ativos diario            idem, e aponta pasta grande do inventário sem finalidade registrada (rotina)
    python -m tools.ativos onde <termo>      o que o registro diz de um caminho ou nome
    python -m tools.ativos faltam <arquivo>  linhas `du -m` (MB<TAB>caminho) sem registro
    python -m tools.ativos distribuir        leva a trava do cérebro e o índice às outras máquinas (rotina)
"""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

INDICES = Path.home() / "vault/indices"
CAMPOS = ("maquina", "caminho", "para_que", "quem_usa", "apagar", "certeza")
APAGAR = {"nao", "perguntar", "rotina"}
CERTEZA = {"provado", "registro", "confirmar"}


def ler(arq: Path | None = None) -> list[dict]:
    import yaml
    fora = []
    for linha in yaml.safe_load((arq or INDICES / "ativos.yaml").read_text(encoding="utf-8"))["ativos"]:
        partes = [p.strip() for p in str(linha).split(" | ")]
        if len(partes) != len(CAMPOS):
            raise ValueError(f"ativo com {len(partes)} campos: {linha}")
        a = dict(zip(CAMPOS, partes))
        if a["apagar"] not in APAGAR or a["certeza"] not in CERTEZA:
            raise ValueError(f"valor fora do vocabulário: {linha}")
        fora.append(a)
    return fora


def _norma(p: str) -> str:
    p = re.sub(r"^(?:/home/(?:ubuntu|iterj)|\$HOME|~)(?=/|$)", "~", p.strip().strip("'\""))
    p = re.sub(r"^/mnt/([a-z])(?=/|$)", r"\1:", p.replace("\\", "/"))
    return re.sub(r"/+", "/", p).rstrip("/").lower()


def cobre(ativo: dict, caminho: str) -> bool:
    """O caminho é o ativo, está dentro dele, ou o contém (apagar o pai apaga o ativo)."""
    a, c = _norma(ativo["caminho"]), _norma(caminho)
    return bool(c) and (a == c or c.startswith(a + "/") or a.startswith(c + "/"))


def onde(termo: str, lista: list[dict] | None = None) -> list[dict]:
    lista = ler() if lista is None else lista
    return [a for a in lista if cobre(a, termo)] or [
        a for a in lista if termo.lower() in f"{a['caminho']} {a['para_que']}".lower()]


SQL_PASTAS = """SELECT no, substring(caminho from '^((/[^/]+){3})/') AS pasta, sum(bytes) FROM inventario_arquivo
 WHERE sumido_em IS NULL GROUP BY 1, 2 HAVING sum(bytes) >= %s ORDER BY 3 DESC"""


def sem_registro(pastas: list[tuple], lista: list[dict]) -> list[tuple]:
    """Pastas grandes do inventário (nó, caminho, bytes) que nenhum ativo da mesma máquina cobre."""
    return [(no, c, int(b)) for no, c, b in pastas
            if c and not any(a["maquina"] == no and cobre(a, c) for a in lista)]


def nota(lista: list[dict], faltam: list[tuple] | None = None) -> str:
    L = ["---", "tipo: indice", "gerado_por: tools/ativos.py nota", "---", "# Ativos das máquinas: para que serve cada coisa", "",
         f"> Gerado em {datetime.now():%d/%m/%Y %H:%M} a partir de `indices/ativos.yaml` (editar lá). Onde está cada arquivo: "
         "[[ONDE-ESTA-TUDO]].", "> **Nada sai sem o ok do dono.** «confirmar» = finalidade não provada; conferir antes de usar.", ""]
    for m in dict.fromkeys(a["maquina"] for a in lista):
        L += [f"## {m}", "", "| Caminho | Para que serve | Quem usa | Apagar | Certeza |", "|---|---|---|---|---|"]
        L += [f"| `{a['caminho']}` | {a['para_que']} | {a['quem_usa']} | {a['apagar']} | {a['certeza']} |"
              for a in lista if a["maquina"] == m] + [""]
    if faltam is not None:
        L += ["## Sem finalidade registrada (medido no inventário, 1 GB ou mais)", ""]
        L += [f"- {no} · `{c}` · {b / 1e9:.1f} GB"
              for no, c, b in faltam] or ["Nada pendente."]
    return "\n".join(L) + "\n"


GANCHO = Path.home() / ".claude/hooks"
DESTINOS = ("vm2", "vm3", "it-campo")


def distribuir(rodar=subprocess.run) -> list[str]:
    """Leva o gancho e o índice às outras máquinas; devolve as que NÃO receberam (máquina fora do ar é dita, não escondida).
    No it-campo o ssh cai no Windows: os arquivos vão para a pasta do usuário e o WSL os copia."""
    arqs = [str(GANCHO / "cerebro_antes.py"), str(Path(__file__).resolve()), str(INDICES / "ativos.yaml")]
    fora = []
    for h in DESTINOS:
        win = h == "it-campo"
        pasta = "cerebro-gancho" if win else ".claude/hooks"
        copia = (f"cd {'/mnt/c/Users/iterj/cerebro-gancho' if win else '~/.claude/hooks'} && mkdir -p ~/.claude/hooks && "
                 "cp ativos.py ~/.claude/hooks/ativos_jfn.py && "
                 + ("cp cerebro_antes.py ativos.yaml ~/.claude/hooks/ && " if win else "") + "chmod 700 ~/.claude/hooks/cerebro_antes.py")
        remoto = f'wsl -d Ubuntu -u iterj -e bash -c "{copia}"' if win else copia
        try:
            ok = rodar(["scp", "-q", "-o", "ConnectTimeout=15", *arqs, f"{h}:{pasta}/"], timeout=90).returncode == 0 \
                and rodar(["ssh", "-o", "ConnectTimeout=15", h, remoto], timeout=90).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        if not ok:
            fora.append(h)
    return fora


def main(argv: list[str]) -> int:
    if argv[:1] == ["nota"]:
        (INDICES / "ATIVOS.md").write_text(nota(ler()), encoding="utf-8")
    elif argv[:1] == ["diario"]:
        from compliance_agent.aplicacao.estagios import fatos as E8
        lista = ler()
        faltam = sem_registro(E8._conectar_captura({}).execute(SQL_PASTAS, (10**9,)).fetchall(), lista)
        (INDICES / "ATIVOS.md").write_text(nota(lista, faltam), encoding="utf-8")
        print(f"ativos: {len(lista)} registrados, {len(faltam)} pasta(s) grande(s) sem finalidade")
    elif argv[:1] == ["distribuir"]:
        fora = distribuir()
        print("trava do cérebro: " + (f"NÃO chegou em {', '.join(fora)}" if fora else f"em dia em {', '.join(DESTINOS)}"))
        return 1 if fora else 0
    elif argv[:1] == ["onde"] and len(argv) > 1:
        for a in onde(" ".join(argv[1:])) or [{"sem registro": "não prova que é inútil"}]:
            print(" · ".join(a.values()) if "caminho" in a else a)
    elif argv[:1] == ["faltam"] and len(argv) > 1:
        lista = ler()
        for linha in Path(argv[1]).read_text(encoding="utf-8").splitlines():
            mb, _, cam = linha.partition("\t")
            if cam and not any(cobre(a, cam) for a in lista):
                print(f"{mb}\t{cam}")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
