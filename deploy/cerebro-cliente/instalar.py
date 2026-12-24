#!/usr/bin/env python3
"""Liga (ou confere) o segundo cérebro no Claude Code desta máquina. Repetir não muda nada; o que é do dono fica como está.

  instalar.py <vm1|vm2|vm3|itcampo>             instala e confere
  instalar.py <maquina> --conferir              só confere; sai 1 se faltar algo
Mexe em: ~/.claude/cerebro/ (gancho e nome da máquina), ~/.claude/settings.json (só os 3 ganchos), ~/.claude.json (só o MCP
jfn-brain) e, onde não existe, ~/.claude/CLAUDE.md. Cópia do arquivo antes de cada gravação."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
URL = "https://jfn-agent-2.tailbbe6c9.ts.net:8443"
EVENTOS = {"UserPromptSubmit": 8, "PreCompact": 5, "SessionEnd": 5}
MCP = {"type": "http", "url": f"{URL}/mcp/"}


def ler(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def gravar(p: Path, d: dict) -> None:
    if p.exists():
        shutil.copy2(p, p.with_name(p.name + ".antes-cerebro-cliente"))
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    if p.exists():
        shutil.copymode(p, tmp)
    else:
        tmp.chmod(0o600)
    tmp.replace(p)


def com_ganchos(cfg: dict, comando: str) -> dict:
    """settings.json com os nossos três ganchos, um de cada; os demais intocados."""
    novo = json.loads(json.dumps(cfg))
    for ev, teto in EVENTOS.items():
        grupos = novo.setdefault("hooks", {}).setdefault(ev, [])
        for g in grupos:
            g["hooks"] = [h for h in g.get("hooks", []) if "cerebro_gancho.py" not in h.get("command", "")]
        grupos[:] = [g for g in grupos if g["hooks"]] + [{"hooks": [{"type": "command", "command": comando, "timeout": teto}]}]
    return novo


def faltas(casa: Path, maquina: str) -> list[str]:
    base, f = casa / ".claude/cerebro", []
    if not (base / "cerebro_gancho.py").exists() or (base / "cerebro_gancho.py").read_bytes() != (AQUI / "cerebro_gancho.py").read_bytes():
        f.append("gancho ausente ou velho")
    if not (base / "maquina").exists() or (base / "maquina").read_text().strip() != maquina:
        f.append("nome da máquina")
    ganchos = ler(casa / ".claude/settings.json").get("hooks", {})
    f += [f"gancho {ev}" for ev in EVENTOS if not any("cerebro_gancho.py" in h.get("command", "") for g in ganchos.get(ev, []) for h in g["hooks"])]
    if (ler(casa / ".claude.json").get("mcpServers") or {}).get("jfn-brain", {}).get("url") != MCP["url"]:
        f.append("MCP jfn-brain")
    if "jfn-brain" not in ((casa / ".claude/CLAUDE.md").read_text(encoding="utf-8") if (casa / ".claude/CLAUDE.md").exists() else ""):
        f.append("CLAUDE.md não aponta para o cérebro")
    return f


def instalar(casa: Path, maquina: str) -> None:
    base = casa / ".claude/cerebro"
    base.mkdir(parents=True, exist_ok=True)
    base.chmod(0o700)
    shutil.copy2(AQUI / "cerebro_gancho.py", base / "cerebro_gancho.py")
    (base / "maquina").write_text(maquina + "\n")
    p = casa / ".claude/settings.json"
    cfg = ler(p)
    novo = com_ganchos(cfg, f"python3 {base / 'cerebro_gancho.py'}")
    if novo != cfg:
        gravar(p, novo)
    p = casa / ".claude.json"
    cfg = ler(p)
    if (cfg.get("mcpServers") or {}).get("jfn-brain", {}).get("url") != MCP["url"]:
        cfg.setdefault("mcpServers", {})["jfn-brain"] = MCP
        gravar(p, cfg)
    p = casa / ".claude/CLAUDE.md"
    if not p.exists() and (AQUI / "CLAUDE.md").exists():
        shutil.copy2(AQUI / "CLAUDE.md", p)


def main() -> int:
    maquina, casa = sys.argv[1], Path.home()
    if maquina not in ("vm1", "vm2", "vm3", "itcampo"):
        print("máquina desconhecida:", maquina)
        return 2
    if "--conferir" not in sys.argv:
        instalar(casa, maquina)
        subprocess.run([sys.executable, str(casa / ".claude/cerebro/cerebro_gancho.py"), "fila"], timeout=300, check=False,
                       stdout=subprocess.DEVNULL)          # o que ficou esperando o cérebro voltar
    f, t0 = faltas(casa, maquina), time.time()
    try:
        with urllib.request.urlopen(f"{URL}/healthz", timeout=10) as r:
            json.load(r)
        rede = f"{(time.time() - t0) * 1000:.0f} ms"
    except (OSError, ValueError) as exc:
        rede = f"FORA ({type(exc).__name__})"
        f.append("cérebro não responde")
    fila = len(list((casa / ".claude/cerebro/fila").glob("*.json")))
    print(json.dumps({"maquina": maquina, "ok": not f, "faltas": f, "rede": rede, "fila": fila}, ensure_ascii=False))
    return 1 if f else 0


if __name__ == "__main__":
    sys.exit(main())
