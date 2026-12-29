#!/bin/bash
# Prefeitura do Rio, só contratos e anexos (dono, 27/12/2026: «3 pode fazer»). Roda pelo motor na VM-2, todo dia:
#   1) lista de contratos e de fiscais do ContasRio, quando a do ano tem mais de 6 dias;
#   2) anexos (inteiro teor) dos contratos que ainda não os têm, pelo CCON.
# O `run_sweep.sh` fazia isto junto com a varredura do SEI e parou em 24/11/2026; por 33 dias a ingestão da VM-1 deu
# «feito» lendo a mesma lista. Por isso lista velha no fim da rodada é FALHA (rc 3), não silêncio.
set -u
AQUI=$(cd "$(dirname "$0")" && pwd)
CASA=${PCRJ_CASA:-/home/ubuntu/sei-pcrj}
cd "$CASA" || exit 1
exec 9>/tmp/pcrj-contratos.lock
flock -n 9 || { echo "pcrj_contratos: já em execução"; exit 75; }
for f in ccon_anexos.py contasrio_export.py ocr_integral.py; do cmp -s "$AQUI/$f" "$f" || cp "$AQUI/$f" "$f"; done
PY=.venv/bin/python
ANO=$(date +%Y)
ANOS=$ANO; [ "$(date +%-m)" -le 3 ] && ANOS="$((ANO - 1)) $ANO"      # contrato de dezembro entra na lista em janeiro
velha() { [ -z "$(find data/contasrio -name "$1_$2.csv" -mtime -"$3" 2>/dev/null)" ]; }
for a in $ANOS; do
  velha contratos "$a" 6 && nice -n 15 timeout -k 30 900 $PY contasrio_export.py --anos "$a"
  velha fiscais "$a" 6 && nice -n 15 timeout -k 30 900 $PY contasrio_export.py --vista fiscais --anos "$a"
done
# contrato de ano anterior segue recebendo: sem reler a lista, o «pago» dele congela (28/12/2026: 2022 a 2025 estavam em 13/09)
for a in $((ANO - 1)) $((ANO - 2)) $((ANO - 3)) $((ANO - 4)); do
  velha contratos "$a" 30 && nice -n 15 timeout -k 30 900 $PY contasrio_export.py --anos "$a"
done
nice -n 15 timeout -k 30 3300 $PY ccon_anexos.py --max 150 --segundos 3000 || exit $?
for a in $ANOS; do
  # ano recém-virado: a lista nova pode ainda não existir no portal; a do ano anterior tem de estar em dia
  if velha contratos "$a" 9 && ! { [ "$a" = "$ANO" ] && [ "$(date +%-m)" -eq 1 ]; }; then
    echo "pcrj_contratos: lista de contratos de $a com mais de 9 dias"; exit 3
  fi
done
echo "pcrj_contratos: concluído ($ANOS)"
