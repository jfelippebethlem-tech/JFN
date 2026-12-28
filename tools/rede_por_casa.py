# -*- coding: utf-8 -*-
"""O limite de rede do motor acompanha a casa onde o it-campo está (28/12/2026).

Na Nárnia o Wi-Fi satura em ~22 Mb/s de envio e derruba TVs e Falcon. Na Felippe (fibra da Vivo) o dono liberou: «aqui na felippe
pode usar 100% da rede»; medido 99 Mb/s de envio com 34 ms de resposta (22 ms com a rede contida). O notebook muda de casa sem aviso, e as duas usam 192.168.68.x: quem diz a casa é o
endereço físico do roteador. Casa desconhecida = o limite mais baixo.

    python -m tools.rede_por_casa [--aplicar]
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

ESTADO = Path(__file__).resolve().parents[1] / "data" / "rede_por_casa.json"
ROTEADOR = {"482254": "narnia", "d4d6df": "felippe"}
# casa → ({VM: (recebe, manda) em Mb/s}, teto de envio do Windows, o Linux do it-campo fica sem teto?)
PERFIS = {"narnia": ({"vm1": (2, 2), "vm2-ts": (7, 5), "vm3-ts": (3, 18)}, 13, False),
          "felippe": ({"vm1": (400, 400), "vm2-ts": (400, 400), "vm3-ts": (400, 400)}, 900, True)}
_PS_ROTEADOR = ("$ProgressPreference='SilentlyContinue'; $g=(Get-NetRoute -DestinationPrefix 0.0.0.0/0 | sort RouteMetric | "
                "? NextHop -like '192.168.*' | select -First 1).NextHop; "
                "\"MAC=\" + (Get-NetNeighbor -IPAddress $g -AddressFamily IPv4 | select -First 1).LinkLayerAddress")


def casa_de(mac: str) -> str:
    return ROTEADOR.get(re.sub(r"[^0-9a-f]", "", mac.lower())[:6], "desconhecida")


def _ps(comando: str) -> subprocess.CompletedProcess:
    b = base64.b64encode(comando.encode("utf-16-le")).decode()
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "it-campo",
                           f"powershell -NoProfile -EncodedCommand {b}"], capture_output=True, text=True, errors="replace",
                          timeout=90)


def _vm(maquina: str, recebe: int, manda: int) -> bool:
    c = (f"printf '[Service]\\nEnvironment=JFN_MBIT={recebe} JFN_MBIT_MANDA={manda}\\n' | sudo -n tee "
         "/etc/systemd/system/jfn-rede-entrada.service.d/zz-divisao.conf >/dev/null && sudo -n systemctl daemon-reload && "
         "sudo -n systemctl restart jfn-rede-entrada")
    cmd = ["bash", "-c", c] if maquina == "vm1" else ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", maquina, c]
    return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0


def _linux(solto: bool) -> bool:
    """O teto do WSL volta sozinho quando o WSL reinicia: conferido a cada rodada, e só mexe se estiver diferente."""
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "it-campo",
                        "wsl -d Ubuntu -u root -- tc qdisc show dev eth0"], capture_output=True, text=True, errors="replace",
                       timeout=60)
    if r.returncode:
        return False
    if ("htb" not in r.stdout) == solto:
        return True
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "it-campo",
                           "wsl -d Ubuntu -u root -- /usr/local/sbin/jfn-rede" + (" solta" if solto else "")],
                          capture_output=True, timeout=60).returncode == 0


def aplicar(casa: str) -> list[str]:
    """Devolve o que falhou (vazio = tudo no lugar)."""
    vms, teto, _ = PERFIS.get(casa, PERFIS["narnia"])
    falhas = [m for m, (r, e) in vms.items() if not _vm(m, r, e)]
    r = _ps(f"Set-NetQosPolicy -Name jfn-teto-envio -ThrottleRateActionBitsPerSecond {teto * 1_000_000}; if($?){{'QOS-OK'}}")
    return falhas if "QOS-OK" in (r.stdout or "") else [*falhas, "it-campo"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Limite de rede conforme a casa do it-campo")
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)
    try:
        m = re.search(r"MAC=([0-9A-Fa-f-]{17})", _ps(_PS_ROTEADOR).stdout or "")
    except (OSError, subprocess.SubprocessError):
        m = None
    if not m:                                # desligado ou sem rede: não há o que limitar, e nada muda
        print(json.dumps({"rede_por_casa": "it-campo fora do ar; nada mudou"}, ensure_ascii=False))
        return 0
    casa = casa_de(m[1])
    # os números vão junto: em 28/12/2026 o perfil da mesma casa mudou e a troca não foi aplicada
    agora = {"casa": casa, "perfil": json.loads(json.dumps(PERFIS.get(casa, PERFIS["narnia"])))}
    antes = json.loads(ESTADO.read_text()) if ESTADO.exists() else {}
    falhas: list[str] = []
    if a.aplicar and agora != antes:
        falhas = aplicar(casa)
        if not falhas:                       # com falha, a próxima rodada tenta de novo
            ESTADO.write_text(json.dumps(agora))
    if a.aplicar and not _linux(PERFIS.get(casa, PERFIS["narnia"])[2]):
        falhas = [*falhas, "linux do it-campo"]
    print(json.dumps({"rede_por_casa": casa, "antes": antes.get("casa"), "falhas": falhas}, ensure_ascii=False))
    return 2 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
