#!/bin/bash
# Cada máquina entra em cada outra por SSH, pela rede da nuvem e pelo Tailscale (24/12/2026). Só `hostname`; não muda nada.
# Uso: tools/rede_maquinas.sh   (na VM-1) → uma linha por caminho com defeito e o resumo «rede_maquinas: 21/21 ok».
set -u
read -r -d '' PARES <<'P'
for d in vm1 vm2 vm3 vm1-ts vm2-ts vm3-ts itcampo; do
  [ "${d%-ts}" = "$EU" ] && continue
  if timeout 25 ssh -n -o BatchMode=yes -o ConnectTimeout=12 "$d" hostname >/dev/null 2>&1; then echo "ok $EU $d"; else echo "falha $EU $d"; fi
done
P
saida=$(
  EU=vm1 bash -c "$PARES"
  for h in vm2 vm3; do printf 'EU=%s\n%s\n' "$h" "$PARES" | timeout 240 ssh -o BatchMode=yes "$h-ts" bash -s; done
  printf 'EU=itcampo\n%s\n' "$PARES" | timeout 240 ssh -o BatchMode=yes itcampo "wsl -d Ubuntu -u iterj -e bash -s" | tr -d '\0\r'
)
echo "$saida" | grep '^falha '
ok=$(echo "$saida" | grep -c '^ok ')
echo "rede_maquinas: $ok/21 ok"      # 3 VMs × 5 caminhos + it-campo × 6; máquina que não respondeu também derruba a conta
[ "$ok" -eq 21 ]
