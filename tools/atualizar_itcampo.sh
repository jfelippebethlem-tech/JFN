#!/usr/bin/env bash
# Atualização semanal do it-campo, comandada da VM-1 (E17): o WSL (apt) como ROOT pelo lado Windows — o sudo do WSL pede
# senha e não se cria nem troca senha — e o Claude Code do WINDOWS (CLI) e os programas de terceiros dos dois lados. Windows Update e driver de GPU são
# do Windows/dono e ficam fora. Uso: tools/atualizar_itcampo.sh [--simular]
set -u
cd "$(dirname "$0")/.."
SIM="${1:-}"
saida=$(timeout 3600 ssh it-campo "wsl -d Ubuntu -u root -- env JFN_USUARIO_NO=iterj bash -s itcampo $SIM" < tools/atualizar_no.sh 2>&1)
rc=$?
echo "$saida" | grep -v "^SIMULAR" | tail -3
falhas=""; [ $rc -ne 0 ] && falhas="wsl"
if [ "$SIM" = "--simular" ]; then
  echo "SIMULAR: ssh it-campo claude update" >&2
  wcc="simulado"
else
  antes=$(timeout 60 ssh it-campo 'claude.cmd --version' 2>/dev/null | awk '{print $1}')
  timeout 900 ssh it-campo 'claude.cmd update' >/dev/null 2>&1 || { rc=1; falhas="$falhas claude"; }
  wcc="$antes→$(timeout 60 ssh it-campo 'claude.cmd --version' 2>/dev/null | awk '{print $1}')"
fi
# programas de terceiros (config/programas.yaml): o WSL roda lá; o Windows é comandado daqui. Os plugins do Windows são todos
# @synced (o claude.ai cuida).
[ "$SIM" = "--simular" ] && modo="--ensaio" || modo="--aplicar"
timeout 2400 ssh it-campo "wsl -d Ubuntu -- bash -lc 'cd ~/JFN-worker && .venv/bin/python -m tools.atualizar_programas --no itcampo $modo'" </dev/null \
  || { rc=1; falhas="$falhas programas-wsl"; }
timeout 2400 .venv/bin/python -m tools.atualizar_programas --no itcampo-win $modo || { rc=1; falhas="$falhas programas-windows"; }
echo "atualizar_no: {\"no\": \"itcampo-windows\", \"claude\": \"$wcc\", \"rc\": $rc, \"falhas\": \"${falhas# }\"}"
exit $rc
