#!/bin/bash
# sweep_360 — mantém a avaliação de PROCESSO em dia e a fila do fiscal fresca.
#
# Complementa o sweep_sei (que CAPTURA) com o que AVALIA: todo processo recém-arquivado ganha
# avaliação 360 determinística; o topo da fila ganha o juízo por documento (rubrica fechada,
# cadeia grátis). Bounded, nice/ionice idle, single-pass (o cron repete). Respeita as mesmas
# pausas do sweep_sei e NUNCA roda junto de outro escritor do compliance.db (lock por arquivo).
set -u
cd /home/ubuntu/JFN || exit 1
[ -f .env ] && { set -a; . ./.env; set +a; }
export PYTHONPATH=.
PY=.venv/bin/python
LOG=data/sweep_360.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

[ -f data/.pause_sweeps ] && { say "pausado (.pause_sweeps)"; exit 75; }
[ -f data/.pause_360 ] && { say "pausado (.pause_360)"; exit 75; }

# lock: 1 escritor por vez no compliance.db (dois escritores já mataram um lote — 2026-08-01)
# flock, não diretório: o data/.lock_360 de uma rodada morta em 29/11 parou a rotina até 24/12, com rc 0 (pular = 75)
exec 9>data/.sweep_360.lock
flock -n 9 || { say "outro sweep_360 em curso — adiado"; exit 75; }

PRIO="nice -n 19 ionice -c3"
. "$(dirname "$0")/lib/resumo_etapas.sh"; resumo_etapas sweep_360 "$LOG"

# 1 PESADO POR VEZ (regra absoluta da casa — a VM tem 2 vCPU e já caiu 4×). O slot do juízo passou
# de 4 processos para até 40 min de trabalho contínuo; sem esta guarda ele passaria a disputar CPU
# com o sweep SEI (Chromium + tesseract) que roda de 30 em 30 minutos. Mesmo critério do
# sweep_sei.sh: adia em vez de brigar — o cron repete, nada se perde.
# INANIÇÃO MEDIDA (2026-08-04). A guarda por PRESENÇA vetava o juízo sempre: o sweep SEI roda
# `*/30` e o log mostra atividade do minuto 00 ao 59 em todas as horas — não existe janela ociosa.
# Resultado: o juízo rodou em 02/08 e 03/08 e nunca mais; 39 processos de 1.940 periciáveis (2%),
# e a causa não era custo, era agendamento. Regra que sempre adia o mesmo job não é prioridade, é
# inanição.
#
# O critério certo é a CARGA, não a presença — e o próprio comentário abaixo já dizia por quê: a
# cadeia do juízo é a GRÁTIS, ele lê texto de disco e ESPERA HTTP; quem come os 2 vCPU é o
# Chromium + tesseract do sweep. Com a VM folgada os dois convivem; com a VM apertada o juízo
# encolhe e, no aperto de verdade, sai da frente. O limite duro da casa (load >= 4 = adiar) fica
# intacto.
L=$(awk '{print int($1)}' /proc/loadavg)
if pgrep -f 'tools\.sei_swee[p]' >/dev/null; then
  if [ "$L" -ge 4 ]; then
    say "sweep SEI em curso e load $L — adio o juízo (1 pesado por vez)"; JUIZO_SEGUNDOS=0
  else
    say "sweep SEI em curso mas load $L folgado — slot curto p/ o juízo (não disputa CPU)"
    JUIZO_SEGUNDOS=600
  fi
elif [ "$L" -ge 4 ]; then
  say "load $L alto — encurto o slot do juízo"; JUIZO_SEGUNDOS=300
fi
export JUIZO_SEGUNDOS

# 1) avaliação determinística dos processos ainda não avaliados (ou desatualizados)
$PRIO timeout -k 60 --foreground 1200 $PY tools/processo_360.py --lote 120 --gravar \
  >> data/sweep_360_lote.out 2>&1; say "360 lote rc=$?"

