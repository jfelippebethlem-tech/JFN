#!/bin/bash
# Guard de OOM: este sweep morre ANTES da sessão do dono (ver tools/lib/oom_guard.sh).
source "$(dirname "$0")/lib/oom_guard.sh" 2>/dev/null || true
# Sweep noturno de ATAS DE JULGAMENTO (PNCP) → julgamento → lances → índice.
# Fecha a maior lacuna do Índice de Direcionamento (2026-07-22: 31 atas p/ 52k resultados;
# famílias certame_ata e conluio ficavam INDISPONÍVEIS por falta desta matéria-prima).
# Single-instance (flock), bounded (LIMITE/noite), OFF-HOURS (escrever no compliance.db
# em horário de uso trava as rotas de leitura do painel — regra da casa).
set -u
cd /home/ubuntu/JFN || exit 1
LIMITE="${1:-400}"
# 2º argumento `coleta` (O9.0, 26/11/2026): só o passo 1. É o que o job E1 do fluxo deve chamar — os passos 2–4
# derivam (certame_julgamento, proposta_item e `caso` direcionamento = E10/E14) e furavam a liberação por estágio.
MODO="${2:-tudo}"
LOG=data/sweep_atas.log
# VM de 2 vCPU: sweep cede CPU/IO p/ qualquer outro trabalho (painel, crons)
RUN="nice -n 10 ionice -c 3"
exec 9>/tmp/sweep_atas_julgamento.lock
flock -n 9 || { echo "$(date -Is) já rodando — pulo" >> "$LOG"; exit 75; }
# o resumo da coleta vai também ao log da esteira, que é onde o efeito da rotina confere a rodada
exec 3>&1; INI=$(( $(cat "$LOG" 2>/dev/null | wc -l) + 1 ))
trap 'echo "sweep_atas: $(tail -n +"$INI" "$LOG" | grep -a "resumo atas" | tail -n 1)" >&3' EXIT
{
  echo "═══ $(date -Is) sweep atas (limite $LIMITE) ═══"
  # 1) baixa atas novas do PNCP (só certames competitivos sem ata; OCR cap 8 pág)
  PYTHONPATH=. $RUN .venv/bin/python -m compliance_agent.collectors.atas_julgamento "$LIMITE"; RC_COLETA=$?
  if [ "$MODO" = "coleta" ]; then   # o rc da coleta vai ao job (o modo antigo sempre saía 0)
    echo "─── $(date -Is) fim (só coleta, rc=$RC_COLETA; derivação fica com E10/E14)"; exit "$RC_COLETA"
  fi
  # 2) ata → certame_julgamento (decisões/inabilitações/trivialidade) + recálculo do índice
  PYTHONPATH=. $RUN .venv/bin/python -m tools.backfill_dossie_mestre --fases julgamento_pncp
  # 3) lances literais → proposta_item (screens de conluio)
  PYTHONPATH=. $RUN .venv/bin/python -m compliance_agent.editais.coletor_propostas --backfill
  # 4) re-índice dos certames com lance novo (conluio/competição acendem onde há matéria)
  PYTHONPATH=. $RUN .venv/bin/python - <<'PY'
from compliance_agent.editais.indice_certame import calcular_e_persistir
import sqlite3
con = sqlite3.connect("file:data/compliance.db?mode=ro", uri=True)
certames = [r[0] for r in con.execute(
    "SELECT DISTINCT certame FROM proposta_item UNION SELECT certame FROM certame_julgamento")]
con.close()
ok = err = 0
for c in certames:
    try:
        calcular_e_persistir(c); ok += 1
    except Exception:
        err += 1
print(f"re-indice: {ok} ok, {err} erro")
PY
  # 5) resumo do rendimento (uma linha p/ auditoria matinal do log)
  PYTHONPATH=. $RUN .venv/bin/python - <<'PY'
import sqlite3
con = sqlite3.connect("file:data/compliance.db?mode=ro", uri=True)
q = lambda t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
print(f"totais: atas={q('ata_documento')} julgamentos={q('certame_julgamento')} lances={q('proposta_item')}")
con.close()
PY
  echo "─── $(date -Is) fim"
} >> "$LOG" 2>&1
