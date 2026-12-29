#!/bin/bash
# Guard de OOM: este sweep morre ANTES da sessão do dono (ver tools/lib/oom_guard.sh).
source "$(dirname "$0")/lib/oom_guard.sh" 2>/dev/null || true
# cruzador — ao FIM do dia, CRUZA todos os dados coletados: OB↔SEI (correlacao_sei) + concentração por grupo
# econômico (cartel/diversidade fictícia). Roda SOZINHO à noite → sem sweep competindo → DuckDB seguro.
# LEVE: nice/ionice idle, bounded.
set -u
cd /home/ubuntu/JFN || exit 1
export PYTHONPATH=.
PY=.venv/bin/python
LOG=data/cruzador.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

# 11/12/2026: pular é ADIAR (rc 75 = EX_TEMPFAIL, contrato do estágio legado): a esteira devolve à fila sem gastar
# tentativa. Com rc 0 o job virava «feito» sem ter cruzado nada — 4 noites seguidas (8–11/12) por carga ≥ 4.
[ -f data/.pause_sweeps ] && { say "pausado (.pause_sweeps) — adiado"; exit 75; }
# VM = 2 vCPU → backstop se algo pesado ainda estiver vivo
P=$($PY -m compliance_agent.fluxo.governador 2>&1); RC=$?   # 25/12/2026: a pressão que a esteira mede, não a carga
[ $RC -ne 0 ] && { say "máquina apertada ou sem medida ($P) — adia cruzador"; exit "$RC"; }
PRIO="nice -n 10 ionice -c2 -n6"
say "início — cruzando dados"
. "$(dirname "$0")/lib/resumo_etapas.sh"; resumo_etapas cruzador "$LOG"
# 1) OB ↔ SEI (processo ↔ pagamentos)
$PRIO timeout 1200 $PY -m compliance_agent.correlacao_sei >> "$LOG" 2>&1; say "correlacao_sei rc=$?"
# 1b) íntegras PNCP × extratos do D.O. Rio → contrato_doe_evento/contrato_doe_sinal (emergência no incumbente, direta, valor divergente)
$PRIO timeout 900 $PY -m tools.pcrj_integra_x_doe >> "$LOG" 2>&1; say "pcrj_integra_x_doe rc=$?"
# (a cópia analítica do DuckDB saiu daqui em 11/12/2026: rotina própria `snapshot_analitico` na esteira, 22:30)
# 1c) DOERJ: Termos de Ajuste de Contas recorrentes (quem recebe sem contrato, quantas vezes, quanto) → doerj_tac
$PRIO timeout 600 $PY -m tools.doerj_tac_recorrente --top 5 >> "$LOG" 2>&1; say "doerj_tac_recorrente rc=$?"
# 1c2) rescisões e distratos publicados → contrato_rescisao_doe (o cadastro mantém «Ativo»; `janelas_contratuais` corta o prazo por ela)
$PRIO timeout 1200 $PY -m compliance_agent.rescisoes_doerj >> "$LOG" 2>&1; say "rescisoes_doerj rc=$?"
# 1d) TAC × favorecimento (agente público no QSA, sócio comum, capital ínfimo, fachada, emergência recorrente, doação) → doerj_tac_sinal
$PRIO timeout 1500 $PY -m tools.doerj_tac_favorecimento --top 5 >> "$LOG" 2>&1; say "doerj_tac_favorecimento rc=$?"
# 1e) contratadas da FSERJ (contrato + TAC) com sócio na folha da saúde estadual → fserj_socio_agente
$PRIO timeout 600 $PY -m tools.fserj_socio_agente --top 5 >> "$LOG" 2>&1; say "fserj_socio_agente rc=$?"
# 1f) irregularidades TERMO A TERMO nos TACs (pago duas vezes, empresa punida, dívida antiga, contrato em vigor…) → data/tac_irregularidades.json
$PRIO timeout 1200 $PY -m compliance_agent.tac_irregularidades >> "$LOG" 2>&1; say "tac_irregularidades rc=$?"
# 2) concentração por grupo econômico nas 60 maiores UGs (cartel oculto) — DuckDB pesado, mas SOZINHO à noite
$PRIO timeout 1800 $PY - >> "$LOG" 2>&1 <<'PYEOF'
from compliance_agent import grafo_cartel as gc
from compliance_agent.duckdb_util import conectar
con = conectar()
ugs = [r[0] for r in con.execute("SELECT ug_codigo FROM db.ordens_bancarias WHERE valor>0 AND ug_codigo IS NOT NULL GROUP BY ug_codigo ORDER BY SUM(valor) DESC LIMIT 60").fetchall()]
con.close()
ach = 0
for ug in ugs:
    try:
        r = gc.concentracao_por_grupo(str(ug))
        if r.get("indicio"):
            ach += 1
            gs = [g for g in r.get("grupos", []) if g.get("n_cnpjs", 1) > 1]
            dom = max(gs, key=lambda g: g.get("share", 0)) if gs else {}
            print(f"[cruzador] CARTEL? UG {ug} {r.get('ug_nome','')[:32]} | grupo {dom.get('n_cnpjs')} CNPJ = {dom.get('share',0):.0f}%")
    except Exception:
        pass
print(f"[cruzador] concentração-grupo: {ach}/60 UGs com indício")
PYEOF
say "concentracao-grupo rc=$?"
say "fim"
