"""Saúde do it-campo — GPU, memória do WSL, quedas e integridade depois de queda. Uma passada (esteira, E18, */15 na VM-1).

POR QUE (dono, 11/12/2026: «essa queda não pode gerar corrupção sem ser vista ou lembrada»). Em 09/12 21h37 o driver
da NVIDIA registrou TDR («UCodeReset», nvlddmkm 153) SEM recuperação; a GPU ficou travada ~27 h (vLLM do OCR em estado
D, todo `nvidia-smi` pendurado, tela preta, sessão do Windows congelada) e nada avisou: o `tools/itcampo_vigia.py`
media a GPU, mas morreu na parada de 24/11 e nunca foi portado para a esteira. O reinício forçado de 11/12 00h29 só
foi verificado à mão. Aqui as duas coisas viram medida + sensor da automelhoria (`sensor_itcampo`).

Passada:
  1. sonda pelo PowerShell do Windows (NÃO pelo WSL: com o driver preso o `nvidia-smi` do WSL pendura junto):
     boot, queda não limpa (Kernel-Power 41 / EventLog 6008 desde o boot), TDR do nvlddmkm em 24 h e recuperações
     (Display 4101), GPU responde (nvidia-smi com prazo; um nvidia-smi velho ainda vivo = travada, sem abrir outro),
     saúde dos discos físicos e volumes;
  2. boot novo ainda não verificado → verificação de integridade UMA vez por boot: varredura NTFS online
     (Repair-Volume -Scan) dos volumes com letra, erros de ext4 no dmesg do WSL, `PRAGMA quick_check` (só leitura)
     de todo sqlite em /home/iterj e `git fsck` dos repositórios;
  3. grava `data/itcampo_saude.json` (estado) e uma linha em `data/itcampo_saude.jsonl` (histórico).
Falha de ssh = INDISPONÍVEL (ok=False), nunca «saudável». Não reinicia o Windows (reinício é do dono — skill
`itcampo-queda`). Única ação: WSL que não responde em duas passadas seguidas, com o Windows de pé, leva
`wsl --shutdown` (13/12/2026: WSL congelado 8 h segurou a liderança da agenda e ninguém viu).

    .venv/bin/python -m tools.itcampo_saude              # passada
    .venv/bin/python -m tools.itcampo_saude --integridade # força a verificação de integridade agora
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

J = Path(os.environ.get("JFN_DIR", "/home/ubuntu/JFN"))
ESTADO = J / "data" / "itcampo_saude.json"
HIST = J / "data" / "itcampo_saude.jsonl"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "it-campo"]
C_LIVRE_MIN_GB = 40            # o ext4.vhdx do WSL mora no C: e cresce dezenas de GB por dia de captura
RAM_WIN_MIN_GB = 1.0           # 22/12/2026: com 0,8 GB livres o systemctl estourava 15 s e o supervisor caía
PAGINACAO_MAX_GB = 24          # o pagefile mora no C:; chegou a 35 GB com o WSL em 25 GB
ESTADO_VELHO_S = 3600          # sem passada há 1 h = sensor cego (o job roda a cada 15 min)

_SONDA_WIN = r"""
$ErrorActionPreference = "SilentlyContinue"
$os = Get-CimInstance Win32_OperatingSystem; $b = $os.LastBootUpTime; $h24 = (Get-Date).AddHours(-24)
$o = [ordered]@{ boot = $b.ToString("yyyy-MM-dd HH:mm:ss"); pausa = (Test-Path C:\JFN-Fluxo\PAUSA) }
$o.ram_livre_gb = [math]::Round($os.FreePhysicalMemory/1MB, 1)
$o.paginacao_gb = [math]::Round((Get-CimInstance Win32_PageFileUsage | Measure-Object AllocatedBaseSize -Sum).Sum/1024, 1)
$o.queda_nao_limpa = [bool](Get-WinEvent -FilterHashtable @{LogName="System"; Id=41,6008; StartTime=$b} -MaxEvents 1)
$o.tdr_24h = @(Get-WinEvent -FilterHashtable @{LogName="System"; ProviderName="nvlddmkm"; StartTime=$h24} | Where-Object { $_.Level -le 2 }).Count
$o.tdr_recuperou_24h = @(Get-WinEvent -FilterHashtable @{LogName="System"; Id=4101; StartTime=$h24}).Count
$velho = @(Get-Process nvidia-smi | Where-Object { $_.StartTime -lt (Get-Date).AddMinutes(-5) }).Count
$o.nvsmi_presos = $velho
if ($velho -gt 0) { $o.gpu_responde = $false } else {
  $f = Join-Path $env:TEMP "jfn_nvsmi.txt"
  $p = Start-Process nvidia-smi -ArgumentList "--query-gpu=name,driver_version,utilization.gpu,temperature.gpu","--format=csv,noheader,nounits" -NoNewWindow -PassThru -RedirectStandardOutput $f
  $o.gpu_responde = $p.WaitForExit(20000)
  if ($o.gpu_responde) { $o.gpu = (Get-Content $f -Raw).Trim() } }
