#!/bin/bash
# deploy_pos_commit.sh — deploy do painel SEM o dono (Etapa 2, passo 7 — 24/11/2026).
#
# Chamado em 2º plano pelos ganchos locais .git/hooks/post-commit e post-merge (não versionados; ver o fim deste
# arquivo). Se o commit tocou rotas/, server.py ou compliance_agent/, reinicia o jfn.service e confere HTTP 200 em
# `/` e numa rota leve. Antes, código commitado só entrava no ar quando alguém lembrava de reiniciar — e a rota
# servia o módulo velho (o import fica em memória até o restart).
#
# Rajada de commits = UM restart: a trava é tomada já na chegada e a espera junta os commits seguintes (o gancho
# que chega com a trava ocupada sai — quem a segura compara com o HEAD depois da espera).
# Falha NÃO entra em laço nem reverte código: grava data/deploy_estado.json (ok=false + motivo) e loga; o sensor
# `deploy` da automelhoria (tools/automelhoria_geral.py) abre o item. Desligar: touch data/.pause_deploy
set -u
# O gancho de um commit feito em worktree exporta o GIT_DIR dela: o HEAD lido era o do rascunho e o painel reiniciava
# por código que nem estava no ar (21/12/2026). Aqui só vale a árvore principal.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR
cd /home/ubuntu/JFN || exit 0
mkdir -p data/locks
LOG=data/deploy_pos_commit.log
ESTADO=data/deploy_estado.json
ULTIMO=data/deploy_ultimo_commit.txt
BASE_URL=${JFN_BASE:-http://127.0.0.1:8000}
log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
[ -f data/.pause_deploy ] && { log "pausado (data/.pause_deploy)"; exit 0; }

exec 9>data/locks/deploy_pos_commit.lock
flock -n 9 || exit 0
sleep "${DEPLOY_ESPERA_S:-90}"

head=$(git rev-parse HEAD 2>/dev/null) || exit 0
base=$(cat "$ULTIMO" 2>/dev/null)
git cat-file -e "${base:-x}^{commit}" 2>/dev/null || base=$(git rev-parse HEAD~1)
[ "$base" = "$head" ] && exit 0
estado() {  # ok motivo
  printf '{"ok": %s, "commit": "%s", "base": "%s", "quando": %s, "ponte": "%s", "quedas": %s, "motivo": "%s"}\n' \
    "$1" "${head:0:12}" "${base:0:12}" "$(date +%s)" "${ponte:-nao}" "${quedas:-0}" "$(printf '%s' "$2" | tr '"\n' "' " | cut -c1-300)" > "$ESTADO.tmp" \
    && mv "$ESTADO.tmp" "$ESTADO"
}

# a tabela nova antes do código que a lê (24/12/2026); sem ela o painel fica no código anterior
if ! git diff --quiet "$base" "$head" -- deploy/vm2/postgres/ && ! .venv/bin/python -m compliance_agent.fluxo.schema publicas >> "$LOG" 2>&1; then
  log "FALHOU: migração do acervo não entrou — o painel segue no código anterior"
  estado false "migração do acervo não entrou (fim de $LOG); aplicar: .venv/bin/python -m compliance_agent.fluxo.schema publicas"
  exit 0
fi
mudou=$(git diff --name-only "$base" "$head" -- rotas/ server.py compliance_agent/ | head -50)
if [ -z "$mudou" ]; then
  echo "$head" > "$ULTIMO"; exit 0
fi

export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}   # gancho de agente/cron não tem o barramento
log "deploy ${base:0:8}..${head:0:8}: $(echo "$mudou" | wc -l) arquivo(s) de código — reiniciando jfn.service"
# os derivados tipo cache do grafo pedem rotas ao painel: durante o restart esperam (propagacao._deploy_em_curso)
touch data/.deploy_em_curso
trap 'rm -f data/.deploy_em_curso; systemctl --user stop jfn-painel-troca.service >/dev/null 2>&1' EXIT
# Troca sem queda (22/12/2026: 45 a 95 s fora do ar por publicação): uma instância leve, já com o código novo, escuta a
# mesma porta (SO_REUSEPORT) enquanto o jfn.service reinicia. Sem ela (código antigo no ar, porta ocupada) vale o de antes.
raiz=$(pwd)
# 23/12/2026: o nome era `jfn-ponte`, que já é o nó Tailscale das sessões da nuvem — a 1ª publicação o derrubou.
systemctl --user stop jfn-painel-troca.service >/dev/null 2>&1
systemd-run --user --collect --quiet --unit=jfn-painel-troca -p WorkingDirectory="$raiz" -p MemoryHigh=2G -p CPUWeight=800 \
  -p TimeoutStopSec=30 --setenv=JFN_PONTE=1 --setenv=JFN_DATA_DIR="$raiz/data" --setenv=JFN_HOST=127.0.0.1 \
  --setenv=COOKIE_SECURE=1 "$raiz/.venv/bin/python" "$raiz/server.py" --port 8000 --porta-saude 8101 >> "$LOG" 2>&1
