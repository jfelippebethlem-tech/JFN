#!/bin/bash
# Sweep HISTÓRICO de benefícios (Novo Bolsa Família + BPC) × nomeados da Câmara.
# Objetivo do dono (2026-07-05): saber se recebiam benefício DURANTE a nomeação, com datas.
# Roda 1 competência por vez (VM 2 vCPU: download+stream+apaga), do mais recente p/ trás.
# Pula competência já coletada. Novo Bolsa Família só existe desde 2023-03; antes disso o
# download falha e fica registrado no log (Auxílio Brasil/BF antigo = fase 2, formato difere).
set -u
cd /home/ubuntu/JFN || exit 1
PY=.venv/bin/python

# O QUE FALTA, POR BENEFÍCIO (29/12/2026). A conta era por mês: o BPC sai antes, o mês contava como feito e o Bolsa Família
# de 09 a 11/2026 nunca foi buscado. O Portal publica com 1 a 2 meses de atraso: download que falha é tentado no próximo disparo.
ATE=$(date -d "$(date +%Y-%m-01) -1 day" +%Y%m)
# a lista vem antes do laço: com a consulta quebrada o laço ficava vazio e a rodada saía «FIM» sem ter conferido nada
PENDENTES=$($PY -m compliance_agent.pcrj.beneficio_pcrj pendentes 202004 "$ATE") || { echo "[sweep] não consegui listar os meses pendentes"; exit 1; }
N=0; F=0
while IFS=$'\t' read -r ym falta; do
  [ -z "$ym" ] && continue
  # não competir com a VM ocupada (sweeps SEI/SIAFE etc.)
  esperas=0
  while [ "$(awk '{print ($1>1.8)}' /proc/loadavg)" = "1" ]; do
    esperas=$((esperas + 1)); [ "$esperas" -gt 15 ] && { echo "[sweep] load alto há 30 min — encerro, próximo disparo retoma"; exit 75; }
    echo "[sweep] load alto, aguardo 120s"; sleep 120
  done
  echo "[sweep] === $ym: $falta ==="
  $PY -m compliance_agent.pcrj.beneficio_pcrj "$ym" "$falta" < /dev/null || F=$((F + 1))
  N=$((N + 1))
  sleep 10
done <<<"$PENDENTES"
echo "[sweep] FIM — $N mês(es) tentado(s), $F com falha"