# 2) juízo por documento — sobre o ACERVO INTEIRO, ordenado por risco (pedido do dono 2026-08-03:
#    "todas as perícias, 24/7, sem limitação"). Antes: fila só com pontuação >=5, 4 processos por
#    slot e teto de 25 documentos por processo — 39 de 2.082 processos julgados. Nada disso era
#    limite de máquina; a cadeia de LLM é a GRÁTIS. O que limita de verdade continua de pé: a
#    janela de tempo, o lock de escritor único e o nice/ionice.
export JFN_360_TETO_DOCS=0        # 0 = sem teto de documentos por processo
JUIZO_SEGUNDOS=${JUIZO_SEGUNDOS:-2400}
[ "$JUIZO_SEGUNDOS" = "0" ] && { say "juízo adiado neste slot"; JUIZO_PULAR=1; }
# 24/12/2026: a cadeia do juízo começa no Gemini (cobra). Parado desde 29/11 pela trava morta, só volta com JFN_360_JUIZO=1 no .env
[ "${JFN_360_JUIZO:-0}" = "1" ] || { say "juízo com IA desligado (JFN_360_JUIZO)"; JUIZO_PULAR=1; }
if [ -z "${JUIZO_PULAR:-}" ]; then
$PRIO timeout -k 60 --foreground $((JUIZO_SEGUNDOS + 120)) $PY - <<'PYEOF' >> data/sweep_360_llm.out 2>&1
import subprocess, sys
sys.path.insert(0, ".")
from tools.processo_360_ranking import pontuar
import json, sqlite3
from pathlib import Path
con = sqlite3.connect("file:data/compliance.db?mode=ro", uri=True)
con.row_factory = sqlite3.Row
# "já julgado" = julgado na rubrica VIGENTE. Fixar '2' aqui deixaria o sweep pulando processos
# que só têm veredito de uma rubrica velha — e a v3 (2026-08-02) mudou o que conta como vício.
# Ler a constante do módulo evita esta linha envelhecer calada de novo.
from compliance_agent.sei.doc_juizo import RUBRICA_VERSAO, RUBRICAS
from compliance_agent.sei.doc_juizo import SQL_FEITO
from compliance_agent.sei import manifesto_norm
# A fila raciocina por DOCUMENTO, não por processo. Com o critério antigo (distinct numero_sei),
# um processo com um único despacho julgado ficava "pronto" para sempre — e as peças que ganharam
# rubrica depois (autorização de despesa, TR, pesquisa de preços: 1.398 documentos no acervo)
# nunca seriam avaliadas em nenhum dos processos já visitados.
# Falha de infra ("cadeia LLM indisponível") NÃO é feito: 2.462 ficaram presas assim até 11/11/2026.
# SQL_FEITO reabre a pendência madura (espaçamento + teto de tentativas moram no doc_juizo).
julgados = {}
for sei, doc_i in con.execute(
        "select numero_sei, doc_i from doc_veredito where rubrica_versao=? and " + SQL_FEITO,
        (RUBRICA_VERSAO,)):
    julgados.setdefault(sei, set()).add(doc_i)
# TODO o acervo entra na fila; a pontuação só decide a ORDEM (o mais grave primeiro). Cortar em
# >=5 deixava 1.686 processos sem juízo documental nenhum, para sempre.
fila = []
for r in con.execute("select * from processo_avaliacao"):
    pts, _ = pontuar(json.loads(r["achados_json"] or "[]"),
                     json.loads(r["acatamento_json"] or "{}"))
    fila.append((pts, r["numero_sei"]))
con.close()
fila.sort(reverse=True)
# FOCO (22/11/2026): metade do slot no período Couto; dentro de cada metade, o mais grave primeiro
from compliance_agent.foco import data_processo, intercalar
fila = intercalar(fila, lambda t: data_processo(t[1]))

def tem_pendente(numero):
    """Sobrou documento elegível por rubrica sem veredito na versão vigente?"""
    feitos = julgados.get(numero)
    if feitos is None:
        return True                      # nunca julgado
    pasta = Path("data/sei_arquivo") / numero.replace("/", "_")
    if not (pasta / "manifest.json").exists():
        return False                     # sem arquivo local não há o que julgar
    try:
        man = manifesto_norm.normalizar(
            {**json.loads((pasta / "manifest.json").read_text(encoding="utf-8")),
             "_pasta": str(pasta)})
    except Exception:
        return False
    return any(d.get("tipo") in RUBRICAS and d.get("i") not in feitos for d in man["docs"])

# O slot para por TEMPO, não por contagem: enquanto sobrar janela, segue julgando. Assim o
# acervo é coberto em passes sucessivos do cron, do mais grave para o menos, sem teto fixo.
import os, time
DEADLINE = time.monotonic() + float(os.environ.get("JUIZO_SEGUNDOS", "2400"))
feitos = 0
for _, numero in fila:
    if time.monotonic() >= DEADLINE:
        print(f"[juizo] janela esgotada — {feitos} processo(s) neste slot", flush=True)
        break
    if not tem_pendente(numero):
        continue
    restante = max(60, int(DEADLINE - time.monotonic()))
    try:
        subprocess.run([".venv/bin/python", "tools/processo_360.py", "--numero", f"SEI-{numero}",
                        "--com-llm", "--gravar"], timeout=min(600, restante))
        feitos += 1
    except subprocess.TimeoutExpired:
        print(f"[juizo] {numero}: estourou o tempo do processo — segue o lote", flush=True)
else:
    print(f"[juizo] fila varrida — {feitos} processo(s) neste slot", flush=True)
PYEOF
say "360 juizo rc=$?"
fi

# 3) fila do fiscal regravada (top do ranking por QUALIDADE do achado, não pelo score cru)
$PRIO timeout 120 $PY tools/processo_360_ranking.py --top 40 --md > data/fila_fiscal_360.md 2>>"$LOG"
say "ranking rc=$? -> data/fila_fiscal_360.md"
