#!/bin/bash
# Pré-aquece os caches dos endpoints PESADOS do painel (medidos no walker 2026-07-22:
# fornecedor_dependente 23s, frescor 14s, perícias 7s, sócio-servidor 6.5s frios).
# O humano nunca mais espera o frio: o cron paga o custo em background (nice), o
# painel responde em ms. TTLs analíticos = 3600s; cron a cada 30min mantém sempre quente.
set -u
LOG=/home/ubuntu/JFN/data/prewarm_painel.log
exec 9>/tmp/prewarm_painel.lock
flock -n 9 || exit 75   # outra rodada em curso = adiado, não «feito»
BASE="http://127.0.0.1:8000/api"
# 24/11/2026 (O7.1): as 10 rotas de maior p95 (conflito, acervo/estatisticas, certames/lista ×2, fontes/frescor,
# coendereco/clusters, siafe/stats, pncp/conluio?esfera=estado, compliance/painel, compliance/graph) SAÍRAM daqui:
# viraram visões materializadas pelo E15 (compliance_agent/aplicacao/estagios/materializar.py) — a rota só lê o
# arquivo pronto, sem TTL. As de baixo seguem no TTL + prewarm até migrarem.
URLS=(
  "intel/fornecedor_dependente?limite=150"
  "pericias?limite=80&ordem=score"
  "intel/socio_servidor?limite=150"
  "intel/nepotismo_cruzado?limite=80"
  "intel/nepotismo?limite=150"
  "intel/retro"
  "intel/porta_giratoria?limite=150"
  "pncp/conluio?esfera=prefeitura"
  "pncp/conluio"
  "cartel"
  # 2026-09-24 (auditoria quadro a quadro): abas que passavam de 60 s a frio — mesmas URLs que o painel pede.
  "intel/fracionamento?limite=120"
  "intel/sobrepreco?limite=120&esfera=estado"
  "intel/sobrepreco?limite=120&esfera=prefeitura"
  "intel/escalada?limite=120&esfera=estado"
  "intel/escalada?limite=120&esfera=prefeitura"
  "intel/fantasmas?limite=60"
  # 2026-11-03: a HOME (cockpit) pedia 8 rotas que nunca estiveram aqui — a fênix levava 72,6 s e o
  # lift 25 s a frio, justo na primeira tela. Mesmas URLs que cockpit.js pede (test_prewarm_cobre_home).
  "intel/ninho_sala?limite=60"
  "comparador/economia"
  "comparador/vedada"
  "comparador/dossie"
  "intel/radar?limite=6"
  # 2026-12-09: Instrumentação pede o catálogo de UGs (26 s a frio; cache de 30 min em listar_ugs) — mesma URL.
  "ugs?limite=15"
  "motor/fotografia"      # 2026-12-09: Instrumentação — 5,6 s a frio, 0,8 s com cache
  "intel/comunidades"
  "pericia/ilicitos"      # 2026-12-23: 26–35 s a frio (OB do SIAFE inteira + TACs)
  "pericia/reincidencia"
  "intel/lift"
  "intel/fenix"
  "intel/socio_sancionada"
  "intel/competencia_futura"
  "intel/dea_recorrente"
  "intel/ordem_cronologica"
  # 2026-11-13: aba Governo Couto — ~25 s a frio (load 5) (DOERJ + OB SIAFE de dois exercícios)
  "governo_couto"
  # 2026-11-13: Nomeados × candidatos — o cache antigo (10 min, sem SWR, fora daqui) estourava o teto de 30 s do
  # cliente a frio (26,5 s medidos a load 22; 61 s = dois estouros). Agora 1 h + SWR + disco, mantido quente aqui.
  "poder/nomeados_candidatos?esfera=estado"
  # 2026-11-13: organização por ano e mês — a quebra INTEIRA de cada fonte é um cálculo só (o filtro recorta
  # o que já está em cache). A OB do SIAFE leva ~25 s a frio (1,3 mi de linhas); as do PNCP ~10 s.
  "periodo/ob_siafe"
  "periodo/execucao_estado"
  "periodo/contratos_estado"
  "periodo/contratacoes_tcerj"
  "periodo/aditivos_estado"
  "periodo/tac_estado"
  "periodo/contratos_prefeitura"
  "periodo/aditivos_prefeitura"
  "periodo/despesa_prefeitura"
  "periodo/sancoes_estado"
  "periodo/sancoes_prefeitura"
  "periodo/alertas"
  # 2026-12-23 (percurso do celular): telas novas que nunca entraram aqui — Comissão > 60 s, cidades 29 s, evolução 19 s.
  "orgaos/ranking"
  # 28/12/2026 (dono: «os filtros por governo não estão funcionando direito»): Castro levava 32 s a frio
  "orgaos/ranking?governo=castro"
  "orgaos/ranking?governo=couto"
  "orgaos/ranking?governo=witzel"
  "orgaos/ranking?governo=pezao"
  "recorte/governos?meses=1"
  "fornecedores/explorador"   # 2026-12-24: ~60 s a frio (OB inteira, sócios, sanções, SIGA, TAC e laudos)
  "orcamento_orgao"
  "comissao/orgaos"
  "orgao/cidades"
  "fluxo/esteira"
  "fluxo/evolucao"
)
# 25/12/2026: as listas do painel novo pedem a rota SEM parâmetro (`intel/socio_servidor`), outra chave de cache que as de
# cima (`?limite=150`): estavam sempre frias (mais de 90 s, e a tela desiste em 30 s). A lista sai do inventário do próprio
# painel, para nenhuma rota nova ficar de fora. As mais caras primeiro.
INVENTARIO=${JFN_PAINEL_INVENTARIO:-/home/ubuntu/jfn-site/src/painel/colunas.json}
rotas_do_painel(){
  python3 - "$INVENTARIO" <<'PY'
import json, re, sys
segundos = {}
for aba in json.load(open(sys.argv[1]))["abas"].values():
    for r in aba.get("rotas") or []:
        if r["rota"].startswith("/api/") and not re.search(r"/stream|/status|/api/(eventos|ao-vivo)", r["rota"]):
            segundos[r["rota"]] = max(segundos.get(r["rota"], 0), r.get("seg") or 0)
print("\n".join(r[len("/api/"):] for r in sorted(segundos, key=lambda r: -segundos[r])))
PY
}
if [ "${1:-}" = "--listar" ]; then printf '%s\n' "${URLS[@]}"; rotas_do_painel; exit; fi
mapfile -t DO_PAINEL < <(rotas_do_painel)
[ "${#DO_PAINEL[@]}" -gt 0 ] || echo "── $(date -Is) SEM o inventário do painel ($INVENTARIO)" >> "$LOG"
INI=$(( $(cat "$LOG" 2>/dev/null | wc -l) + 1 ))
{
  echo "── $(date -Is) prewarm"
  for u in "${URLS[@]}" "${DO_PAINEL[@]}"; do
    # -m: sem teto, uma rota travada segurava o flock e calava todas as rodadas seguintes
    t=$(nice -n 15 curl -s -m 600 -o /dev/null -w "%{http_code} %{time_total}" "$BASE/$u")
    echo "  $t $u"
  done
} >> "$LOG" 2>&1
RODADA=$(tail -n +"$INI" "$LOG" | grep '^  [0-9]')
echo "prewarm_painel: $(grep -c '^  200 ' <<<"$RODADA") de $(grep -c . <<<"$RODADA") rotas responderam 200"
# trava o log em ~2000 linhas (sem logrotate dedicado)
tail -n 2000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
