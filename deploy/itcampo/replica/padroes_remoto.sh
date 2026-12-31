#!/bin/bash
# Os 25 detectores de `compliance_agent/padroes/` (tools.padroes_varrer) rodando NO it-campo sobre a réplica só-leitura
# (~/jfn-replica/data, ver replica_sync.sh), em paralelo e com prioridade baixa; o JSON de cada detector volta para
# data/padroes/ da VM-1 com md5 conferido nas duas pontas. Código = commit atual do ~/JFN-worker (o orquestrador do
# SEI faz `git pull` dele a cada 10 min), num worktree próprio. Uso: bash -s -- <paralelo> [ids...] (entrada padrão).
set -u
main() {
  local N=${1:-4}; shift || true
  B=~/JFN-worker; C=~/jfn-replica/codigo; R=~/jfn-replica/data
  exec 8>~/jfn-replica/.padroes.lock; flock -n 8 || { echo '{"ev":"padroes_ocupado"}'; return 75; }   # nada foi varrido: adiado, não «ok»
  local head; head=$(git -C "$B" rev-parse HEAD)
  [ -e "$C/.git" ] || git -C "$B" worktree add -q --detach "$C" "$head" || return 1
  git -C "$C" checkout -q --detach "$head" || return 1
  [ -e "$C/.venv" ] || ln -s "$B/.venv" "$C/.venv"
  mkdir -p "$R/padroes"
  for x in compliance.db receita_estab.db sei_arquivo sei_cache pericia_agentes padroes; do
    [ -L "$C/data/$x" ] || { [ -e "$C/data/$x" ] && mv "$C/data/$x" "$C/data/$x.local-$(date +%s)"; ln -s "$R/$x" "$C/data/$x"; }
  done
  # manifesto da captura feita noutro nó: o texto chega aqui, o manifesto não (27/12/2026: 1.894 processos fora da varredura)
  for no in vm2 vm3; do
    mkdir -p ~/jfn-replica/manifestos/$no
    timeout 600 nice -n 15 rsync -az --prune-empty-dirs --rsync-path="nice -n 19 ionice -c3 rsync" --include='integra_*/' \
        --include='integra_*/manifest.json' --exclude='*' "$no-ts:JFN-worker/data/sei_cache/" ~/jfn-replica/manifestos/$no/ \
        || echo "{\"ev\":\"manifestos_falhou\",\"no\":\"$no\"}"
    # e o texto que só a outra máquina leu (31/12/2026: 263.819 documentos na VM-2). A lista é por documento (tools.textos_de_fora), não por
    # arquivo. A 1ª vez são ~5 GB; se o tempo acabar, a próxima continua, porque o que já veio conta como «aqui».
    local T=~/jfn-replica/texto_de_fora L=~/jfn-replica/.textos
    mkdir -p "$T"
    local lista='find . -name "sei_*.e[45].json" -printf "%s %P\n"'
    { ( cd "$B/data/sei_texto" && nice -n 15 ionice -c3 bash -c "$lista" ); ( cd "$T" && bash -c "$lista" ); } > "$L.aqui"
    ssh -n -o BatchMode=yes "$no-ts" "cd JFN-worker/data/sei_texto && nice -n 19 $lista" > "$L.la"
    ( cd "$C" && PYTHONPATH="$C" .venv/bin/python -m tools.textos_de_fora "$L.aqui" "$L.la" ) > "$L.lista"
    timeout 900 nice -n 15 ionice -c3 rsync -a --files-from="$L.lista" --rsync-path="nice -n 19 ionice -c3 rsync" \
        "$no-ts:JFN-worker/data/sei_texto/" "$T/" || echo "{\"ev\":\"textos_falhou\",\"no\":\"$no\"}"
  done
  # processo que só a esteira leu (texto do E4/E5 em ~/JFN-worker) entra na réplica por ligação física
  ( cd "$C" && PYTHONPATH="$C" nice -n 15 ionice -c3 .venv/bin/python -m tools.padroes_acervo_esteira --texto "$B/data/sei_texto" ~/jfn-replica/texto_de_fora \
      --cache "$B/data/sei_cache" ~/jfn-replica/manifestos/vm2 ~/jfn-replica/manifestos/vm3 --arquivo "$R/sei_arquivo" --lista ~/jfn-replica/.da_esteira ) || echo '{"ev":"acervo_esteira_falhou"}'
  touch ~/jfn-replica/.marco_padroes
  local t0=$(date +%s) rc ids_arg=""
  for i in "$@"; do ids_arg="$ids_arg --id $i"; done
  cd "$C" && PYTHONPATH="$C" JFN_PADROES_MEM_MIN_GB=${JFN_PADROES_MEM_MIN_GB:-2.5} timeout -k 60 5400 nice -n 15 ionice -c3 \
      .venv/bin/python -m tools.padroes_varrer --paralelo "$N" --orcamento-s "${JFN_PADROES_ORCAMENTO_S:-3300}" $ids_arg
  rc=$?
  # devolve à VM-1 só o que esta rodada gravou (os caches _* ficam na réplica)
  cd "$R/padroes" || return 1
  find . -maxdepth 1 -name '*.json' ! -name '_*' -newer ~/jfn-replica/.marco_padroes -printf '%f\n' > ~/jfn-replica/.devolver
  # e o que o rodízio de reserva da VM-1 apagou: arquivo de lá com menos pastas lidas que o daqui, ainda dentro da semana. 31/12/2026:
  # 11 regras estavam assim, com 482 achados a menos na VM-1 (cotacoes_diferenca_fixa: 13 de 96), e só voltariam no rodízio de cada uma
  ssh -n -o BatchMode=yes vm1-ts 'cd JFN && .venv/bin/python -m tools.padroes_varrer --cobertura' 2>/dev/null \
    | ( cd "$C" && PYTHONPATH="$C" .venv/bin/python -m tools.padroes_varrer --sobrepostos ) >> ~/jfn-replica/.devolver
  sort -u -o ~/jfn-replica/.devolver ~/jfn-replica/.devolver
  local n; n=$(wc -l < ~/jfn-replica/.devolver)
  if [ "$n" -gt 0 ]; then
    rsync -a --files-from="$HOME/jfn-replica/.devolver" . vm1-ts:JFN/data/padroes/ || rc=1
    md5sum $(cat ~/jfn-replica/.devolver) | sort > ~/jfn-replica/.md5_local
    ssh -o BatchMode=yes vm1-ts "cd JFN/data/padroes && md5sum $(tr '\n' ' ' < ~/jfn-replica/.devolver)" | sort > ~/jfn-replica/.md5_vm1
    cmp -s ~/jfn-replica/.md5_local ~/jfn-replica/.md5_vm1 || { echo '{"ev":"md5_diverge"}'; rc=1; }
  fi
  echo "{\"ev\":\"padroes_fim\",\"rc\":$rc,\"devolvidos\":$n,\"s\":$(( $(date +%s)-t0 ))}"
  return $rc
}
main "$@" < /dev/null
