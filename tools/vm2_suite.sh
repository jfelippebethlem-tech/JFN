#!/usr/bin/env bash
# vm2_suite — a SUÍTE roda na VM-2, e o resultado volta como DELTA, não como "verde absoluto".
#
# POR QUE ISTO EXISTE. A VM-1 gasta de 2 a 18 minutos POR LOTE rodando a suíte, disputando 2 vCPU
# com a captura SEI, o sweep de dados e o painel — medido nesta sessão: o lote 4 levou 1 minuto numa
# rodada e 18 na seguinte, só por contenção. A VM-2 roda os mesmos quatro lotes em ~15 minutos com
# pico de 8 GB de 11, porque está ociosa a maior parte do dia.
#
# O RESULTADO É COMPARADO NOME A NOME, nunca por contagem. `tests/BASE-FALHAS-VM2.txt` registra as
# falhas de AMBIENTE dessa máquina (base de dados diferente, sem o acervo completo) — exigir zero
# ali transformaria o gate em alarme permanente, e alarme permanente é alarme desligado. O que
# interessa é a falha NOVA: `ci_delta` sai com 1 só quando aparece nome que não estava na base.
#
# Convive com o resto: `nice`/`ionice` no fundo, e cede a vez se a máquina estiver carregada — a
# captura SEI da fatia 1/2 e o sweep SEI-PCRJ têm prioridade, porque produzem dado novo e a suíte
# só confere o que já existe.
set -u
cd "$(dirname "$0")/.." || exit 1   # O2.4: a raiz é a do próprio script (~/JFN na VM-1, ~/JFN-worker na VM-2)
export PYTHONPATH=.
PY=.venv/bin/python
LOG=data/vm2_suite.log
say(){ echo "[$(date '+%F %T')] [vm2_suite] $*" | tee -a "$LOG"; }

[ -f data/.pause_vm2_suite ] && { say "pausada (.pause_vm2_suite)"; exit 75; }
L=$(awk '{print int($1)}' /proc/loadavg)
FEITA=data/vm2_suite_feita.log
# Cede a vez, mas não por mais de 24 h: com o OCR e o texto a carga passa de 3 o dia todo, e a suíte ficou sem terminar uma
# rodada. Em 25/12/2026 rodou inteira com carga 6 a 9 (14.041 testes, no fundo da fila). Falta de memória continua barrando.
LIVRE=$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)
if [ "$LIVRE" -lt 4 ]; then say "só $LIVRE GB livres — cedendo a vez"; exit 75; fi
if [ "$L" -ge 3 ] && [ -n "$(find "$FEITA" -mmin -1440 2>/dev/null)" ]; then
  # a falha nova não some porque a máquina está ocupada: o veredito da última rodada reprova o efeito (01/01/2027)
  if grep -q regressao "$FEITA"; then say "load $L — vale a última rodada: REGRESSÃO. Ver $LOG"; exit 1; fi
  say "load $L — cedendo a vez para a captura"; exit 75
fi

PRIO="nice -n 15 ionice -c3"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
say "início (load $L)"
for l in 1 2 3 4; do
  # AS CATRACAS FICAM DE FORA AQUI, e isso NAO e tolerancia: naquela maquina o acervo e parcial e
  # o golden de rotas e do ambiente da VM-1, entao a falha delas e de CONTEXTO. Excluir e honesto;
  # coloca-las na base de falhas toleradas seria desliga-las, e a casa apertou essa regra em 06/08.
  # Elas continuam obrigatorias na VM-1, que e onde o contexto existe.
  $PRIO timeout -k 60 3000 $PY -m pytest -q -rf -p no:randomly \
        --deselect tests/test_catraca_nao_pode_ser_tolerada.py \
        --deselect tests/test_lex_snapshot.py \
        --deselect tests/test_server_snapshot.py \
        $($PY -m tools.ci_lote "$l" 4) >> "$TMP/lote.log" 2>&1
  say "lote $l rc=$? — $(tail -1 "$TMP/lote.log" | tr -d '\r')"
done

# o motivo de cada falha fica no log: o lote.log é apagado na saída, e por semanas só o nome do teste sobrava
command grep -E '^(FAILED|ERROR) ' "$TMP/lote.log" | cut -c1-400 | sed 's/^/    motivo: /' >> "$LOG"
# DELTA, não verde: falha nova é regressão; falha conhecida é ambiente.
$PY -m tools.ci_delta "$TMP/lote.log" --base tests/BASE-FALHAS-VM2.txt >> "$LOG" 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then
  echo regressao > "$FEITA"
  say "REGRESSÃO — falha NOVA (não está na base de ambiente). Ver $LOG"
else
  echo zero > "$FEITA"
  say "delta zero — nenhuma falha nova"
fi
exit 0
