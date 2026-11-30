# -*- coding: utf-8 -*-
"""Freebuff no estilo `claude -p`: prompt pelo stdin, resposta no stdout (dono 30/11/2026: «da seu jeito de resolver o
freebuff»). O Freebuff 0.2.38 não tem modo não interativo, então isto pilota a interface de terminal numa sessão tmux
própria e troca arquivos numa pasta só dele (o mesmo método de `tools/bancada_freebuff.py`).

Travas (a conta é do dono e os termos punem uso automatizado — em 30/11 02h20 veio o «strike 1» por mensagem repetida):
  · uma chamada por vez (flock) e intervalo mínimo entre pedidos (`JFN_FREEBUFF_INTERVALO`, padrão 120 s);
  · teto por dia (`JFN_FREEBUFF_TETO_DIA`, padrão 40);
  · cada pedido tem texto diferente (nomeia o rótulo e um arquivo novo por chamada);
  · aviso de política na tela ⇒ grava o desligador do dia e sai com código 3 — ninguém religa antes da meia-noite;
  · CPF mascarado antes de sair da máquina (`llm.cruzamento.mascarar`).
Códigos de saída: 0 resposta; 2 sem resposta no prazo; 3 desligado (aviso de política); 4 teto/desligado do dia.

    echo "prompt" | python -m tools.freebuff_p --rotulo "SEI-490001/000203/2026"
    python -m tools.freebuff_p --conferir 5        # no lugar do Opus na fila de conferência
"""
from __future__ import annotations

import argparse
import fcntl
import os
import json
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

LANCADOR = Path.home() / "freebuff-teste" / "node_modules" / "freebuff" / "index.js"
PASTA = Path.home() / "freebuff-teste" / "fila"
ESTADO = Path.home() / ".local" / "state" / "jfn-freebuff"
SESSAO = "jfn-freebuff"                        # a mesma da bancada: nunca duas sessões ao mesmo tempo
AVISO = ("usage policy", "strike", "Scripted or automated")
ABERTURAS = ("Tenho uma tarefa nova", "Próximo item para analisar", "Mais uma leitura, por favor", "Agora outro caso",
             "Preciso da sua análise de mais um item", "Segue mais um pedido")


def _tmux(*a: str) -> str:
    return subprocess.run(["tmux", *a], capture_output=True, text=True).stdout


def _viva() -> bool:
    return subprocess.run(["tmux", "has-session", "-t", SESSAO], capture_output=True).returncode == 0


def _estado() -> dict:
    p = ESTADO / "estado.json"
    hoje = date.today().isoformat()
    try:
        e = json.loads(p.read_text())
    except (OSError, ValueError):
        e = {}
    if e.get("dia") != hoje:
        e = {"dia": hoje, "chamadas": 0, "ultima": e.get("ultima", 0.0), "desligado": None}
    return e


def _gravar(e: dict) -> None:
    (ESTADO / "estado.json").write_text(json.dumps(e, ensure_ascii=False))


def pedido(n: int, rotulo: str, arq: str) -> str:
    sobre = f" ({rotulo})" if rotulo else ""
    return (f"{ABERTURAS[n % len(ABERTURAS)]}{sobre}. O enunciado completo está em {arq}. Cumpra o que ele pede e grave "
            "só a resposta final, no formato pedido, em resposta.txt. Não mexa em outros arquivos nem rode comandos.")


