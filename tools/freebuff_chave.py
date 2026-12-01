# -*- coding: utf-8 -*-
"""Chave única do freebuff — dono 1/12: «prepara o sistema pra usar o freebuff ou não, conforme eu queira».

    python -m tools.freebuff_chave ver | ligar | desligar

Liga/desliga TUDO o que usa o freebuff, num comando só, de forma reversível:
  · cron da VM-1: as linhas `#FREEBUFF-SEMANA` (sombra nas contas da VM-1 e da VM-3) e `#FREEBUFF-MEMORIA`
    (renovação diária da memória) ganham/perdem o prefixo `#CHAVE-FREEBUFF ` (o resto da linha fica intacto — uma
    pausa de bancada `#PAUSA-BANCADA` continua valendo por baixo);
  · VM-2: `JFN_FREEBUFF_JUIZ=1|0` no drop-in do `jfn-fluxo@vm2` (o freebuff julga o E11/E12) + reinício do serviço;
  · ao desligar: para as rodadas da sombra e fecha as sessões `jfn-freebuff-*` nas 3 VMs (as contas ficam livres).
NÃO mexe em `JFN_OPUS_FORA_PERICIA` (decisão separada do dono, 30/11: evitar o Opus na perícia e na conferência):
com o freebuff desligado, E11/E12 caem na cascata/contingência — o Opus continua fora.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess

MARCA = "#CHAVE-FREEBUFF "
LINHAS = ("#FREEBUFF-SEMANA", "#FREEBUFF-MEMORIA")
DROPIN = "~/.config/systemd/user/jfn-fluxo@vm2.service.d/freebuff.conf"
NOS_REMOTOS = ("vm3", "vm2")


def cron_com_chave(texto: str, ligado: bool) -> str:
    """O crontab com as linhas do freebuff ligadas (sem a marca) ou desligadas (com a marca). Puro e idempotente."""
    out = []
    for linha in texto.splitlines():
        if any(m in linha for m in LINHAS):
            linha = linha.removeprefix(MARCA) if ligado else (linha if linha.startswith(MARCA) else MARCA + linha)
        out.append(linha)
    return "\n".join(out) + ("\n" if texto.endswith("\n") else "")


def estado_cron(texto: str) -> dict:
    linhas = [li for li in texto.splitlines() if any(m in li for m in LINHAS)]
    return {"linhas": len(linhas), "desligadas_pela_chave": sum(li.startswith(MARCA) for li in linhas),
            "pausadas_por_bancada": sum("#PAUSA-BANCADA" in li for li in linhas),
            "ativas": sum(not li.startswith("#") for li in linhas)}


def _r(cmd: list[str], rodar, entrada: str | None = None, timeout: int = 60):
    return rodar(cmd, input=entrada, capture_output=True, text=True, timeout=timeout)


def ver(rodar=subprocess.run) -> dict:
    cron = _r(["crontab", "-l"], rodar).stdout
    juiz = _r(["ssh", "-o", "BatchMode=yes", "vm2", f"grep -o 'JFN_FREEBUFF_JUIZ=[01]' {DROPIN}"], rodar).stdout.strip()
    return {"cron_vm1": estado_cron(cron), "juiz_vm2": juiz or "?",
            "ligado": estado_cron(cron)["desligadas_pela_chave"] == 0 and juiz == "JFN_FREEBUFF_JUIZ=1"}


def chavear(ligado: bool, rodar=subprocess.run) -> dict:
    cron = _r(["crontab", "-l"], rodar).stdout
    novo = cron_com_chave(cron, ligado)
    ok_cron = novo == cron or _r(["crontab", "-"], rodar, entrada=novo).returncode == 0
    v = "1" if ligado else "0"
    ok_juiz = _r(["ssh", "-o", "BatchMode=yes", "vm2",
                  f"sed -i 's/JFN_FREEBUFF_JUIZ=[01]/JFN_FREEBUFF_JUIZ={v}/' {DROPIN} && systemctl --user daemon-reload "
                  "&& systemctl --user restart jfn-fluxo@vm2 && systemctl --user is-active jfn-fluxo@vm2"],
                 rodar, timeout=120).returncode == 0
    parados = {}
    if not ligado:
        # rodadas da sombra (por PID, casando o comando exato — nunca `pkill -f`, que mata quem procura)
        ps = _r(["ps", "-eo", "pid,args"], rodar).stdout
        pids = [m.group(1) for m in re.finditer(r"^\s*(\d+) \.venv/bin/python -m tools\.freebuff_p --sombra", ps, re.M)]
        if pids:
            _r(["kill", *pids], rodar)
        parados["sombra_vm1"] = len(pids)
        fechar = "tmux ls -F '#S' 2>/dev/null | grep '^jfn-freebuff' | xargs -r -n1 tmux kill-session -t"
        parados["sessoes"] = {"vm1": _r(["bash", "-c", fechar], rodar).returncode == 0,
                              **{n: _r(["ssh", "-o", "BatchMode=yes", n, fechar], rodar).returncode == 0
                                 for n in NOS_REMOTOS}}
    return {"ligado": ligado, "cron_ok": ok_cron, "juiz_vm2_ok": ok_juiz, **parados}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("acao", choices=("ver", "ligar", "desligar"))
    a = ap.parse_args(argv)
    r = ver() if a.acao == "ver" else chavear(a.acao == "ligar")
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if a.acao == "ver" or (r["cron_ok"] and r["juiz_vm2_ok"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
