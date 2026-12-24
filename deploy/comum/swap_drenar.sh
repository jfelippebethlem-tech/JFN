#!/bin/bash
# Esvazia o swap quando ele está cheio e a RAM sobra (18/12/2026). MEDIDO: o it-campo com 6 GB em swap e 15 GB
# disponíveis ficou com PSI io 47% / mem 20% — o governador do fluxo travou TODAS as vagas («contido»: 9 jobs rodando
# nas 4 máquinas); esvaziado (78 s), voltou a «folga» e 41 jobs. A VM-1 tinha 91% de swap com 72% de RAM livre.
# Roda como root (timer jfn-swap-drenar). Só age com folga: disponível > swap usado + MARGEM. Religa EXATAMENTE os
# dispositivos que estavam ativos (o swap do WSL não está no fstab — `swapon -a` o deixava desligado).
set -u
MIN_MB=${JFN_SWAP_MIN_MB:-2048}        # abaixo disso o swap não atrapalha: nada a fazer
MARGEM_MB=${JFN_SWAP_MARGEM_MB:-4096}  # RAM que tem de sobrar depois de trazer o swap de volta
usado=$(awk '/SwapTotal/{t=$2} /SwapFree/{f=$2} END{print int((t-f)/1024)}' /proc/meminfo)
disp=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
if [ "$usado" -lt "$MIN_MB" ]; then
    echo "swap ${usado} MB < ${MIN_MB} MB: nada a fazer"; exit 0
fi
if [ "$disp" -le $((usado + MARGEM_MB)) ]; then
    echo "swap ${usado} MB, disponível ${disp} MB: sem folga (precisa > swap + ${MARGEM_MB} MB) — não mexe"; exit 0
fi
# 24/12/2026: com a CPU disputada o swapoff levou >10 min e somou carga (VM-2 a 41, VM-1 a 15, 2 vCPU): espera a folga
carga=$(awk '{print int($1)}' /proc/loadavg); teto=$(( $(nproc) * 2 ))
if [ "$carga" -ge "$teto" ]; then
    echo "carga ${carga} >= ${teto}: CPU disputada — não mexe agora"; exit 0
fi
mapfile -t devs < <(awk 'NR>1{print $1}' /proc/swaps)
[ "${#devs[@]}" -gt 0 ] || { echo "sem swap ativo"; exit 0; }
ini=$(date +%s)
for d in "${devs[@]}"; do swapoff "$d" || { echo "swapoff $d falhou"; break; }; done
rc=0
for d in "${devs[@]}"; do swapon "$d" || { echo "ERRO: swapon $d falhou"; rc=1; }; done
echo "swap ${usado} MB esvaziado em $(( $(date +%s) - ini )) s (disponível antes: ${disp} MB); ativos: $(awk 'NR>1{printf "%s ", $1}' /proc/swaps)"
exit $rc
