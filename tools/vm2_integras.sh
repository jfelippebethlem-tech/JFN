#!/bin/bash
# Rodada de ÍNTEGRAS do SEI na VM-2 (clone git ~/JFN-worker). Ver tools/sei_integra_vm2.py para o desenho.
#   uso: tools/vm2_integras.sh <segundos de orçamento> [max processos exportados]
# Agendado por deploy/vm2/jfn-integras-vm2.timer (madrugada e janela diurna, horário de Brasília).
#
# Forma da casa: single-pass com teto (`timeout -k --foreground`, nunca `while true`), flock contra cópia
# dupla, nice/ionice, UM navegador SEI por vez nesta máquina (pausa o sweep da cópia antiga ~/JFN e espera o
# ciclo dele soltar o browser; despausa no fim). NUNCA toca no SIAFE (sessão única por IP).
set -u
W=/home/ubuntu/JFN-worker
ANTIGO=/home/ubuntu/JFN              # cópia rsync antiga da VM-2, onde mora o jfn-sei-sweep (fatia 1/2)
export TZ=America/Sao_Paulo          # o log vai para a VM-1, que está em -03: as horas têm de casar
# orçamento: madrugada (antes das 08h) 5 h; janela diurna 3 h — ou o 1º argumento, se dado
if [ "$(date +%-H)" -lt 8 ]; then SEG=${1:-18000}; else SEG=${1:-10800}; fi
# 60, não 400 (18/11/2026): a reserva da VM-2 vale 12 h e ela faz ~6–8 processos/h; com 400 reservados os outros
# nós (it-campo) ficavam sem a cabeça da fila — a recaptura prioritária inteira ia parar atrás de um só navegador.
MAX=${2:-60}
cd "$W" || exit 1
export PYTHONPATH="$W"
# juízo das amostras pelo Claude Code DESTA máquina, pela assinatura (nunca API paga), com teto próprio
export JFN_CLAUDE_BIN="${JFN_CLAUDE_BIN:-/home/ubuntu/.local/bin/claude}"
export JFN_CLAUDE_MAX_CHAMADAS_DIA="${JFN_CLAUDE_MAX_CHAMADAS_DIA:-60}"
export JFN_CLAUDE_MAX_CONFERENCIA_VM2="${JFN_CLAUDE_MAX_CONFERENCIA_VM2:-40}"
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
PY="$W/.venv/bin/python"
# CARGA QUE ADIA A CAPTURA (22/11/2026): o preflight do vm_guard recusa com load1 > 1,7 (régua da VM-1, que caiu 4×).
# Na VM-2 a carga vem quase toda da SUÍTE dos agentes (tools/testar_na_vm2.sh, nice 15 + ionice idle) e do sweep
# PCRJ — a captura (nice 10) ganha a CPU deles, mas o load average conta os dois. Medido 01:00–02:13: 9 de 12
# processos "adiado" (151 s cada) e a rodada encerrada às 01:23 → 41 min parada; em 24 h, 36 adiados. A trava de
# MEMÓRIA (2,5 GB livres) continua valendo inteira; só a régua de load sobe para o que a VM-2 roda no dia a dia.
export VM_GUARD_MAX_LOAD="${VM_GUARD_MAX_LOAD:-3.5}"
LOG="$W/data/vm2_integras.log"
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

# trava COMPARTILHADA com a varredura geral (tools/vm2_sweep_geral.sh): um navegador SEI do worker por vez
exec 9>"$W/data/.vm2_sei.lock"
# ESPERA a trava (até 1 h), não pula: a varredura geral (timer de 30 em 30 min, teto 3000 s) segura a MESMA trava
# quase o tempo todo, e com `flock -n` a rodada de 01:00 de 14/11 pulou a madrugada inteira ("rodada anterior ainda
# viva") — enquanto a íntegra espera, as varreduras seguintes é que pulam (elas usam -n).
flock -w 3600 9 || { say "trava do navegador ocupada há 1 h — pula"; exit 75; }
[ -f "$W/data/.pause_vm2_integras" ] && { say "pausado (.pause_vm2_integras) — pulei"; exit 75; }

# código atual da VM-1 (fast-forward; se falhar, roda com o que tem e registra)
# 22/11/2026: o pull falhava desde 20/11 14h ("local changes would be overwritten") por um arquivo com a MESMA
# mudança que já estava no upstream (deploy/vm2/run_sweep.sh aplicado à mão) — a VM-2 ficou 34 commits atrás, SEM
# o "Gerar PDF" em lotes: 52% do tempo dela em timeouts de 900 s doc a doc. Arquivo local idêntico ao upstream
# volta ao HEAD antes do pull (a mudança chega pelo próprio pull); diferente do upstream fica e é dito no log.
git -C "$W" fetch -q 2>>"$LOG"
UP=$(git -C "$W" rev-parse -q --verify '@{u}')
if [ -n "$UP" ]; then
  for f in $(git -C "$W" diff --name-only); do
    git -C "$W" diff --quiet "$UP" -- "$f" && git -C "$W" checkout -q -- "$f" && say "local = upstream, restaurado p/ o pull: $f"
  done
