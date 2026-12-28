"""Mantém em dia os programas de TERCEIROS das nossas máquinas (E17; dono 25/12/2026: «tudo isso que temos de gits, hermes,
graphify, git nexus, obsidian […] tem que ser atualizados com frequencia em todas as maquinas»). Roda em cada nó.

A lista, a política e o teste de cada um ficam em `config/programas.yaml` (fonte única). Um por vez: testa como está, guarda
uma cópia, atualiza, testa de novo; se o teste falha, a cópia volta sozinha e a execução termina em erro.
Nunca entra versão com menos de `dias_minimos` de publicada, nem troca do primeiro número da versão (só avisa), nem se
toca repositório com mudança local.

    python -m tools.atualizar_programas --no vm1                        ensaio (padrão): mostra o que faria
    python -m tools.atualizar_programas --no vm1 --aplicar              faz
    python -m tools.atualizar_programas --no vm1 --aplicar --seguranca  só o que tem falha pública conhecida (diário)
    → última linha: `atualizar_programas: {json}`; placar em data/programas_<nó>.json
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import yaml
from packaging.version import InvalidVersion, Version

RAIZ = Path(__file__).resolve().parents[1]
CONFIG = RAIZ / "config" / "programas.yaml"
CASA = Path.home()
GUARDA = CASA / ".cache" / "jfn-programas"
POLITICAS = ("auto", "so_avisa", "fixo")
ATUALIZAVEIS = ("uv-tool", "pip-venv", "pipx", "npm", "npm-windows", "binario", "git", "plugin")
SO_LEITURA = ("manual", "rotina")          # manual: sem atualizador; rotina: outra rotina nossa atualiza
RUINS = ("erro", "voltou", "falhou", "ja_quebrado")
ERROS = (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired)
AMBIENTE = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "NO_COLOR": "1",
            "PATH": f"{CASA}/.local/bin:{CASA}/.npm-global/bin:{CASA}/bin:{os.environ.get('PATH', '/usr/bin:/bin')}"}


class NovaDemais(RuntimeError):
    """Recusada antes de instalar: nada mudou."""


# ───────────── configuração ─────────────
def carregar(caminho: Path = CONFIG) -> dict:
    cfg = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    for p in cfg["programas"]:
        for no, local in p["nos"].items():
            i = {**p, **(local or {})}
            onde = f"{p['nome']}@{no}"
            if no not in cfg["nos"]:
                raise ValueError(f"{onde}: nó desconhecido")
            if i.get("politica") not in POLITICAS:
                raise ValueError(f"{onde}: política obrigatória ({', '.join(POLITICAS)})")
            if i.get("como") not in ATUALIZAVEIS + SO_LEITURA:
                raise ValueError(f"{onde}: `como` desconhecido: {i.get('como')}")
            if i["politica"] == "auto" and not (i["como"] in ATUALIZAVEIS and i.get("fumaca")):
                raise ValueError(f"{onde}: `auto` exige teste de fumaça e instalação que saiba voltar")
            if i["politica"] != "auto" and not i.get("motivo"):
                raise ValueError(f"{onde}: `{i['politica']}` exige motivo")
    return cfg


def itens_do_no(cfg: dict, no: str) -> list[dict]:
    return [{**{k: v for k, v in p.items() if k != "nos"}, **(p["nos"][no] or {}), "no": no}
            for p in cfg["programas"] if no in p["nos"]]


# ───────────── ferramentas ─────────────
def rodar(cmd: list | str, timeout: int = 1800, **kw) -> str:
    """Lista = direto; texto = bash. Código de saída diferente de zero levanta."""
    r = subprocess.run([str(c) for c in cmd] if isinstance(cmd, list) else ["bash", "-c", "set -eo pipefail; " + cmd],
                       capture_output=True, text=True, errors="replace", timeout=timeout, env=AMBIENTE,
                       stdin=subprocess.DEVNULL, **kw)
    if r.returncode:
        raise RuntimeError(f"rc={r.returncode} {str(cmd)[:90]}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _ate_zerar_o_limite(e: Exception) -> float:
    """O GitHub aceita 60 consultas sem senha por hora e por endereço, e diz no cabeçalho quando zera (28/12/2026: a
    casa toda divide o mesmo endereço, e a rotina falhou por isso)."""
    cab = getattr(e, "headers", None) or {}
    if getattr(e, "code", 0) not in (403, 429) or cab.get("X-RateLimit-Remaining") != "0":
        return 0
    return min(max(float(cab.get("X-RateLimit-Reset") or 0) - time.time(), 0) + 5, 3700)


def baixar(url: str, dados: dict | None = None):
    ultimo: Exception | None = None
    for espera in (0, 5, 20):
        time.sleep(espera)
        try:
            req = urllib.request.Request(url, data=json.dumps(dados).encode() if dados else None,
                                         headers={"User-Agent": "curl/8", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 — só https das origens do YAML
                return json.loads(r.read().decode())
        except (OSError, ValueError) as e:
            ultimo = e
            if falta := _ate_zerar_o_limite(e):
                time.sleep(falta)
    raise RuntimeError(f"{url}: {ultimo}")


def pasta(texto: str) -> Path:
    return Path(texto).expanduser()


def quando(iso: str) -> datetime:
    d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _versao(v: str) -> Version | None:
    try:
        return Version(v)
    except InvalidVersion:
        return None


# ───────────── o que há de publicado ─────────────
def publicadas(origem: str) -> dict[str, datetime]:
    """Versões ESTÁVEIS da origem oficial e a data de cada uma."""
    tipo, nome = origem.split(":", 1)
    if tipo == "pypi":
        rel = baixar(f"https://pypi.org/pypi/{nome}/json")["releases"]
        pares = [(v, max(f["upload_time_iso_8601"] for f in fs)) for v, fs in rel.items()
                 if fs and not all(f.get("yanked") for f in fs)]
    elif tipo == "npm":
        d = baixar(f"https://registry.npmjs.org/{quote(nome, safe='@')}")
        teto = Version(d["dist-tags"]["latest"])
        pares = [(v, d["time"][v]) for v, meta in d["versions"].items()
                 if not meta.get("deprecated") and (x := _versao(v)) and x <= teto]
    elif tipo == "github":
        pares = [(r["tag_name"], r["published_at"]) for r in baixar(f"https://api.github.com/repos/{nome}/releases?per_page=60")
                 if not r["prerelease"] and not r["draft"]]
    else:
        raise ValueError(f"origem desconhecida: {origem}")
    return {v.lstrip("v"): quando(t) for v, t in pares if (x := _versao(v)) and not x.is_prerelease}


def publicada_em(nome: str, versao: str) -> datetime:
    return max(quando(f["upload_time_iso_8601"]) for f in baixar(f"https://pypi.org/pypi/{nome}/{versao}/json")["urls"])


def escolher(atual: str, versoes: dict[str, datetime], agora: datetime, dias: int) -> dict:
    """Puro: a mais nova publicada, a mais nova com idade suficiente e o que fazer."""
    if not versoes:
        raise ValueError("a origem não devolveu nenhuma versão estável")
    ordem = sorted(versoes, key=Version)
    maduras = [v for v in ordem if agora - versoes[v] >= timedelta(days=dias)]
    r = {"ultima": ordem[-1], "alvo": maduras[-1] if maduras else None}
    a = Version(atual)
    if Version(ordem[-1]) <= a:
        return r | {"estado": "em_dia"}
    if not maduras or Version(maduras[-1]) <= a:
        return r | {"estado": "nova_demais"}
    if Version(maduras[-1]).major != a.major:
        return r | {"estado": "avisa", "nota": "mudou o primeiro número da versão: ler as notas antes"}
    return r | {"estado": "atualizar"}


# ───────────── uma instalação ─────────────
class Instalacao:
    """Programa instalado numa pasta (ou arquivo). A volta é a cópia guardada antes: não depende da internet."""

    def __init__(self, item: dict, agora: datetime, dias: int):
        self.i, self.agora, self.dias = item, agora, dias
        self.ate = (agora - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.pacote = item["origem"].split(":", 1)[1]
        self.guardado = GUARDA / item["nome"]
        self.prefixo = pasta(item.get("prefixo", "~/.npm-global"))

    def caminhos(self) -> list[Path]:
        base = {"uv-tool": CASA / ".local/share/uv/tools" / self.pacote,
                "pipx": CASA / ".local/share/pipx/venvs" / self.pacote,
                "npm": self.prefixo / "lib/node_modules" / self.pacote}.get(self.i["como"])
        return [base or pasta(self.i["caminho"]), *([pasta(self.i["skill"]["instalada"])] if "skill" in self.i else [])]

    def atual(self) -> str:
        alvo = self.caminhos()[0]
        if self.i["como"] == "npm":
            return json.loads((alvo / "package.json").read_text(encoding="utf-8"))["version"]
        if self.i["como"] == "binario":
            m = re.search(r"\d+\.\d+(\.\d+)?", rodar([alvo, "--version"], 60))
            if not m:
                raise RuntimeError(f"{alvo} não diz a versão")
            return m[0]
        return rodar([alvo / "bin/python", "-c", "import sys; from importlib.metadata import version as v; print(v(sys.argv[1]))",
                      self.pacote], 60).strip()

    def situacao(self) -> dict:
        atual = self.atual()
        return {"atual": atual} | escolher(atual, publicadas(self.i["origem"]), self.agora, self.dias)

    def guardar(self) -> None:
        if self.guardado.exists():
            raise RuntimeError(f"{self.guardado} tem a cópia de uma troca que não terminou: conferir antes de mexer de novo")
        self.guardado.mkdir(parents=True)
        atalhos = {}
        try:
            for n, p in enumerate(self.caminhos()):
                rodar(["cp", "-a", "--reflink=auto", p, self.guardado / str(n)])
                for b in {CASA / ".local/bin", self.prefixo / "bin"}:
                    atalhos |= {str(x): os.readlink(x) for x in (b.iterdir() if b.is_dir() else ())
                                if x.is_symlink() and x.resolve().is_relative_to(p.resolve())}
            (self.guardado / "atalhos.json").write_text(json.dumps(atalhos), encoding="utf-8")
        except ERROS:
            self.descartar()                   # cópia pela metade (disco cheio): nada foi trocado ainda
            raise

    def voltar(self) -> None:
        for n, p in enumerate(self.caminhos()):
            if p.exists():
                p.rename(self.guardado / f"{n}.reprovado")
            (self.guardado / str(n)).rename(p)
        for x, alvo in json.loads((self.guardado / "atalhos.json").read_text(encoding="utf-8")).items():
            Path(x).unlink(missing_ok=True)
            Path(x).symlink_to(alvo)

    def descartar(self) -> None:
        """Só a cópia que esta rotina criou."""
        if self.guardado.parent == GUARDA and self.guardado.is_dir():
            shutil.rmtree(self.guardado)

    def instalar(self, alvo: str) -> None:
        como, onde = self.i["como"], self.caminhos()[0]
        if como == "uv-tool":
            rodar(["uv", "tool", "upgrade", self.pacote, "--exclude-newer", self.ate])
        elif como == "npm":
            rodar(["npm", "install", "-g", "--prefix", self.prefixo, "--no-audit", "--no-fund", f"--before={self.ate}",
                   f"{self.pacote}@{alvo}"])
        elif como == "binario":
            rodar(self.i["instalar"].format(caminho=onde, versao=alvo))
        else:
            pip = [onde / "bin/python", "-m", "pip"] if como == "pip-venv" else ["pipx", "runpip", self.pacote]
            pedido = f"{self.pacote}{self.i.get('extras', '')}=={alvo}"
            plano = rodar([*pip, "install", "--quiet", "--dry-run", "--report", "-", pedido])
            for x in json.loads(plano[plano.index("{"):])["install"]:      # o pip não filtra por data: confere cada dependência
                m = x["metadata"]
                if self.agora - publicada_em(m["name"], m["version"]) < timedelta(days=self.dias):
                    raise NovaDemais(f"a dependência {m['name']} {m['version']} tem menos de {self.dias} dias")
            rodar([*pip, "install", "--quiet", pedido])


class NpmWindows(Instalacao):
    """npm global do Windows do it-campo, comandado por ssh. A volta reinstala a versão anterior."""

    def _ssh(self, comando: str, timeout: int = 900) -> str:
        return rodar(["ssh", "-o", "BatchMode=yes", "it-campo", comando], timeout)

    def atual(self) -> str:
        return json.loads(self._ssh("npm.cmd ls -g --json --depth=0", 120))["dependencies"][self.pacote]["version"]

    def guardar(self) -> None:
        self.antes = self.atual()

    def instalar(self, alvo: str) -> None:
        self._ssh(f'npm.cmd install -g --no-audit --no-fund --before={self.ate} "{self.pacote}@{alvo}"')

    def voltar(self) -> None:
        self._ssh(f'npm.cmd install -g --no-audit --no-fund "{self.pacote}@{self.antes}"')

    def descartar(self) -> None:
        """Nada foi copiado."""


class Repositorio(Instalacao):
    """Clone de repositório de terceiro: só avança (fast-forward), só com a árvore limpa, só até o commit já maduro."""

    def _git(self, *a: str) -> str:
        return rodar(["git", "-C", pasta(self.i["caminho"]), *a], 600).strip()

    def atual(self) -> str:
        return self._git("rev-parse", "HEAD")[:12]

    def situacao(self) -> dict:
        r = {"atual": self.atual()}
        sujo = self._git("status", "--porcelain")
        self._git("fetch", "-q", "origin")
        topo = self.i.get("ramo") or "@{u}"
        alvo = self._git("rev-list", "-1", f"--before={self.ate}", topo)[:12]
        r |= {"ultima": self._git("rev-parse", topo)[:12], "alvo": alvo or None}
        faltam = int(self._git("rev-list", "--count", f"HEAD..{topo}"))
        if not faltam:
            return r | {"estado": "em_dia"}
        r["nota"] = f"{faltam} commits atrás"
        if sujo:
            return r | {"estado": "avisa", "nota": f"{r['nota']}; mudança local em {len(sujo.splitlines())} arquivo(s): não toco"}
        if int(self._git("rev-list", "--count", f"{topo}..HEAD")):
            return r | {"estado": "avisa", "nota": f"{r['nota']}; tem commit fora da origem: mesclar à mão"}
        if not alvo or not int(self._git("rev-list", "--count", f"HEAD..{alvo}")):
            return r | {"estado": "nova_demais"}
        return r | {"estado": "atualizar"}

    def guardar(self) -> None:
        self.antes = self._git("rev-parse", "HEAD")

    def instalar(self, alvo: str) -> None:
        self._git("merge", "-q", "--ff-only", alvo)

    def voltar(self) -> None:
        self._git("reset", "-q", "--keep", self.antes)      # --keep: recusa se apareceu mudança local no meio

    def descartar(self) -> None:
        """A volta é o próprio histórico do git."""


class Plugin(Instalacao):
    """Plugin do Claude Code. A volta devolve o registro do plugin para a pasta da versão anterior, que fica no cache."""

    def _registro(self) -> dict:
        return json.loads((CASA / ".claude/plugins/installed_plugins.json").read_text(encoding="utf-8"))

    def atual(self) -> str:
        return self._registro()["plugins"][self.pacote][0]["gitCommitSha"][:12]

    def situacao(self) -> dict:
        nome, loja = self.pacote.split("@")
        registro = json.loads((CASA / ".claude/plugins/known_marketplaces.json").read_text(encoding="utf-8"))[loja]
        atual, fonte = self.atual(), registro["source"]
        if fonte["source"] == "directory":          # a pasta local é um item `git` próprio, já conferido
            sha, data = rodar(["git", "-C", fonte["path"], "log", "-1", "--format=%H %cI"], 60).split()
        else:
            indice = Path(registro["installLocation"]) / ".claude-plugin" / "marketplace.json"
            src = next(p for p in json.loads(indice.read_text(encoding="utf-8"))["plugins"] if p["name"] == nome)["source"]
            repo, ref = fonte["repo"], "HEAD"
            if isinstance(src, dict):
                repo = src.get("repo") or re.sub(r"^https://github\.com/|\.git$", "", src["url"])
                ref = src.get("sha") or src.get("ref") or "HEAD"
            c = baixar(f"https://api.github.com/repos/{repo}/commits/{ref}")
            sha, data = c["sha"], c["commit"]["committer"]["date"]
        r = {"atual": atual, "ultima": sha[:12], "alvo": sha[:12]}
        if sha.startswith(atual):
            return r | {"estado": "em_dia"}
        madura = self.agora - quando(data) >= timedelta(days=self.dias)
        return r | {"estado": "atualizar" if madura else "nova_demais"}

    def guardar(self) -> None:
        self.antes = self._registro()["plugins"][self.pacote]

    def instalar(self, alvo: str) -> None:
        rodar(["claude", "plugin", "marketplace", "update", self.pacote.split("@")[1]], 600)
        rodar(["claude", "plugin", "update", self.pacote], 600)
        if self.atual() not in (alvo, self.antes[0]["gitCommitSha"][:12]):
            raise RuntimeError("entrou um commit diferente do que foi conferido")

    def voltar(self) -> None:
        if not Path(self.antes[0]["installPath"]).is_dir():
            raise RuntimeError("a versão anterior do plugin não está mais no cache")
        d = self._registro()
        d["plugins"][self.pacote] = self.antes
        arq = CASA / ".claude/plugins/installed_plugins.json"
        tmp = arq.with_name(arq.name + ".jfn")
        tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
        tmp.replace(arq)

    def descartar(self) -> None:
        """Quem limpa o cache de plugins é o Claude Code."""


CLASSES = {"npm-windows": NpmWindows, "git": Repositorio, "plugin": Plugin}


# ───────────── teste de fumaça ─────────────
def fumaca_mcp(comando: str, espera: int = 120) -> None:
    """Sobe o servidor MCP, se apresenta e exige a lista de ferramentas."""
    p = subprocess.Popen(["bash", "-c", "exec " + comando], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env=AMBIENTE, cwd=tempfile.gettempdir(), start_new_session=True)
    try:
        def enviar(**m):
            p.stdin.write((json.dumps({"jsonrpc": "2.0", **m}) + "\n").encode())
            p.stdin.flush()
        enviar(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {},
                                                  "clientInfo": {"name": "fumaca", "version": "1"}})
        fim, resto = time.monotonic() + espera, b""
        while time.monotonic() < fim:
            if not select.select([p.stdout], [], [], 1)[0]:
                continue
            pedaco = os.read(p.stdout.fileno(), 1 << 16)
            if not pedaco:
                raise RuntimeError("o servidor MCP fechou sem responder")
            *linhas, resto = (resto + pedaco).split(b"\n")
            for ln in linhas:
                try:
                    d = json.loads(ln)
                except ValueError:                  # linha de log no meio do protocolo
                    continue
                if isinstance(d, dict) and d.get("id") == 1:
                    enviar(method="notifications/initialized")
                    enviar(id=2, method="tools/list")
                elif isinstance(d, dict) and d.get("id") == 2:
                    if not d.get("result", {}).get("tools"):
                        raise RuntimeError("o servidor MCP respondeu sem ferramentas")
                    return
        raise RuntimeError(f"o servidor MCP não listou ferramentas em {espera} s")
    finally:
        with contextlib.suppress(ProcessLookupError):       # só o grupo que este teste criou
            os.killpg(p.pid, 15)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(10)


def testar(item: dict) -> str | None:
    """None = passou; texto = por que não passou."""
    f = item["fumaca"]
    try:
        if f.startswith("mcp: "):
            fumaca_mcp(f[5:])
        else:
            with tempfile.TemporaryDirectory() as d:
                rodar(f, 300, cwd=d)
    except ERROS as e:
        return f"{type(e).__name__}: {str(e)[:300]}"
    return None


# ───────────── skill que acompanha o programa (com ajuste nosso) ─────────────
def gerar_skill(item: dict, destino: Path) -> Path:
    destino.mkdir(parents=True)
    rodar(f"HOME={destino} {item['skill']['gerar']}", 120, cwd=destino)
    return destino / item["skill"]["pasta"]


def mesclar_skill(base: Path, nova: Path, nossa: Path) -> str:
    """Três vias, arquivo a arquivo; com conflito, nada é gravado."""
    gravar: dict[Path, bytes] = {}
    for f in (x for x in nova.rglob("*") if x.is_file()):
        rel = f.relative_to(nova)
        b, n, o = base / rel, f.read_bytes(), nossa / rel
        if not o.exists() or (b.exists() and o.read_bytes() == b.read_bytes()):
            gravar[o] = n
        elif not b.exists() or b.read_bytes() != n:
            r = subprocess.run(["git", "merge-file", "-p", str(o), str(b if b.exists() else os.devnull), str(f)],
                               capture_output=True)
            if r.returncode:
                return f"skill não acompanhou: o nosso ajuste em {rel} conflita com a versão nova"
            gravar[o] = r.stdout
    for o, conteudo in gravar.items():
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_bytes(conteudo)
    return "skill mesclada, com o nosso ajuste"


# ───────────── o laço ─────────────
def falhas_conhecidas(item: dict, versao: str) -> list[str]:
    """Falhas públicas da versão instalada, na base aberta OSV (só vão o nome do pacote e a versão)."""
    tipo, nome = item["origem"].split(":", 1)
    if tipo not in ("pypi", "npm"):
        return []
    r = baixar("https://api.osv.dev/v1/query",
               {"package": {"name": nome, "ecosystem": {"pypi": "PyPI", "npm": "npm"}[tipo]}, "version": versao})
    return [v["id"] for v in r.get("vulns", [])]


def trocar(inst: Instalacao, item: dict, alvo: str, forcar_falha: bool = False) -> dict:
    """Testa → guarda → instala → testa → (volta). Programa quebrado nunca fica sem aviso."""
    if motivo := testar(item):
        return {"estado": "ja_quebrado", "nota": f"o teste já falhava antes de mexer: {motivo}"}
    antes, nota = inst.atual(), ""
    inst.guardar()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            base = gerar_skill(item, Path(tmp) / "antes") if "skill" in item else None
            inst.instalar(alvo)
            durante = inst.atual()
            motivo = f"falha forçada para provar a volta (estava em {durante})" if forcar_falha else testar(item)
            if not motivo and base:
                nota = mesclar_skill(base, gerar_skill(item, Path(tmp) / "depois"), pasta(item["skill"]["instalada"]))
        except NovaDemais as e:
            inst.descartar()
            return {"estado": "nova_demais", "nota": str(e)}
        except ERROS as e:
            motivo = f"{type(e).__name__}: {str(e)[:300]}"
    if not motivo:
        inst.descartar()
        return {"estado": "atualizado" if durante != antes else "em_dia", "depois": durante, **({"nota": nota} if nota else {})}
    try:
        inst.voltar()
        depois = inst.atual()
    except ERROS as e:
        return {"estado": "falhou", "nota": f"{motivo} | e a volta também falhou: {str(e)[:200]}"}
    if ainda := (testar(item) or ("" if depois == antes else f"ficou em {depois}, era {antes}")):
        return {"estado": "falhou", "depois": depois, "nota": f"{motivo} | voltou, mas não ficou como antes: {ainda}"}
    inst.descartar()
    return {"estado": "voltou", "depois": depois, "nota": motivo}


def cuidar(item: dict, agora: datetime, dias: int, aplicar: bool = False, seguranca: bool = False,
           forcar_falha: bool = False) -> dict:
    r = {"nome": item["nome"], "no": item["no"], "politica": item["politica"]}
    try:
        if item["como"] in SO_LEITURA:
            m = re.search(item.get("versao_re", r"\d+\.\d+[\w.]*"), rodar(item["versao_cmd"], 180).strip())
            if not m:
                raise RuntimeError("o comando não disse a versão")
            r |= {"atual": m[0], "estado": "outra_rotina" if item["como"] == "rotina" else item["politica"].replace("so_", "")}
            if item["como"] == "manual" and item["origem"].startswith(("pypi:", "npm:", "github:")):
                r |= escolher(m[0], publicadas(item["origem"]), agora, dias)
        else:
            inst = CLASSES.get(item["como"], Instalacao)(item, agora, dias)
            r |= inst.situacao()
            if ids := falhas_conhecidas(item, r["atual"]):
                r["falhas_publicas"] = ids[:5]
        if item["politica"] != "auto" and r["estado"] == "atualizar":
            r["estado"] = item["politica"].replace("so_", "")
        if r["estado"] in ("avisa", "fixo", "outra_rotina") and item.get("motivo"):
            r["nota"] = "; ".join(x for x in (r.get("nota"), item["motivo"]) if x)
        if r["estado"] == "atualizar" and aplicar and (not seguranca or r.get("falhas_publicas")):
            r |= trocar(inst, item, r["alvo"], forcar_falha)
        if item["politica"] == "auto" and not aplicar:          # o ensaio prova que o teste de cada um funciona
            r["teste"] = testar(item) or "passou"
            if r["teste"] != "passou":
                r |= {"estado": "ja_quebrado", "nota": r["teste"]}
    except ERROS as e:
        r |= {"estado": "erro", "nota": f"{type(e).__name__}: {str(e)[:300]}"}
    return r


def conferir_nosso(repo: dict, no: str) -> dict:
    """Repositório do dono: só compara o commit com o GitHub. Nunca baixa, mescla nem envia."""
    r = {"nome": repo["nome"], "no": no, "politica": "do_dono"}
    git = ["git", "-C", pasta(repo["nos"][no])]
    try:
        aqui = rodar([*git, "rev-parse", "HEAD"], 60).strip()
        la = rodar([*git, "ls-remote", "origin", f"refs/heads/{repo['ramo']}"], 120).split()
        if not la:
            raise RuntimeError(f"o ramo {repo['ramo']} não existe na origem")
        r |= {"atual": aqui[:12], "ultima": la[0][:12]}
        if aqui == la[0]:
            return r | {"estado": "em_dia"}
        try:
            rodar([*git, "merge-base", "--is-ancestor", la[0], "HEAD"], 60)
        except RuntimeError:
            return r | {"estado": "avisa", "nota": "diferente da origem: atrás ou com histórico próprio"}
        return r | {"estado": "avisa", "nota": "à frente da origem: falta enviar"}
    except ERROS as e:
        return r | {"estado": "avisa", "nota": f"não deu para comparar: {str(e)[:200]}"}


def registrar(no: str, linhas: list[dict], aplicar: bool, dados: Path) -> None:
    """Placar do nó e, em `atualizar_programas.log`, a linha «[data] passo rc=N» que o sensor rotinas.passos_com_erro lê."""
    dados.mkdir(exist_ok=True)
    agora = datetime.now()
    tmp = dados / f"programas_{no}.json.tmp"
    tmp.write_text(json.dumps({"em": agora.isoformat(timespec="seconds"), "aplicar": aplicar, "itens": linhas},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(dados / f"programas_{no}.json")
    if aplicar:
        with (dados / "atualizar_programas.log").open("a", encoding="utf-8") as f:
            for x in linhas:
                mudou = f" {x['atual']} -> {x['depois']}" if x.get("depois") else ""
                f.write(f"[{agora:%Y-%m-%d %H:%M}] {x['nome']}@{no} rc={int(x['estado'] in RUINS)} {x['estado']}{mudou}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no", required=True, help="nó(s), separados por vírgula: vm1, vm2, vm3, itcampo, itcampo-win")
    modo = ap.add_mutually_exclusive_group()
    modo.add_argument("--ensaio", action="store_true", help="só mostra (padrão)")
    modo.add_argument("--aplicar", action="store_true", help="faz de verdade")
    ap.add_argument("--seguranca", action="store_true", help="só atualiza o que tem falha pública conhecida")
    ap.add_argument("--so", default="", help="só estes programas, separados por vírgula")
    ap.add_argument("--forcar-falha", default="", help="prova da volta: o teste deste programa falha depois da troca")
    a = ap.parse_args(argv)
    cfg = carregar()
    so = {x for x in a.so.split(",") if x}
    if fora := (so | {a.forcar_falha} - {""}) - {p["nome"] for p in cfg["programas"]}:
        ap.error(f"programa desconhecido: {', '.join(sorted(fora))}")
    if fora := set(a.no.split(",")) - set(cfg["nos"]):
        ap.error(f"nó desconhecido: {', '.join(sorted(fora))}")
    os.nice(15)
    GUARDA.mkdir(parents=True, exist_ok=True)
    trava = (GUARDA / "trava").open("w")
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('atualizar_programas: {"erros": ["já há outra atualização em curso nesta máquina"]}')
        return 1
    todas = []
    for no in a.no.split(","):
        linhas = []
        for item in itens_do_no(cfg, no):
            if not so or item["nome"] in so:
                linhas.append(cuidar(item, datetime.now(timezone.utc), cfg["dias_minimos"], a.aplicar, a.seguranca,
                                     item["nome"] == a.forcar_falha))
                print(json.dumps(linhas[-1], ensure_ascii=False), flush=True)
        if not so:
            for repo in (x for x in cfg["repos_do_dono"] if no in x["nos"]):
                linhas.append(conferir_nosso(repo, no))
                print(json.dumps(linhas[-1], ensure_ascii=False), flush=True)
        if not so:
            registrar(no, linhas, a.aplicar, RAIZ / "data")
        todas += linhas
    conta: dict[str, int] = {}
    for x in todas:
        conta[x["estado"]] = conta.get(x["estado"], 0) + 1
    ruins = [f"{x['nome']}@{x['no']}: {x['estado']}" for x in todas if x["estado"] in RUINS]
    print("atualizar_programas: " + json.dumps({"nos": a.no, "aplicar": a.aplicar, "conta": conta, "erros": ruins,
          "falhas_publicas": {f"{x['nome']}@{x['no']}": x["falhas_publicas"] for x in todas if x.get("falhas_publicas")},
          "mudou": {f"{x['nome']}@{x['no']}": f"{x['atual']}→{x['depois']}" for x in todas if x["estado"] == "atualizado"}},
          ensure_ascii=False))
    return 1 if ruins else 0


if __name__ == "__main__":
    sys.exit(main())
