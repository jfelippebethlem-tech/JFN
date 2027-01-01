#!/usr/bin/env python3
"""Devolve ao Windows o espaço vazio preso no arquivo do Linux do it-campo (ext4.vhdx), sozinho, quando o C: passa do limite.

Dono, 29/12/2026: «Isso tem que ser automatizado tambem. Sempre que alguma maquina atingir um limite de prudencia de storage.»
Nas VMs, zelador e alívio bastam. No it-campo não: o que eles tiram vira buraco dentro do arquivo do Linux, que só encolhe com
o Linux parado. Quem para, compacta (diskpart) e religa é a tarefa `JFN-Compactar` do Windows (cópia do script em
deploy/itcampo/compactar/); este programa decide a hora, dispara e confere o resultado.

    python -m tools.compactar_itcampo [--aplicar]

Sai 0 = compactou, não precisa, cheio sem nada a devolver ou it-campo fora (INDISPONIVEL); 75 = adiado (rotina que lê a
réplica em curso); 1 = não deu resultado."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import re
import subprocess
import time
from pathlib import Path

from tools import itcampo_saude as I

RAIZ = Path(__file__).resolve().parent.parent
LIMITE_C_PCT = 80.0            # o mesmo limite de pressão do zelador
FOLGA_MIN_GB = 60.0            # menos que isto não paga a parada do OCR
FOLGA_MIN_CRITICO_GB = 20.0    # C: a 95% ou mais: 1º/01/2027 caiu de 51 para 28 GB livres em 6 h, com a rotina recusando 54 GB por serem menos de 60
C_QUASE_CHEIO_PCT = 95.0
C_CRITICO_PCT = 90.0           # daqui para cima sai «cheio_sem_folga»; quem avisa é o `itcampo_saude` (disco_c_cheio): repetir não cria espaço
INTERVALO_H = 20.0             # no máximo uma parada por dia
PRAZO_S = 2 * 3600
ESTADO = RAIZ / "data" / "itcampo_compactacao.json"
# rotinas da VM-1 que rodam dentro do Linux do it-campo: com a trava delas na mão, nenhuma começa nem é cortada no meio
TRAVAS = ("padroes", "indeterminados", "dossie_couto")
_MEDIR = r"""
$c=[IO.DriveInfo]::new('C'); $v=Get-ChildItem "$env:LOCALAPPDATA\wsl\*\ext4.vhdx" | Sort-Object Length -Descending | Select-Object -First 1
"medida {0} {1} {2}" -f $c.TotalSize,$c.TotalFreeSpace,$v.Length
"""
_LOG = r"Get-Content C:\JFN-Fluxo\compactar.log -Tail 40 -Encoding UTF8"


def _saida(chamar, *a, **k) -> str:
    """O que o it-campo respondeu; "" quando a conexão estoura o prazo (uma leitura perdida não encerra a espera)."""
    try:
        return chamar(*a, **k).stdout or ""
    except subprocess.TimeoutExpired:
        return ""


def medir() -> dict | None:
    """Tamanhos em GB; None = não mediu (INDISPONÍVEL, nunca «folgado»)."""
    m = re.search(r"medida (\d+) (\d+) (\d+)", _saida(I._ps, _MEDIR, 90))
    u = re.search(r"usado (\d+)", _saida(
        I._ssh, "wsl -d Ubuntu -u iterj -- bash -s", entrada="echo usado $(df -B1 --output=used / | tail -1)\n", prazo=90))
    if not m or not u:
        return None
    total, livre, arquivo = (int(x) / 1e9 for x in m.groups())
    return {"c_pct": round(100 * (total - livre) / total, 1), "c_livre_gb": round(livre, 1), "arquivo_gb": round(arquivo, 1),
            "folga_gb": round(arquivo - int(u[1]) / 1e9, 1)}


def decidir(m: dict, ultima: float, agora: float, sobra_gb: float = 0.0) -> str | None:
    """Motivo para NÃO compactar agora; None = compactar. `sobra_gb`: o que a última compactação não conseguiu devolver (em
    29/12/2026, 187 dos 265 GB): sem descontar, o OCR pararia todo dia para devolver quase nada."""
    if m["c_pct"] < LIMITE_C_PCT:
        return f"C: em {m['c_pct']}% < {LIMITE_C_PCT:.0f}%"
    minimo = FOLGA_MIN_CRITICO_GB if m["c_pct"] >= C_QUASE_CHEIO_PCT else FOLGA_MIN_GB
    if (novo := m["folga_gb"] - sobra_gb) < minimo:
        return f"só {novo:.1f} GB novos a devolver (mínimo {minimo:.0f})"
    if agora - ultima < INTERVALO_H * 3600:
        return f"compactado há menos de {INTERVALO_H:.0f} h"
    return None


@contextlib.contextmanager
def segurar_rotinas(pasta: Path):
    """Pega as travas das rotinas que usam o Linux; entrega False se alguma está rodando."""
    abertas = [(pasta / f"{r}.lock").open("a") for r in TRAVAS]
    try:
        for f in abertas:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield True
    except BlockingIOError:
        yield False
    finally:
        for f in abertas:
            f.close()


def rodada_fechou(log: str, desde: str) -> bool:
    """O log do Windows tem um FIM depois de `desde` (AAAA-MM-DD HH:MM:SS, relógio do it-campo)."""
    return any(d >= desde for d in re.findall(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] FIM", log))


def compactar(dormir=time.sleep) -> bool:
    desde = re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", _saida(I._ps, "Get-Date -Format 'yyyy-MM-dd HH:mm:ss'", 60))
    if not desde or "disparou" not in _saida(I._ps, "schtasks /run /tn JFN-Compactar | Out-Null; if ($LASTEXITCODE -eq 0) {'disparou'}", 60):
        return False
    fim = time.monotonic() + PRAZO_S
    while time.monotonic() < fim:
        dormir(60)
        if rodada_fechou(_saida(I._ps, _LOG, 60), desde[0]):
            dormir(90)                       # o Linux volta em cerca de 30 s
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()

    def sair(rc: int, status: str, **k) -> int:
        print("compactar_itcampo: " + json.dumps({"status": status, **k}, ensure_ascii=False))
        return rc
    antes = medir()
    if antes is None:
        return sair(0, "INDISPONIVEL")          # quem avisa de máquina fora é o `itcampo_saude`; a próxima hora mede de novo
    try:
        estado = json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        estado = {}
    ultima, sobra = float(estado.get("em") or 0), float((estado.get("depois") or {}).get("folga_gb") or 0)
    if motivo := decidir(antes, ultima, time.time(), sobra):
        preso = antes["c_pct"] >= C_CRITICO_PCT
        return sair(0, "cheio_sem_folga" if preso else "nao_precisa", motivo=motivo, **antes)
    if not a.aplicar:
        return sair(0, "simulado", **antes)
    with segurar_rotinas(RAIZ / "data" / "locks") as livre:
        if not livre:
            return sair(75, "adiado", motivo="rotina usando o Linux do it-campo", **antes)
        ESTADO.write_text(json.dumps({"em": time.time(), "antes": antes}), encoding="utf-8")   # vale mesmo se falhar: 1 por dia
        fechou = compactar()
    depois = medir()
    ESTADO.write_text(json.dumps({"em": time.time(), "antes": antes, "depois": depois, "fechou": fechou}), encoding="utf-8")
    if not fechou or depois is None:
        return sair(1, "sem_resultado", antes=antes, depois=depois)
    return sair(0, "compactado", antes=antes, depois=depois, devolvido_gb=round(antes["arquivo_gb"] - depois["arquivo_gb"], 1))


if __name__ == "__main__":
    raise SystemExit(main())
