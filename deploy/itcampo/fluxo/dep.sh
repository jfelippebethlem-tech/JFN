#!/usr/bin/env bash
# Instalar: scp deploy/itcampo/fluxo/dep.sh it-campo:C:/Users/iterj/dep.sh   Uso: ssh it-campo "wsl -d Ubuntu -- bash /mnt/c/Users/iterj/dep.sh <SHA>"
# deploy do worker do it-campo: puxa o SHA (ff-only) e pede a RECARGA SUAVE (SIGUSR1) ao supervisor.
# 5/12/2026: antes só puxava — o supervisor seguiu no código velho (db139ac8) 6 h após 3 deploys. O JFN-Fluxo-Boot o religa em 30 s.
cd ~/JFN-worker && git fetch -q origin && git merge -q --ff-only $1 && git log --oneline -1 || exit 1
p=$(pgrep -f "compliance_agent.fluxo supervisor --no itcampo" | head -1)
[ -n "$p" ] && kill -USR1 "$p" && echo "recarga suave pedida ao supervisor $p" || echo "supervisor não achado: nada a recarregar"