ponte=nao
fim=$(( $(date +%s) + ${DEPLOY_PONTE_S:-150} ))
while [ "$(date +%s)" -lt "$fim" ] && systemctl --user is-active -q jfn-painel-troca.service; do
  [ "$(curl -s -m 20 -o /dev/null -w '%{http_code}' http://127.0.0.1:8101/api/sistema/propagacao)" = 200 ] && { ponte=sim; break; }
  sleep 2
done
# código novo que nem sobe não derruba o que está no ar (a porta ocupada é só o serviço antigo, sem SO_REUSEPORT)
if [ $ponte = nao ] && ! systemctl --user is-active -q jfn-painel-troca.service \
   && ! journalctl --user -u jfn-painel-troca.service --since "-5 min" --no-pager 2>/dev/null | grep -q "Address already in use"; then
  log "FALHOU: ${head:0:8} não sobe — o painel segue no código anterior"
  estado false "a instância de prova de ${head:0:8} não subiu; painel mantido no código anterior (journalctl --user -u jfn-painel-troca)"
  exit 0
fi
SAUDE_URL=$BASE_URL
[ $ponte = sim ] && SAUDE_URL=http://127.0.0.1:8100      # pela porta comum a ponte responderia no lugar do serviço
: > data/.deploy_quedas
( while [ -f data/.deploy_em_curso ]; do
    curl -s -m 5 -o /dev/null "$BASE_URL/" || date +%T >> data/.deploy_quedas
    sleep 1
  done ) 9>&- &
if ! systemctl --user restart jfn.service >> "$LOG" 2>&1; then
  systemctl --user stop jfn-painel-troca.service >/dev/null 2>&1
  log "FALHOU: systemctl restart"; estado false "systemctl --user restart jfn.service falhou"; exit 0
fi

# saúde: / e uma rota leve (só lê data/propagacao.db) com 200, até 180 s (a VM-1 sobe devagar em carga 15)
fim=$(( $(date +%s) + ${DEPLOY_SAUDE_S:-180} ))
while :; do
  a=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$SAUDE_URL/")
  b=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$SAUDE_URL/api/sistema/propagacao")
  # `/` redireciona para /painel (308) desde 12/2026: exigir 200 reprovava todo deploy, o ponto de partida nunca andava
  # e cada commit seguinte reiniciava o painel outra vez (3 quedas em 16 min no dia 21/12).
  [[ $a =~ ^(200|30[1278])$ ]] && [ "$b" = 200 ] && break
  if [ "$(date +%s)" -ge "$fim" ]; then
    log "FALHOU: saúde / = $a, /api/sistema/propagacao = $b depois do restart (código ${head:0:8} no ar com erro?)"
    estado false "depois do restart: / = $a, /api/sistema/propagacao = $b (journalctl --user -u jfn)"
    exit 0
  fi
  sleep 5
done
# A 1ª visita depois do reinício pagava o cálculo frio (Perícias 10 s, Ao vivo e comparador até 8 s): aquece uma a uma,
# com a ponte ainda atendendo.
for r in /api/ao-vivo/estado /api/ao-vivo/conferencia-opus /api/pericia/integrais /api/pericia/ilicitos /api/pericia/reincidencia /api/comparador/economia /api/casos /api/fornecedores/explorador; do
  curl -s -o /dev/null --max-time 120 "$SAUDE_URL$r"
done
systemctl --user stop jfn-painel-troca.service >/dev/null 2>&1
rm -f data/.deploy_em_curso
quedas=$(grep -c . data/.deploy_quedas)
echo "$head" > "$ULTIMO"
estado true "$a em / e $b em /api/sistema/propagacao"
log "ok ${head:0:8} no ar ($a em / e $b em /api/sistema/propagacao); ponte=$ponte, $quedas falha(s) de 1 em 1 s"
exit 0

# Ganchos locais (.git/hooks/post-commit e .git/hooks/post-merge), conteúdo:
#   #!/bin/bash
#   setsid nohup bash /home/ubuntu/JFN/tools/deploy_pos_commit.sh >/dev/null 2>&1 < /dev/null &
#   exit 0