def perguntar(prompt: str, rotulo: str = "", timeout: int = 600, ja_mascarado: bool = False) -> tuple[int, str]:
    """`ja_mascarado`: o nó remoto (VM-3) não tem o JFN — quem chama mascarou antes de mandar."""
    if not ja_mascarado:
        from compliance_agent.llm.cruzamento import mascarar
        prompt = mascarar(prompt)
    ESTADO.mkdir(parents=True, exist_ok=True)
    PASTA.mkdir(parents=True, exist_ok=True)
    intervalo = int(os.environ.get("JFN_FREEBUFF_INTERVALO", "120"))
    teto = int(os.environ.get("JFN_FREEBUFF_TETO_DIA", "40"))
    with open(ESTADO / "trava", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        e = _estado()
        if e["desligado"]:
            return 4, f"freebuff desligado hoje: {e['desligado']}"
        if e["chamadas"] >= teto:
            return 4, f"teto do dia atingido ({teto})"
        espera = e["ultima"] + intervalo - time.time()
        if espera > 0:
            time.sleep(espera)
        if not _viva():
            _tmux("new-session", "-d", "-s", SESSAO, "-x", "200", "-y", "50", f"cd {PASTA} && node {LANCADOR}")
            time.sleep(20)
        n = e["chamadas"]
        arq = f"tarefa_{int(time.time())}.txt"
        for velho in PASTA.glob("tarefa_*.txt"):
            velho.unlink()
        (PASTA / "resposta.txt").unlink(missing_ok=True)
        (PASTA / arq).write_text(prompt, encoding="utf-8")
        _tmux("send-keys", "-t", SESSAO, "/new", "Enter")
        time.sleep(3)
        _tmux("send-keys", "-t", SESSAO, pedido(n, rotulo, arq), "Enter")
        e["chamadas"], e["ultima"] = n + 1, time.time()
        _gravar(e)
        t0, tam, estavel = time.time(), -1, 0
        try:
            while time.time() - t0 < timeout:
                time.sleep(3)
                tela = _tmux("capture-pane", "-t", SESSAO, "-p")
                if any(a in tela for a in AVISO):
                    e["desligado"] = f"aviso de política às {time.strftime('%H:%M')}"
                    _gravar(e)
                    _tmux("kill-session", "-t", SESSAO)
                    return 3, tela[-600:]
                r = PASTA / "resposta.txt"
                if r.exists() and r.stat().st_size > 0:
                    t = r.stat().st_size
                    estavel = estavel + 3 if t == tam else 0
                    tam = t
                    if estavel >= 6:
                        return 0, r.read_text(encoding="utf-8", errors="replace")
            return 2, ""
        finally:
            e["ultima"] = time.time()
            _gravar(e)


MODELO = "freebuff:deepseek-v4.1-flash"


def perguntar_remoto(no: str, prompt: str, rotulo: str = "", timeout: int = 600, rodar=subprocess.run) -> tuple[int, str]:
    """O mesmo `perguntar`, rodando em `no`. CPF mascarado já aqui, antes de sair da VM-1.
    Nó Linux (VM-3, ociosa — dono 30/11: «melhor na vm3»): este arquivo copiado para ~/freebuff-teste/, prompt pelo
    stdin, resposta pelo stdout. it-campo (Windows+WSL): prompt e resposta por arquivo (scp) — o stdout passando por
    ssh → PowerShell → WSL perde acento."""
    import re
    import tempfile
    from compliance_agent.llm.cruzamento import mascarar
    if no != "it-campo":
        try:
            r = rodar(["ssh", "-o", "BatchMode=yes", no, "python3 ~/freebuff-teste/freebuff_p.py --ja-mascarado "
                       f"--rotulo '{re.sub(r'[^\w./-]', '_', rotulo)[:80]}' --timeout {timeout}"],
                      input=mascarar(prompt), capture_output=True, text=True, errors="replace", timeout=timeout + 600)
        except subprocess.TimeoutExpired:
            return 2, f"{no} não respondeu no prazo"
        return (r.returncode if r.returncode in (0, 2, 3, 4) else 2), (r.stdout if r.returncode == 0 else r.stderr)
    tag = f"{os.getpid()}_{int(time.time())}"
    rot = re.sub(r"[^\w./-]", "_", rotulo)[:80]
    with tempfile.TemporaryDirectory() as d:
        q, r = Path(d) / "q.txt", Path(d) / "r.txt"
        q.write_text(mascarar(prompt), encoding="utf-8")
        if rodar(["scp", "-q", "-o", "BatchMode=yes", str(q), f"{no}:fbq_{tag}.txt"], timeout=120).returncode:
            return 2, f"scp para {no} falhou"
        win = "/mnt/c/Users/iterj"
        cmd = (f'wsl -e bash -lc "cd ~/JFN-worker && .venv/bin/python -m tools.freebuff_p --rotulo \'{rot}\' '
               f'--timeout {timeout} < {win}/fbq_{tag}.txt > {win}/fbr_{tag}.txt 2>&1; echo RC=$?; rm -f {win}/fbq_{tag}.txt"')
        try:
            out = rodar(["ssh", "-o", "BatchMode=yes", no, cmd], capture_output=True, text=True, errors="replace",
                        timeout=timeout + 600).stdout
        except subprocess.TimeoutExpired:
            return 2, f"{no} não respondeu no prazo"
        rodar(["scp", "-q", "-o", "BatchMode=yes", f"{no}:fbr_{tag}.txt", str(r)], timeout=120)
        rodar(["ssh", "-o", "BatchMode=yes", no, f"Remove-Item -ErrorAction SilentlyContinue fbr_{tag}.txt"],
              capture_output=True, timeout=60)
        m = re.search(r"RC=(\d+)", out or "")
        texto = r.read_text(encoding="utf-8", errors="replace") if r.exists() else ""
        return (int(m.group(1)) if m else 2), texto


def pensar(tarefa: str, entrada: str, *, sistema: str = "", timeout: float = 600, **_kw):
    """Mesmo contrato de `claude_motor.pensar` para `conferencia_opus.conferir(pensar=...)` (dono 30/11/2026: «o
    freebuff entrará substituindo o opus em tudo»). O conferido fica com `modelo_opus = freebuff:…`: dá para separar e
    reconferir pelo Opus depois. Sem resposta no prazo = falha DO ITEM («passou do prazo»); desligado = para a rodada."""
    from types import SimpleNamespace
    from compliance_agent.llm import claude_motor
    prompt = f"{sistema}\n\n{entrada}" if sistema else entrada
    no = os.environ.get("JFN_FREEBUFF_NO", "")
    rc, texto = perguntar_remoto(no, prompt, tarefa, int(timeout)) if no else perguntar(prompt, tarefa, int(timeout))
    if rc == 0 and texto.strip():
        return SimpleNamespace(texto=texto, modelo=MODELO)
    claude_motor.ultimo_motivo = "freebuff: passou do prazo" if rc == 2 else f"freebuff parado: {texto[:200]}"
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="freebuff_p")
    ap.add_argument("--rotulo", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--ja-mascarado", action="store_true", help="nó remoto sem o JFN: quem chamou já mascarou")
    ap.add_argument("--conferir", type=int, metavar="N", help="o freebuff confere até N itens da fila do Opus")
    a = ap.parse_args(argv)
    if a.conferir:
        from compliance_agent.llm import conferencia_opus
        r = conferencia_opus.conferir(a.conferir, pensar=pensar)
        print(json.dumps([{k: x.get(k) for k in ("tarefa", "item", "antes", "opus", "concorda", "aplicado", "estado")
                           if x.get(k) is not None} for x in r], ensure_ascii=False))
        return 0
    rc, texto = perguntar(sys.stdin.read(), a.rotulo, a.timeout, a.ja_mascarado)
    (sys.stdout if rc == 0 else sys.stderr).write(texto)
    return rc


if __name__ == "__main__":
    sys.exit(main())
