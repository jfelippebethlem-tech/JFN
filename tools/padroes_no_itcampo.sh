#!/bin/bash
# Detectores de padrões (tools.padroes_varrer) FORA da VM-1: sincroniza a réplica só-leitura no it-campo e roda lá
# os 25 em paralelo (deploy/itcampo/replica/). A VM-1 só serve páginas/arquivos pelo ssh com prioridade baixa e
# recebe os JSON de volta em data/padroes/. Sem it-campo (ssh falhou ou a rodada falhou) → o rodízio LOCAL de antes
# (45 min, saída mais velha primeiro), para nenhum detector ficar sem rodar. Chamado pela propagação (config/propagacao.yaml).
set -u
J=/home/ubuntu/JFN
cd "$J" || exit 1
S=(ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=60 it-campo)
W='wsl -d Ubuntu -- bash -s'; FIM='; exit $LASTEXITCODE'   # 31/12/2026: sem isso o PowerShell de lá devolve 1 no lugar do 75
echo "[$(date '+%F %T')] réplica → it-campo"
# 24/12/2026: a varredura já levava 2.567 s de 2.700 e ganhou os processos da esteira (+20%): 4.800. A soma cabe nos 8.100 do job
timeout -k 60 2400 "${S[@]}" "$W$FIM" < deploy/itcampo/replica/replica_sync.sh \
  && timeout -k 60 4800 "${S[@]}" "$W -- ${JFN_PADROES_PARALELO:-4}$FIM" < deploy/itcampo/replica/padroes_remoto.sh
RC=$?
if [ "$RC" -eq 0 ]; then
  echo "[$(date '+%F %T')] it-campo ok"
  exit 0
fi
# 27/12/2026: 75 = outra rodada em curso lá; 124 = o tempo daqui acabou e a de lá segue e devolve sozinha. Não repetir aqui.
if [ "$RC" -eq 75 ] || [ "$RC" -eq 124 ]; then
  echo "[$(date '+%F %T')] rodada em curso no it-campo (rc=$RC) — adiado (a propagação tenta de novo)"
  exit 75
fi
# O derivado está como "leve" na propagação (o trabalho é do it-campo); o rodízio local é pesado: só com a VM folgada.
L=$(cut -d' ' -f1 /proc/loadavg)
if awk -v l="$L" 'BEGIN{exit !(l > 7)}'; then
  echo "[$(date '+%F %T')] it-campo falhou e a VM-1 está em carga $L — adiado (a propagação tenta de novo)"
  exit 75
fi
echo "[$(date '+%F %T')] it-campo indisponível ou falhou — rodízio local"
nice -n 15 .venv/bin/python -m tools.padroes_varrer --orcamento-s 2700 || exit $?
echo "padroes: rodízio local concluído"      # a linha que o efeito da rotina confere