fi
git -C "$W" pull --ff-only -q 2>>"$LOG" || say "git pull falhou — seguindo com $(git -C "$W" rev-parse --short HEAD) (ATRÁS de $(git -C "$W" rev-list --count HEAD..@{u} 2>/dev/null) commit(s); locais: $(git -C "$W" diff --name-only | tr '\n' ' '))"

# 1) a VM-1 monta a fila (mesmo critério do código de lá) e grava a reserva
FILA="$W/data/fila_vm2.json"
if ! ssh -o BatchMode=yes -o ConnectTimeout=20 vm1-ts \
     "cd /home/ubuntu/JFN && PYTHONPATH=. nice -n 10 .venv/bin/python -m tools.sei_integra_vm2 exportar --max $MAX" \
     > "$FILA.tmp" 2>>"$LOG"; then
  say "exportar na VM-1 falhou — sem fila, sem rodada"; exit 1
fi
mv "$FILA.tmp" "$FILA"
N=$("$PY" -c "import json,sys;print(len(json.load(open(sys.argv[1]))))" "$FILA")
say "fila exportada pela VM-1: $N processo(s), orçamento ${SEG}s"
[ "$N" -gt 0 ] || exit 0

# 2) um navegador SEI por vez nesta máquina: pausa o sweep da cópia antiga e espera o browser dele soltar
PAUSA="$ANTIGO/data/.pause_sei_sweep"; CRIEI=0
if [ -d "$ANTIGO/data" ] && [ ! -f "$PAUSA" ]; then touch "$PAUSA"; CRIEI=1; fi
trap '[ "$CRIEI" = 1 ] && rm -f "$PAUSA"' EXIT
# `systemctl stop` manda SIGTERM: sem isto o bash morre sem rodar o EXIT e a pausa do sweep fica para sempre
# (medido em 13/11: a 1ª parada manual deixou ~/JFN/data/.pause_sei_sweep para trás)
trap 'exit 143' TERM INT
for _ in $(seq 1 180); do                      # até 30 min (o sei_sweep de lá tem teto de 1300 s)
  # lock só conta se o PID dono estiver vivo (lock órfão não pode segurar 30 min a cada rodada)
  DONO=$(cut -d: -f1 "$ANTIGO/data/browser.lock" 2>/dev/null | tr -dc '0-9')
  pgrep -f 'tools\.sei_swee[p]' >/dev/null || { [ -n "$DONO" ] && kill -0 "$DONO" 2>/dev/null; } || break
  sleep 10
done

# 3) a rodada em FATIAS de até 30 min: depois de cada uma, entrega à VM-1 (o painel vê o efeito em meia hora,
#    não no fim de 5 h) e tira da fila o que já foi tentado. Código da casa, sem alteração.
FIM=$((SECONDS + SEG))
while [ $((FIM - SECONDS)) -ge 300 ]; do
  FATIA=$((FIM - SECONDS)); [ "$FATIA" -gt 1800 ] && FATIA=1800
  DESDE=$(stat -c %s "$W/data/sei_integra_fila.log" 2>/dev/null || echo 0)
  nice -n 10 ionice -c2 -n6 timeout -k 120 --foreground $((FATIA + 1200)) \
    "$PY" tools/sei_integra_fila.py --fila "$FILA" --segundos "$FATIA" >> "$LOG" 2>&1
  say "sei_integra_fila rc=$? (fatia ${FATIA}s)"
  # 4) devolve à VM-1 (arquivo + cache da íntegra + linhas do log) e bate o ponto da delegação
  RES=$("$PY" -m tools.sei_integra_vm2 devolver --desde "$DESDE" --fila "$FILA" 2>>"$LOG")
  RC=$?; echo "$RES" >> "$LOG"
  [ $RC -eq 0 ] && ssh -o BatchMode=yes vm1-ts \
    "cd /home/ubuntu/JFN && PYTHONPATH=. .venv/bin/python -m tools.sei_integra_vm2 batida" 2>>"$LOG"
  say "devolução rc=$RC"
  # sem nenhum processo tentado de fato (fila vazia ou só adiados por carga): encerra a rodada
  # fatia só de adiados por carga: espera a carga ceder (5 min) e tenta de novo DENTRO da rodada — sair aqui deixava
  # a VM-2 parada até o próximo disparo do timer (22/11/2026: 41 min). Fila vazia ou login caído: encerra como antes.
  OCUPADO=$(echo "$RES" | "$PY" -c "import json,sys;d=json.loads(sys.stdin.read() or '{}');v=list(d.get('status',{}).values());print('ok' if any(s not in ('adiado','login') for s in v) else ('carga' if v and all(s=='adiado' for s in v) else 'fim'))")
  if [ "$OCUPADO" = carga ] && [ $((FIM - SECONDS)) -ge 600 ]; then
    say "fatia só de adiados por carga ($(cut -d' ' -f1 /proc/loadavg)) — espero 5 min e sigo na rodada"; sleep 300; continue
  fi
  [ "$OCUPADO" = ok ] || break
done
say "fim"