$o.discos = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{ nome = $_.FriendlyName; saude = [string]$_.HealthStatus } })
$o.volumes = @(Get-Volume | Where-Object DriveLetter | ForEach-Object { [ordered]@{ letra = [string]$_.DriveLetter; rotulo = $_.FileSystemLabel; saude = [string]$_.HealthStatus; livre_gb = [math]::Round($_.SizeRemaining/1GB, 1) } })
$o | ConvertTo-Json -Depth 4 -Compress
"""

_NTFS_WIN = r"""
Get-Volume | Where-Object { $_.DriveLetter -and $_.FileSystem -eq "NTFS" } | ForEach-Object {
  "ntfs|" + $_.DriveLetter + "|" + (Repair-Volume -DriveLetter $_.DriveLetter -Scan) }
"""

_INTEGRIDADE_WSL = r"""
echo "ext4|$(dmesg 2>/dev/null | grep -ciE 'EXT4-fs (error|critical)|I/O error')"
confere() { while read -r db; do
  r=$(timeout 1500 python3 -c "import sqlite3,sys;c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True);print(c.execute('pragma quick_check').fetchone()[0])" "$db" 2>&1 | tail -1 | tr '|\n' '  ')
  [ -e "$db" ] || continue      # 29/12/2026: 120 «falhas» eram cópias temporárias que o dono apagou durante a passada
  case "$r" in *"database is locked"*) continue;; esac      # em uso (perfil do navegador), não estragado
  echo "db|$db|$r"
done; }
find /home/iterj -xdev -maxdepth 4 \( -name '*.db' -o -name '*.sqlite' \) -size +1k -not -path '*/.pki/*' 2>/dev/null | confere
for g in /home/iterj/*/.git; do
  d=${g%/.git}; m=$(git -C "$d" fsck --no-dangling 2>&1 | grep -E '^(error|fatal|missing|broken)' | head -3 | tr '|\n' '  ')
  echo "git|$d|${m:-ok}"
done
"""


def _ssh(cmd: list[str] | str, entrada: str | None = None, prazo: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([*SSH, *([cmd] if isinstance(cmd, str) else cmd)], input=entrada, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=prazo)


def _ps(script: str, prazo: int) -> subprocess.CompletedProcess:
    """PowerShell do Windows com o script inteiro em -EncodedCommand (pela entrada padrão ele roda linha a linha e
    quebra bloco de várias linhas — 1ª passada real, 11/12)."""
    script = "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + script
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    return _ssh(f"powershell -NoProfile -NonInteractive -EncodedCommand {enc}", prazo=prazo)


def sondar() -> dict:
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        r = _ps(_SONDA_WIN, prazo=150)
        d = json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
        return {"t": agora, "ok": False, "erro": type(e).__name__}
    if d.get("pausa"):                       # alguém está trabalhando no Linux: nem chamar o wsl, que o acordaria
        return {"t": agora, "ok": True, **d, "gpu_wsl": "nao_medido", "memoria_wsl": None}
    return {"t": agora, "ok": True, **d, "gpu_wsl": sondar_gpu_wsl(), "memoria_wsl": sondar_memoria_wsl()}


def sondar_gpu_wsl() -> str:
    """A GPU vista DE DENTRO do WSL, onde o OCR roda: "ok" | "falha" | "sem_resposta" | "nao_medido". "sem_resposta" é
    o WSL que não devolveu nada no prazo com o Windows respondendo (o nvidia-smi lá dentro tem prazo próprio de 20 s,
    então GPU presa dá "falha", não estouro). 11/12/2026: depois da troca do driver
    no Windows o nvidia-smi do Windows respondia, mas no WSL «Failed to initialize NVML» e o PP-OCRv6 (com /saude
    «pronto») devolvia CUDA 999 em toda página — só `wsl --shutdown` recarrega as bibliotecas do driver."""
    try:
        r = _ssh("wsl -d Ubuntu -u iterj -- bash -s", entrada="timeout 20 nvidia-smi -L >/dev/null 2>&1 && echo ok || echo falha\n",
                 prazo=60)
        linhas = [x.strip() for x in r.stdout.replace("\x00", "").splitlines() if x.strip()]
        return linhas[-1] if linhas and linhas[-1] in ("ok", "falha") else "nao_medido"
    except subprocess.TimeoutExpired:
        return "sem_resposta"
    except OSError:
        return "nao_medido"


# 22/12/2026: 42 «page allocation failure» em 80 min derrubaram claude.exe, ssh e rclone, e 7 abas do SEI deixadas por job
# morto prendiam 7 GB; nada avisou. Mede os dois e, havendo falha, compacta a memória na hora (não mata nada).
_MEMORIA_WSL = r"""
f=$(journalctl -k --no-pager --since '-60 min' 2>/dev/null | grep -c 'page allocation failure')
[ "$f" -gt 0 ] && echo 1 > /proc/sys/vm/compact_memory
o=0; for k in 1 2 3 4 5 6 7 8; do t=/home/iterj/.cache/jfn-sei-fixo/vaga$k.lock; [ -e $t ] && flock -n $t true &&
  o=$((o + $(curl -s -m 3 http://127.0.0.1:950$k/json/list | grep -c '"url": "https://sei.rj.gov.br'))); done
p=$(sed -n 's/^full .*avg300=\([0-9.]*\).*/\1/p' /proc/pressure/memory)
d=$(sed -n 's/^full .*avg300=\([0-9.]*\).*/\1/p' /proc/pressure/io)
c=""; for g in $(find /sys/fs/cgroup/user.slice -maxdepth 5 -type d -name 'jfn-*.service'); do m=$(cat $g/memory.max); [ "$m" = max ] && continue
  a=$(awk '$1=="anon"{print $2}' $g/memory.stat); [ $((a * 100 / m)) -ge 92 ] && c="$c $(basename $g .service)"; done
