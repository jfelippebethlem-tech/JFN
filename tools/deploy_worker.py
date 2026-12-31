# -*- coding: utf-8 -*-
"""deploy_worker — E17 `manter:deploy_vm2` (plano mestre v2, O2.4): a árvore do worker anda até o HEAD da VM-1.

Antes (até 24/11/2026) cada script da VM-2 fazia o seu `git pull --ff-only` no início da rodada e seguia com o
código velho se falhasse ("segue com <sha>") — o worker ficava atrás calado (medido: 25 commits atrás na parada).
Agora é um job só, por evento (`codigo_commit`) com a agenda de rede de segurança:

  1. recusa árvore com código local modificado (fora de `data/`): deploy por cima de mudança à mão é deriva;
  2. `git fetch` + `git merge --ff-only @{u}` (= `pull --ff-only`, sem merge nem reset);
  3. confere: HEAD == o sha que o `origin` anuncia AGORA (`ls-remote`) e md5 da árvore de trabalho == md5 do HEAD
     (cada arquivo versionado fora de `data/`, byte a byte) — entrega conferida por md5 dos dois lados;
  4. só se o HEAD MUDOU e conferiu: agenda a RECARGA SUAVE do supervisor num timer transitório (60 s), FORA do
     cgroup deste job: SIGUSR1 só ao processo principal (`--kill-whom=main`; o KillMode=mixed mandaria o sinal aos
     filhos e os mataria) — ele para de reservar, espera os filhos (o longo segue trabalhando; teto 6 h) e sai; o systemd sobe o
     código novo. Antes (até 4/12/2026) era `try-restart`: todo push matava o zelador/folha no meio.

Idempotente: HEAD igual = "sem novidade", sem recarga. A última linha é o efeito (`fluxo.yaml`, log_contem).

    python -m tools.deploy_worker --unit jfn-fluxo@vm2.service [--sem-recarga]
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FORA = ":(exclude)data"          # dado local da máquina (fila, progresso) não é código


def _git(raiz: Path, *args: str, texto: bool = True):
    p = subprocess.run(["git", "-C", str(raiz), *args], capture_output=True, timeout=300)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return p.stdout.decode("utf-8", "replace").strip() if texto else p.stdout


def _blobs(raiz: Path) -> list[tuple[str, str]]:
    """(caminho, sha do blob) de cada arquivo versionado no HEAD, fora de `data/`."""
    linhas = _git(raiz, "ls-tree", "-r", "-z", "HEAD", texto=False).decode("utf-8").split("\0")
    itens = ((ln.split("\t", 1)[1], ln.split()[2]) for ln in linhas if ln and " blob " in ln)
    return sorted(i for i in itens if not i[0].startswith("data/"))


def md5_head(raiz: Path) -> str:
    """md5 do conteúdo do HEAD (um `cat-file --batch` só, sem um processo por arquivo)."""
    itens = _blobs(raiz)
    p = subprocess.run(["git", "-C", str(raiz), "cat-file", "--batch"], input="".join(f"{s}\n" for _, s in itens).encode(),
                       capture_output=True, timeout=600, check=True)
    saida, pos, h = p.stdout, 0, hashlib.md5()
    for caminho, _ in itens:
        fim = saida.index(b"\n", pos)
        tam = int(saida[pos:fim].split()[2])
        h.update(caminho.encode() + b"\0" + hashlib.md5(saida[fim + 1:fim + 1 + tam]).digest())
        pos = fim + 1 + tam + 1
    return h.hexdigest()


def md5_trabalho(raiz: Path) -> str:
    """md5 dos mesmos caminhos lidos do disco; ausente entra como ausente (nunca cai no conteúdo do HEAD)."""
    h = hashlib.md5()
    for caminho, _ in _blobs(raiz):
        p = raiz / caminho
        if p.is_symlink():
            conteudo = str(p.readlink()).encode()
        elif p.is_file():
            conteudo = p.read_bytes()
        else:
            conteudo = b"\0ausente\0"
        h.update(caminho.encode() + b"\0" + hashlib.md5(conteudo).digest())
    return h.hexdigest()


def agendar_recarga(unit: str, sha: str) -> None:
    subprocess.run(["systemd-run", "--user", "--collect", f"--unit=jfn-deploy-recarga-{sha[:8]}", "--on-active=60",
                    "systemctl", "--user", "kill", "--kill-whom=main", "--signal=SIGUSR1", unit], check=True, capture_output=True, timeout=60)


def registrar_navegador(raiz: Path, cache: Path | None = None) -> bool:
    """O JFN aparece como dono do navegador do SEI em `ms-playwright/.links`; True se faltava.

    27/12/2026: na VM-2 o registro não existia e o `playwright install` de outro projeto apagou o chromium do SEI (o
    instalador remove toda versão sem dono registrado). Nome do arquivo = sha1 do caminho, como o Playwright grava."""
    cache = cache or Path.home() / ".cache" / "ms-playwright"
    falta = False
    for pacote in raiz.glob(".venv/lib/python3*/site-packages/playwright/driver/package"):
        dono = cache / ".links" / hashlib.sha1(str(pacote).encode()).hexdigest()
        if cache.is_dir() and not dono.is_file():
            dono.parent.mkdir(exist_ok=True)
            dono.write_text(str(pacote))
            falta = True
    return falta


@contextmanager
def um_por_vez(raiz: Path):
    """31/12/2026: o job da VM-2 e a publicação instalaram juntos; um `merge` parou entre os arquivos e o HEAD, e a máquina passou a recusar
    toda versão nova por «código local modificado». O segundo espera o primeiro acabar."""
    with (raiz / _git(raiz, "rev-parse", "--git-path", "jfn-deploy.lock")).open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def deploy(raiz: Path, unit: str | None, recarregar=agendar_recarga, sha: str | None = None) -> dict:
    """`sha` (religação O9.0): anda até ESTE commit (ff-only) e confere HEAD == sha — a janela fixa o SHA do main
    antes de começar, e commit novo na VM-1 durante a janela não muda o que as 3 máquinas rodam."""
    sujos = _git(raiz, "status", "--porcelain", "--untracked-files=no", "--", ".", FORA)
    if sujos:
        raise RuntimeError(f"código local modificado (deploy recusado): {sujos.splitlines()[:5]}")
    antes = _git(raiz, "rev-parse", "HEAD")
    _git(raiz, "fetch", "-q", "origin")
    _git(raiz, "merge", "--ff-only", "-q", sha or "@{u}")
    head = _git(raiz, "rev-parse", "HEAD")
    if sha:
        if head != sha:
            raise RuntimeError(f"HEAD {head[:10]} ≠ SHA pedido {sha[:10]}")
    else:
        ramo = _git(raiz, "rev-parse", "--abbrev-ref", "@{u}").split("/", 1)[1]
        anunciado = _git(raiz, "ls-remote", "origin", f"refs/heads/{ramo}").split()[0]
        if head != anunciado:
            raise RuntimeError(f"HEAD {head[:10]} ≠ origin/{ramo} {anunciado[:10]} (commit novo durante o deploy? repete)")
    m_head, m_trab = md5_head(raiz), md5_trabalho(raiz)
    if m_head != m_trab:
        raise RuntimeError(f"md5 da árvore {m_trab} ≠ md5 do HEAD {m_head}: entrega NÃO confere")
    mudou = head != antes
    if mudou and unit:
        recarregar(unit, head)
    return {"antes": antes, "head": head, "md5": m_head, "mudou": mudou, "recarga": bool(mudou and unit)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.deploy_worker")
    ap.add_argument("--unit", help="supervisor a recarregar quando o HEAD muda (ex.: jfn-fluxo@vm2.service)")
    ap.add_argument("--sem-recarga", action="store_true")
    ap.add_argument("--sha", help="anda até este commit exato (religação O9.0) em vez do anunciado pelo origin")
    a = ap.parse_args(argv)
    try:
        if a.sha and len(a.sha) != 40:
            raise RuntimeError(f"--sha tem de ser o SHA completo (40 hex): {a.sha!r}")
        with um_por_vez(RAIZ):
            r = deploy(RAIZ, None if a.sem_recarga else a.unit, sha=a.sha)
        if registrar_navegador(RAIZ):
            print("deploy_worker: navegador do SEI estava sem dono registrado — registrado")
    except (RuntimeError, subprocess.SubprocessError, OSError) as e:
        print(f"deploy_worker: FALHOU — {e}")
        return 1
    estado = ("recarga agendada" if r["recarga"] else "sem recarga") if r["mudou"] else "sem novidade"
    print(f"deploy_worker: HEAD {r['head']} confere (md5 {r['md5']}; antes {r['antes'][:10]}; {estado})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
