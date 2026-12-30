#!/bin/bash
# RÉPLICA SÓ-LEITURA dos dados da VM-1 no it-campo (WSL Ubuntu, ~/jfn-replica/data) — pedido do dono 19/11/2026
# ("rode o que precisar na vm2 e no it campo"): os jobs pesados que só LEEM o banco rodam aqui e devolvem JSON.
# Bancos SQLite pelo sqlite3_rsync (cópia CONSISTENTE de um banco vivo em WAL, só as páginas que mudaram); acervo
# SEI pelo rsync (só texto/manifesto — fotos e PDFs ficam). Chega pela entrada padrão (bash -s): nada fora do git.
set -u
main() {
  R=~/jfn-replica/data; mkdir -p "$R"
  local U=~/jfn-replica/ultimo_sync.json
  # 29/12/2026: três rotinas (padroes, indeterminados, dossie_couto) pediam cada uma a cópia inteira, e cada cópia faz a VM-1
  # reler 15 GB. Quem chega com outra em curso espera e aproveita; cópia inteira e boa de menos de 1 h vale para todas.
  exec 9>~/jfn-replica/.sync.lock; flock -w 1500 9 || { echo '{"ev":"sync_ocupado"}'; return 0; }
  if grep -q '"rc":0,' "$U" 2>/dev/null && [ $(( $(date +%s) - $(stat -c %Y "$U") )) -lt "${JFN_REPLICA_VALE_S:-3600}" ]; then
    echo '{"ev":"sync_recente"}'; return 0
  fi
  local t0=$(date +%s) rc=0 inicio origem
  for db in compliance.db receita_estab.db; do
    inicio=$(date +%s)
    # banco parado na origem (mesmo tamanho e hora, sem WAL pendente) não é relido: o cadastro da Receita muda 1 vez por mês
    origem=$(ssh -n -o BatchMode=yes vm1-ts "cd JFN/data && [ ! -s $db-wal ] && stat -c '%s %Y' $db" 2>/dev/null) || origem=""
    if [ -n "$origem" ] && [ -s "$R/$db" ] && [ "$origem" = "$(cat "$R/.$db.origem" 2>/dev/null)" ]; then
      echo "{\"ev\":\"db_igual\",\"db\":\"$db\"}"; continue
    fi
    nice -n 10 ~/bin/sqlite3_rsync "vm1-ts:/home/ubuntu/JFN/data/$db" "$R/$db" \
        --exe /home/ubuntu/JFN/tools/replica/sqlite3_rsync_origem.sh && echo "$origem" > "$R/.$db.origem" || { rc=1; rm -f "$R/.$db.origem"; }
    echo "{\"ev\":\"db\",\"db\":\"$db\",\"rc\":$rc,\"s\":$(( $(date +%s)-inicio )),\"bytes\":$(stat -c %s "$R/$db" 2>/dev/null || echo 0)}"
  done
  inicio=$(date +%s)
  # acervo SEI: texto + manifestos (os detectores nunca abrem foto nem PDF)
  # .da_esteira = processos que só a esteira leu, montados aqui por tools/padroes_acervo_esteira: o --delete não os tira.
  # O que a VM-1 passou a arquivar sai da lista e volta a vir dela.
  local L=~/jfn-replica/.da_esteira; touch "$L"
  if ssh -o BatchMode=yes vm1-ts '/bin/ls -1 JFN/data/sei_arquivo' > "$L.vm1" && [ -s "$L.vm1" ]; then
    grep -vxFf "$L.vm1" "$L" > "$L.novo"; mv "$L.novo" "$L"
  fi
  sed 's|.*|/&/|' "$L" > "$L.rsync"
  nice -n 10 rsync -a --delete --rsync-path="nice -n 15 ionice -c3 rsync" \
      --exclude='fotos/' --exclude='*.pdf' --exclude='*.jpg' --exclude='*.jpeg' --exclude='*.png' --exclude-from="$L.rsync" \
      vm1-ts:JFN/data/sei_arquivo/ "$R/sei_arquivo/" || rc=1
  nice -n 10 rsync -a --delete --rsync-path="nice -n 15 ionice -c3 rsync" --include='*/' \
      --include='manifest.json' --include='*.txt' --include='*.json' --exclude='*' --prune-empty-dirs \
      vm1-ts:JFN/data/sei_cache/ "$R/sei_cache/" || rc=1
  nice -n 10 rsync -a --rsync-path="nice -n 15 ionice -c3 rsync" vm1-ts:JFN/data/pericia_agentes "$R/" || rc=1
  # caches dos detectores (PNCP/NE): semeados da VM-1 só se ainda não existem aqui (a réplica os mantém depois)
  nice -n 10 rsync -a --ignore-existing --rsync-path="nice -n 15 ionice -c3 rsync" --include='_cache*' --exclude='*' \
      vm1-ts:JFN/data/padroes/ "$R/padroes/" || rc=1
  echo "{\"ev\":\"acervo\",\"rc\":$rc,\"s\":$(( $(date +%s)-inicio ))}"
  printf '{"t":"%s","rc":%d,"s":%d}\n' "$(date '+%F %T')" "$rc" "$(( $(date +%s)-t0 ))" > "$U"
  echo "{\"ev\":\"sync_fim\",\"rc\":$rc,\"s\":$(( $(date +%s)-t0 ))}"
  return $rc
}
main "$@" < /dev/null
