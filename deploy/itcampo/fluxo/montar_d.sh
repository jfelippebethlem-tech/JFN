#!/bin/bash
# montar_d.sh — confere o HD externo (5/12/2026: o HD2, F:, Seagate 4 TB; antes o HD1, D:) e o monta se faltar (O1.10). Roda como root do WSL
# (wsl -u root), chamado por jfn_fluxo_boot.ps1 e, a cada 5 min, por jfn-hd2.timer (9/12/2026: o HD caiu com a máquina no ar
# e 667 jobs foram à quarentena por «No such device»). Idempotente. rc 0 = montado e conferido; 3 = D: ausente no Windows.
# Por que não só o automount: o D: é USB; se não estiver no ar quando o WSL sobe, o automount não o vê depois,
# e o que existe hoje foi montado à mão (com `metadata`, que o automount padrão não põe).
set -u
LETRA=F:                                  # 5/12/2026: HD1 (D:) esvaziado, tudo no HD2
ALVO=/mnt/f
OPC="metadata,uid=1000,gid=1000"
CONFERE=$ALVO/JFN-Frio/_indice            # índice do HD (manifestos e LEIAME); sem ele não é o nosso HD
# HD1 (D:, 1 TB) de volta em 31/12/2026: o dono o ligou para dividir a carga com o HD2. É reserva: uma tentativa por vez, e a
# falta dele não muda a saída (quem decide o rc é o HD2). Só vale com a marca do nosso disco: a letra USB pode trocar.
HD1=/mnt/d; MARCA1=$HD1/HDS-DO-JFN.md
if ! { mountpoint -q "$HD1" && [ -f "$MARCA1" ]; }; then
  mountpoint -q "$HD1" && umount -l "$HD1" 2>/dev/null
  mkdir -p "$HD1"
  if mount -t drvfs D: "$HD1" -o "$OPC" 2>/dev/null && [ -f "$MARCA1" ]; then echo "montar_d: HD1 montado em $HD1"
  else mountpoint -q "$HD1" && umount -l "$HD1" 2>/dev/null; echo "montar_d: HD1 (D:) ausente ou sem $MARCA1 — segue só com o HD2"; fi
fi
if mountpoint -q "$ALVO" && [ -d "$CONFERE" ]; then echo "montar_d: $ALVO já montado e conferido"; exit 0; fi
mountpoint -q "$ALVO" && umount -l "$ALVO" 2>/dev/null   # montagem velha/vazia (HD replugado); -l: obsoleta («No such device») dá busy
mkdir -p "$ALVO"
for i in 1 2 3 4 5 6; do                                  # o HD USB pode demorar a aparecer no boot
  if mount -t drvfs "$LETRA" "$ALVO" -o "$OPC" 2>/dev/null && [ -d "$CONFERE" ]; then
    echo "montar_d: $LETRA montado em $ALVO ($OPC) na tentativa $i"; exit 0
  fi
  mountpoint -q "$ALVO" && umount -l "$ALVO" 2>/dev/null
  sleep 20
done
echo "montar_d: $LETRA AUSENTE (ou sem $CONFERE) — o fluxo segue sem o HD (o HD é morno, §3.5)"; exit 3
