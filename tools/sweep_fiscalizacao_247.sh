#!/bin/bash
# Guard de OOM: este sweep morre ANTES da sessão do dono (ver tools/lib/oom_guard.sh).
source "$(dirname "$0")/lib/oom_guard.sh" 2>/dev/null || true
#
# sweep_fiscalizacao_247 — a fiscalização contínua, em três camadas.
#
# Responde ao pedido "que as outras ias rodem e identifiquem irregularidades 24/7". O desenho e
# o porquê de cada camada estão em `compliance_agent/llm/camada_triagem.py`.
#
# O QUE RODA, em ordem, e por quê nessa ordem:
#   1. varredura ÓRGÃO A ÓRGÃO (determinística, sem IA)  — barata, cobre tudo, é onde o volume morre
#   2. triagem de FRACIONAMENTO na fonte SIAFE            — fila de candidatos do exercício corrente
#   3. camada 2 (IA em rubrica fechada) só se houver orçamento e nenhuma pausa
#
# COMO PARAR, sem deploy e sem mexer no cron:
#   touch data/.pause_sweeps            # para TODOS os sweeps da casa
#   touch data/.pause_fiscalizacao      # para só este
#   touch data/.pause_llm_triagem       # mantém a camada 1 e desliga só a IA
#
# BOUNDED por natureza: `timeout` em cada passo, `nice`/`ionice` de baixa prioridade, e o guard
# de OOM no topo. A VM tem 2 vCPU — um passo pesado por vez, sempre.
set -u
cd /home/ubuntu/JFN || exit 1
[ -f .env ] && { set -a; . ./.env; set +a; }
export PYTHONPATH=.
PY=.venv/bin/python
LOG=data/fiscalizacao_247.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

[ -f data/.pause_sweeps ] && { say "pausado (.pause_sweeps)"; exit 75; }
[ -f data/.pause_fiscalizacao ] && { say "pausado (.pause_fiscalizacao)"; exit 75; }
# Não abrir uma segunda varredura por cima da anterior (o cron repete; a fila não se perde).
if pgrep -f 'varredura_orgaos_swee[p]' >/dev/null; then say "já rodando — pula"; exit 75; fi
# Backstop de VM: com a máquina carregada, adia. O cron volta no próximo slot.
P=$($PY -m compliance_agent.fluxo.governador 2>&1); RC=$?   # 25/12/2026: a pressão que a esteira mede, não a carga
[ $RC -ne 0 ] && { say "máquina apertada ou sem medida ($P) — adia"; exit "$RC"; }

PRIO="nice -n 12 ionice -c2 -n7"
ANO=$(date +%Y)
say "início (exercício $ANO)"

# ── DIVISÃO DE CARGA COM A VM-2 (2026-07-28, a pedido do dono). As duas varreduras
# determinísticas passaram a rodar na JFN-Agent-2, que estava ociosa (load 0,07 em 3 dias) e
# tem a mesma capacidade. Elas são CPU/IO e leem a produção em SÓ-LEITURA — exatamente a carga
# que fazia esta VM competir consigo mesma quando vários sweeps coincidiam.
#
# O que NÃO foi migrado, e por quê:
#   · coletores SIAFE — o SIAFE aceita UMA sessão por IP e a segunda DERRUBA a primeira
#     (trava em compliance_agent/host_siafe.py; marcador aponta para jfn-core);
#   · a análise em série — usa 0,2% de CPU e espera cota de modelo :free, que é por CHAVE e
#     não por máquina. Distribuí-la só dividiria a mesma cota em dois lugares.
#
# Para trazer de volta: apagar data/.varredura_na_vm2 aqui e parar o timer lá
# (`systemctl --user disable --now jfn-sweeps.timer`).
NA_VM2=""
[ -f data/.varredura_na_vm2 ] && NA_VM2=1

# ── CAMADA 1 — determinística. `--limite-ugs` mantém cada execução curta; como a persistência é
# idempotente (INSERT OR REPLACE), as execuções sucessivas cobrem a fila inteira ao longo do dia.
IA=""
[ -f data/.pause_llm_triagem ] || IA="--com-ia"
if [ -n "$NA_VM2" ]; then
    say "varredura_orgaos: delegada à VM-2 (data/.varredura_na_vm2)"
else
    $PRIO timeout -k 60 1800 $PY tools/varredura_orgaos_sweep.py \
          --exercicio "$ANO" --limite-ugs 25 --max-fornecedores 12 --gravar $IA \
          >> data/varredura_orgaos.log 2>&1
    say "varredura_orgaos rc=$? (camada 2: ${IA:-desligada})"
fi

# ── CAMADA 1b — varredura por CERTAME. É o que levanta a cobertura: por UG dá 3 detectores de
# 41 (a maioria é por certame e pede edital/propostas/ata); por certame dá 8, e medido em
# 2026-07-28 são 62% das avaliações possíveis contra 7%. Idempotente (INSERT OR REPLACE).
if [ -n "$NA_VM2" ]; then
    say "varredura_certames: delegada à VM-2 (data/.varredura_na_vm2)"
else
    $PRIO timeout -k 60 1200 $PY tools/varredura_certames_sweep.py \
          --com-clausulas --limite 400 --gravar $IA \
          >> data/varredura_certames.log 2>&1
    say "varredura_certames rc=$?"
fi

# ── Tabela `siafe_fracionamento` CONGELADA na O4.8 (plano mestre v2 §4.5): a série de OB por credor × UG é
#    `candidato_p4` e vive no E10 `e10.candidato_p4_siafe` (PG, esquema sombra). O sweep não grava mais.

# ── Saúde do FALLBACK de IA. Sem isto, "a camada 2 rodou e nada achou" e "a camada 2 nunca
# conseguiu chamar ninguém" são indistinguíveis no log — as duas produzem `nao_avaliavel`.
# Roda uma vez por dia (slot das 00h30) para não gastar chamada à toa.
if [ "$(date +%H)" = "00" ]; then
    $PY tools/diagnostico_fallback_llm.py --json >> data/fallback_llm_saude.log 2>&1
    say "diagnostico_fallback rc=$? (detalhe em data/fallback_llm_saude.log)"
fi

# ── Uso da camada 2 no dia, para a conta ser auditável em vez de estimada.
$PY -c "
from compliance_agent.llm.camada_triagem import status
s = status()
print(f\"camada2 chamadas={s['chamadas_hoje']}/{s['teto_dia']} ok={s['ok']} \"
      f\"vazias={s['vazias']} erros={s['erros']} restante={s['restante']}\")
" >> "$LOG" 2>&1

say "fim"
