#!/usr/bin/env bash
# Atualização do it-campo, comandada da VM-1 (E17): o WSL (apt) como ROOT pelo lado Windows — o sudo do WSL pede
# senha e não se cria nem troca senha —, o Claude Code do WINDOWS (CLI) e os programas de terceiros dos dois lados
# (config/programas.yaml). Windows Update e driver de GPU são do Windows/dono e ficam fora.
# Uso: tools/atualizar_itcampo.sh [--simular | --diario]
#   sem nada   a semanal, inteira
#   --diario   só programa com falha pública conhecida; mas, se uma semanal ficou pendente ou a última tem 7 dias, faz a semanal inteira
# Máquina desligada (dono, 25/12/2026: vai viajar) é «não verificado»: sai com 0, sem erro nem nova tentativa na esteira, e
# deixa a pendência em data/itcampo_atualizacao_pendente; a diária do primeiro dia em que ela responder paga o atraso.
set -u
cd "$(dirname "$0")/.."
MODO="${1:-}"; SIM=""; [ "$MODO" = "--simular" ] && SIM="--simular"
PEND=data/itcampo_atualizacao_pendente
FEITA=data/itcampo_atualizacao_semanal_em   # data da última semanal inteira
# 31/12/2026: a de 27/12 nem chegou à fila, e pendência só nascia de semanal que rodava. Passou de 7 dias sem uma, a diária faz.
em_dia(){ [ ! -f "$PEND" ] && [ -n "$(find "$FEITA" -mtime -7 2>/dev/null)" ]; }
responde(){ timeout 40 ssh -o BatchMode=yes -o ConnectTimeout=15 it-campo hostname </dev/null >/dev/null 2>&1; }
nao_verificado(){
  # a diária só herda pendência; quem cria é a semanal (ou uma troca que a queda deixou no meio)
  if [ "$1" = "criar" ] && [ -z "$SIM" ] && [ ! -f "$PEND" ]; then mkdir -p data; date +%F > "$PEND"; fi
  echo "atualizar_no: {\"no\": \"itcampo\", \"estado\": \"nao_verificado\", \"motivo\": \"$2\", \"pendente_desde\": \"$(cat "$PEND" 2>/dev/null)\", \"erros\": []}"
  exit 0
}
if ! responde; then
  if [ "$MODO" = "--diario" ]; then nao_verificado manter "máquina fora do ar"; else nao_verificado criar "máquina fora do ar"; fi
fi
programas(){   # $1 = opções do atualizador
  timeout 4500 ssh it-campo "wsl -d Ubuntu -- bash -lc 'cd ~/JFN-worker && .venv/bin/python -m tools.atualizar_programas --no itcampo $1'" </dev/null \
    || { rc=1; falhas="$falhas programas-wsl"; }
  timeout 4500 .venv/bin/python -m tools.atualizar_programas --no itcampo-win $1 || { rc=1; falhas="$falhas programas-windows"; }
}
rc=0; falhas=""; wcc="não mexido"
if [ "$MODO" = "--diario" ] && em_dia; then
  programas "--aplicar --seguranca"
else
  saida=$(timeout 5400 ssh it-campo "wsl -d Ubuntu -u root -- env JFN_USUARIO_NO=iterj bash -s itcampo $SIM" < tools/atualizar_no.sh 2>&1) \
    || { rc=1; falhas="wsl"; }
  echo "$saida" | grep -v "^SIMULAR" | tail -3
  if [ -n "$SIM" ]; then
    echo "SIMULAR: ssh it-campo claude update" >&2
    wcc="simulado"; programas "--ensaio"
  else
    antes=$(timeout 60 ssh it-campo 'claude.cmd --version' </dev/null 2>/dev/null | awk '{print $1}')
    timeout 900 ssh it-campo 'claude.cmd update' </dev/null >/dev/null 2>&1 || { rc=1; falhas="$falhas claude"; }
    wcc="$antes→$(timeout 60 ssh it-campo 'claude.cmd --version' </dev/null 2>/dev/null | awk '{print $1}')"
    programas "--aplicar"
    mkdir -p data; date +%F > "$FEITA"
  fi
fi
if [ $rc -ne 0 ] && ! responde; then nao_verificado criar "a máquina saiu do ar no meio (${falhas# })"; fi
if [ -z "$SIM" ] && [ -f "$PEND" ]; then rm -f "$PEND"; fi      # a semanal rodou inteira; se algo falhou, sai como erro abaixo
echo "atualizar_no: {\"no\": \"itcampo-windows\", \"claude\": \"$wcc\", \"rc\": $rc, \"falhas\": \"${falhas# }\"}"
exit $rc