echo "{\"falhas_1h\": $f, \"abas_orfas\": $o, \"pressao\": ${p:-0}, \"reserva_kb\": $(cat /proc/sys/vm/min_free_kbytes), \"espera_disco\": ${d:-0}, \"no_teto\": \"${c# }\"}"
"""
MEMORIA_FALHAS_MAX, MEMORIA_PRESSAO_MAX, ABAS_ORFAS_MAX, RESERVA_MIN_KB = 2, 10.0, 3, 786432
ESPERA_DISCO_MAX = 40.0        # % dos últimos 5 min com TODAS as tarefas paradas à espera do disco


def sondar_memoria_wsl() -> dict | None:
    """Memória contígua, pressão e abas órfãs dentro do WSL (root: só ele lê o núcleo). None = não medido."""
    try:
        r = _ssh("wsl -d Ubuntu -u root -- bash -s", entrada=_MEMORIA_WSL, prazo=90)
        return json.loads(r.stdout.replace("\x00", "").strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


WSL_MUDO_PASSADAS = 2         # passadas seguidas (15 min cada) sem resposta do WSL antes de agir: uma só pode ser carga
WSL_REMEDIO_INTERVALO_S = 7200


def deve_religar_wsl(mudo: int, ultimo: str | None, agora: float) -> bool:
    """Puro: religa na 2ª passada muda seguida, e no máximo uma vez a cada 2 h (remédio que não cura não vira laço)."""
    if mudo < WSL_MUDO_PASSADAS:
        return False
    return not ultimo or agora - datetime.strptime(ultimo, "%Y-%m-%d %H:%M:%S").timestamp() >= WSL_REMEDIO_INTERVALO_S


def religar_wsl() -> None:
    """`wsl --shutdown`: com o WSL congelado o comando pendura no ssh mas faz efeito; o JFN-Fluxo-Boot religa o
    supervisor. O efeito se confere na passada seguinte (gpu_wsl volta a responder), não pelo retorno daqui."""
    try:
        _ssh("wsl --shutdown", prazo=240)
    except (OSError, subprocess.TimeoutExpired) as e:  # esperado com o WSL congelado: o comando pendura e faz efeito
        print(f"[itcampo_saude] wsl --shutdown sem retorno ({type(e).__name__}); efeito conferido na próxima passada",
              file=sys.stderr)


def ler_integridade(saida: str) -> dict:
    """Linhas `tipo|alvo|resultado` (NTFS e WSL) → {verificados, falhas[]}. Puro (testável)."""
    falhas, n = [], 0
    for ln in saida.splitlines():
        partes = ln.strip().split("|")
        if len(partes) == 2 and partes[0] == "ext4":
            n += 1
            if partes[1].strip() not in ("", "0"):
                falhas.append(f"ext4 do WSL: {partes[1].strip()} erro(s) no dmesg")
            continue
        if len(partes) != 3:
            continue
        tipo, alvo, res = (p.strip() for p in partes)
        n += 1
        bom = {"ntfs": res in ("NoErrorsFound", "Fixed"), "db": res == "ok", "git": res == "ok"}.get(tipo, True)
        if not bom:
            falhas.append(f"{tipo} {alvo}: {res or 'sem resposta'}"[:200])
    return {"verificados": n, "falhas": falhas}


def verificar_integridade() -> dict:
    t0 = time.time()
    saida = []
    try:
        saida.append(_ps(_NTFS_WIN, prazo=3600).stdout)
        saida.append(_ssh("wsl -d Ubuntu -u iterj -- bash -s", _INTEGRIDADE_WSL, prazo=7200).stdout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"t": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "ok": False, "erro": type(e).__name__}
    r = ler_integridade("\n".join(saida))
    return {"t": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "ok": r["verificados"] > 0, "seg": round(time.time() - t0),
            **r}


def script_reconferir(caminhos: list[str]) -> str:
    """A mesma conferência da passada, só nos bancos que falharam; a última linha prova que o script rodou inteiro."""
    funcao = _INTEGRIDADE_WSL[_INTEGRIDADE_WSL.index("confere() {"):_INTEGRIDADE_WSL.index("done; }") + len("done; }")]
    return f"{funcao}\nconfere <<'JFN_FIM'\n" + "\n".join(caminhos) + "\nJFN_FIM\necho 'reconferido|fim'\n"


def falhas_que_seguem(falhas: list[str], saida: str) -> list[str] | None:
    """Falhas depois de reconferir: banco que sumiu, voltou a ler ou está só em uso sai. None = não mediu. Puro."""
    if "reconferido|fim" not in saida:
        return None
    return [f for f in falhas if not f.startswith("db ")] + ler_integridade(saida)["falhas"]


def reconferir(falhas: list[str]) -> list[str] | None:
    """Sem isto a falha ficava até o próximo boot (29/12/2026: 114 itens de arquivos temporários já apagados)."""
    caminhos = [f[3:].split(": ", 1)[0] for f in falhas if f.startswith("db ")]
    if not caminhos:
        return None
    try:
        saida = _ssh("wsl -d Ubuntu -u iterj -- bash -s", script_reconferir(caminhos), prazo=1800).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"[itcampo_saude] reconferência sem resposta ({type(e).__name__})", file=sys.stderr)
        return None
    return falhas_que_seguem(falhas, saida)


TENTATIVAS_MAX = 3            # verificação que não mediu tenta de novo nas passadas seguintes, até 3 por boot


def precisa_verificar(integ: dict | None, boot: str | None, forcar: bool = False) -> bool:
    """Boot novo → sim; mesmo boot que não mediu → de novo até TENTATIVAS_MAX (depois vira item «cega» para gente,
    nunca laço eterno); mesmo boot medido → não. Puro (testável)."""
    if forcar or not integ or integ.get("boot") != boot:
        return True
    return not integ.get("ok") and integ.get("tentativas", 1) < TENTATIVAS_MAX


def avaliar(est: dict | None, agora: float | None = None) -> list[dict]:
    """Estado → problemas `{chave, titulo, acao_humana}` para o sensor da automelhoria. Puro (testável)."""
    agora = agora or time.time()
    if not est:
        return [{"chave": "sensor", "titulo": "it-campo sem medida de saúde (data/itcampo_saude.json ausente)",
                 "acao_humana": "ver o job itcampo_saude da esteira (E18, VM-1)"}]
    idade = agora - datetime.strptime(est["t"], "%Y-%m-%d %H:%M:%S").timestamp()
    if idade > ESTADO_VELHO_S:
        return [{"chave": "sensor", "titulo": f"saúde do it-campo sem medida há {idade / 3600:.1f} h",
                 "acao_humana": "ver o job itcampo_saude da esteira (E18, VM-1)"}]
    if not est.get("ok"):
        return [{"chave": "inacessivel", "titulo": f"it-campo inacessível pelo ssh ({est.get('erro')})",
                 "acao_humana": "máquina desligada, sem rede ou travada — skill itcampo-queda"}]
    out = []
    if not est.get("gpu_responde"):
        out.append({"chave": "gpu", "titulo": "GPU do it-campo não responde (nvidia-smi pendurado"
                    + (f", {est.get('nvsmi_presos')} preso(s)" if est.get("nvsmi_presos") else "") + ")",
                    "acao_humana": "driver da NVIDIA travado: reiniciar o it-campo (skill itcampo-queda); "
                                   "se o reinício pendurar, desligamento forçado pelo dono"})
    if est.get("gpu_responde") and est.get("gpu_wsl") == "falha":
        out.append({"chave": "gpu_wsl", "titulo": "GPU responde no Windows mas some dentro do WSL (NVML falha) — o OCR "
                    "da GPU devolve erro de CUDA em toda página",
                    "acao_humana": "`wsl --shutdown` no it-campo (o JFN-Fluxo-Boot religa supervisor e OCR em ~30 s); "
                                   "causa típica: driver NVIDIA trocado com o WSL rodando"})
    if est.get("gpu_wsl") == "sem_resposta":
        out.append({"chave": "wsl", "titulo": f"WSL do it-campo sem resposta há {est.get('wsl_mudo') or 1} passada(s) com "
                    "o Windows de pé" + (f" — `wsl --shutdown` automático em {est['wsl_remedio']}"
                                         if est.get("wsl_remedio") else ""),
                    "acao_humana": "o job dá `wsl --shutdown` sozinho na 2ª passada; se persistir depois do remédio, "
                                   "conferir o batimento do nó e a tarefa JFN-Fluxo-Boot (skill itcampo-queda)"})
    ram, pag = est.get("ram_livre_gb"), est.get("paginacao_gb")
    if ram is not None and (ram < RAM_WIN_MIN_GB or (pag or 0) > PAGINACAO_MAX_GB):
        out.append({"chave": "memoria_windows", "titulo": f"Windows do it-campo com {ram:.1f} GB de RAM livres e paginação de "
                    f"{pag or 0:.0f} GB no C: — tudo fica lento e o supervisor pode cair",
                    "acao_humana": "conferir `memory` em C:\\Users\\iterj\\.wslconfig (20 GB; o Windows usa ~9 dos 31,4) e quem mais ocupa; "
                                   "a paginação só encolhe reiniciando o Windows"})
    m = est.get("memoria_wsl") or {}
    if m.get("falhas_1h", 0) > MEMORIA_FALHAS_MAX or m.get("pressao", 0) > MEMORIA_PRESSAO_MAX \
            or m.get("reserva_kb", RESERVA_MIN_KB) < RESERVA_MIN_KB:
        out.append({"chave": "memoria_wsl", "titulo": f"WSL do it-campo sem memória contígua: {m['falhas_1h']} falhas em 1 h, "
                    f"pressão {m['pressao']:.0f}%, reserva {m['reserva_kb']} kB — claude.exe, ssh e rclone caem",
                    "acao_humana": "aplicar deploy/itcampo/90-jfn-memoria.conf (sysctl) e ver quem ocupa a memória: "
                                   "navegador do SEI (unidades jfn-sei-fixo-*) ou OCR"})
    if m.get("espera_disco", 0) > ESPERA_DISCO_MAX or m.get("no_teto"):
        out.append({"chave": "disco_disputado", "titulo": f"it-campo: {m.get('espera_disco', 0):.0f}% do tempo com tudo parado à espera do "
                    "disco" + (f"; serviço no teto de memória relendo as bibliotecas do SSD: {m['no_teto']}" if m.get("no_teto") else ""),
                    "acao_humana": "serviço no teto: reiniciar a unidade e achar o vazamento; sem serviço no teto: medir quem lê "
                                   "(/proc/<pid>/io) antes de aumentar trabalhadores"})
    if m.get("abas_orfas", 0) > ABAS_ORFAS_MAX:
        out.append({"chave": "abas_orfas", "titulo": f"{m['abas_orfas']} abas do SEI abertas em vagas livres do it-campo",
                    "acao_humana": "job morto deixou a aba: sei_reader._fechar_abas_orfas devia fechá-la na troca da vaga"})
    if est.get("tdr_24h") and not est.get("tdr_recuperou_24h"):
        out.append({"chave": "tdr", "titulo": f"{est['tdr_24h']} TDR do driver NVIDIA em 24 h sem recuperação",
                    "acao_humana": "conferir driver (oficial mais novo) e o que usava a GPU na hora (vLLM do OCR)"})
    for d in est.get("discos") or []:
        if d.get("saude") not in ("Healthy", None):
            out.append({"chave": f"disco:{d.get('nome')}", "titulo": f"disco {d.get('nome')}: {d.get('saude')}",
                        "acao_humana": "disco com saúde degradada: cópia do que não tem réplica e troca"})
    for v in est.get("volumes") or []:
        if v.get("saude") not in ("Healthy", None):
            out.append({"chave": f"volume:{v.get('letra')}", "titulo": f"volume {v.get('letra')}: ({v.get('rotulo')}) "
                        f"{v.get('saude')}", "acao_humana": "chkdsk do volume (com o dono)"})
        # 21/12/2026: C: a 0 byte parou o WSL (o ext4.vhdx não cresce) e nada avisou
        if v.get("letra") == "C" and v.get("livre_gb") is not None and v["livre_gb"] < C_LIVRE_MIN_GB:
            out.append({"chave": "disco_c_cheio", "titulo": f"C: do it-campo com {v['livre_gb']:.1f} GB livres "
                        f"(mínimo {C_LIVRE_MIN_GB}): a 0 o WSL para com erro de E/S",
                        "acao_humana": "mover do C: para o HD2 (F:) o que é grande e parado; não apagar"})
    integ = est.get("integridade") or {}
    if est.get("pausa"):
        return out
    if integ.get("boot") != est.get("boot"):
        out.append({"chave": "integridade:pendente", "titulo": "boot do it-campo "
                    + ("depois de QUEDA não limpa " if est.get("queda_nao_limpa") else "") + "ainda sem verificação de "
                    "integridade", "acao_humana": "a próxima passada verifica; se repetir, rodar "
                    "`python -m tools.itcampo_saude --integridade`"})
    elif not integ.get("ok"):
        out.append({"chave": "integridade:cega", "titulo": f"verificação de integridade não mediu ({integ.get('erro')})",
                    "acao_humana": "rodar `python -m tools.itcampo_saude --integridade` e ler a saída"})
    else:
        for f in integ.get("falhas") or []:
            out.append({"chave": f"integridade:{f.split(':')[0]}", "titulo": f"integridade pós-boot: {f}",
                        "acao_humana": "abrir o item: sqlite → recuperar da réplica; git → fsck/refazer o ref; "
                                       "NTFS → chkdsk com o dono"})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--integridade", action="store_true", help="força a verificação de integridade agora")
    a = ap.parse_args()
    try:
        ant = json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ant = {}
    est = sondar()
    integ = est["integridade"] = ant.get("integridade")
    # 02/01/2027: a verificação pós-boot leu o HD2 junto com a importação do Linux (16 MB/s em vez de 65), e na 2ª passada viria o `wsl --shutdown`
    if est.get("pausa"):
        pass
    elif est.get("ok") and precisa_verificar(integ, est.get("boot"), forcar=a.integridade):
        tent = (integ or {}).get("tentativas", 0) + 1 if (integ or {}).get("boot") == est.get("boot") else 1
        est["integridade"] = {"boot": est["boot"], "queda_nao_limpa": est.get("queda_nao_limpa"),
                              "tentativas": tent, **verificar_integridade()}
    elif est.get("ok") and integ and integ.get("ok") and integ.get("falhas"):
        seguem = reconferir(integ["falhas"])
        if seguem is not None:
            integ["falhas"] = seguem
    est["wsl_mudo"] = 0 if est.get("pausa") else ant.get("wsl_mudo", 0) + 1 if est.get("gpu_wsl") == "sem_resposta" else 0
    est["wsl_remedio"] = ant.get("wsl_remedio") if est["wsl_mudo"] else None
    if deve_religar_wsl(est["wsl_mudo"], est["wsl_remedio"], time.time()):
        religar_wsl()
        est["wsl_remedio"] = est["t"]
    ESTADO.parent.mkdir(parents=True, exist_ok=True)
    ESTADO.write_text(json.dumps(est, ensure_ascii=False, indent=1), encoding="utf-8")
    with HIST.open("a", encoding="utf-8") as f:
        f.write(json.dumps({k: v for k, v in est.items() if k != "integridade"}, ensure_ascii=False) + "\n")
    problemas = avaliar(est)
    print(json.dumps({"t": est["t"], "ok": est.get("ok"), "problemas": [p["titulo"] for p in problemas]},
                     ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
