# portao_no.sh — corpo que roda NO NÓ DE TESTE (VM-2 ou it-campo) a pedido de tools/portao.py (O2.5, Esteira Única).
#
# Não é executado direto: o portao.py manda este texto pelo stdin do ssh (`bash -s`) com um CABEÇALHO de variáveis:
#   SHA      commit a testar (o que o push leva — nunca a árvore de trabalho, que tem WIP de outras frentes)
#   REF      ref temporária que a VM-1 criou apontando para SHA (refs/portao/<run>): o upload-pack só serve objeto
#            anunciado, e o commit de um push pode não ser ponta de branch nenhuma (medido: "unadvertised object")
#   ORIGEM   repositório de onde buscar o commit (ssh://vm1-ts/home/ubuntu/JFN)
#   RUN      id da rodada (diretórios próprios: duas rodadas no mesmo nó não se pisam)
#   PAR      quantos pytest em paralelo neste nó (cada um no SEU worktree: teste que grava em data/ não colide)
#   TESTES   arquivos de teste, separados por espaço
#   TETO     segundos até o nó desistir sozinho (o ssh caído não deixa pytest órfão rodando); proporcional ao lote
#   PARADO   segundos sem o log do pytest de um lote crescer → o nó aborta esse lote (rc=124: não medido, refeito
#            no outro nó). 25/11: o it-campo saturado de OCR segurava o portão 40 min até o TETO fixo de 2.400 s
#
# Por que um ESPELHO GIT e não um tar. As catracas medem por `git ls-files`/`git grep --cached`: precisam de
# repositório. O espelho (~/JFN-portao.git, raso) busca SÓ os objetos novos de cada commit (refs/portao/base) — o primeiro fetch traz a
# árvore (~200 MB), os seguintes, o delta. O worktree tirado do espelho é um checkout limpo do commit, com índice.
#
# Contrato de saída (o portao.py lê só estas linhas; o código de saída do ssh pelo `wsl` do it-campo não é confiável):
#   PORTAO_INFRA <motivo>                — o nó não conseguiu medir (fetch, venv, disco): NÃO é falha de teste
#   PORTAO_LOTE <k> rc=<n> <resumo>      — um por lote
#   PORTAO_COLETA <k> <coletados> <arq…> — arquivos do lote e quantos deles o pytest REALMENTE executou (junit): o
#                                          portao.py só dá o lote por medido com resumo do pytest e coletados = enviados
#   PORTAO_VISTOS <k> <arq…>             — os arquivos do lote que TÊM caso no junit (caminho normalizado: `./x`,
#                                          absoluto e relativo casam): o portao.py dá por medido CADA um destes,
#                                          desde que o lote tenha terminado com resumo dentro do TETO
#   PORTAO_ZERO <k> <arq>                — arquivo de lote limpo (rc 0/5 + resumo) sem caso no junit cujo
#                                          `pytest --co -q <arq>` também coletou 0 itens: 2ª rodada que o confirma
#                                          "sem casos" (25/11: tests/test_goal_modes_smoke.py é script, sem test_*)
#   PORTAO_FALHA <nodeid>                — linhas FAILED/ERROR do pytest
#   PORTAO_LOG <k>| <linha>              — cauda do log de lote que falhou (diagnóstico)
#   PORTAO_FIM rc=<n>                    — último; sem ele a rodada não conta
set -u
infra() { echo "PORTAO_INFRA $*"; exit 90; }
M="$HOME/JFN-portao.git"
VENV="$HOME/JFN-suite-venv"
BASE_RUN="$HOME/JFN-portao-run/$RUN"
command -v git >/dev/null || infra "git ausente"
command -v flock >/dev/null || infra "flock ausente"
mkdir -p "$HOME/JFN-portao-run" || infra "mkdir"
[ -d "$M" ] || git init -q --bare "$M" || infra "git init do espelho"

limpar() {
  [ -n "${PGB:-}" ] && "$PGB/pg_ctl" -D "$BASE_RUN/pg" -m immediate stop >/dev/null 2>&1
  for d in "$BASE_RUN"/w*; do [ -d "$d" ] && git --git-dir="$M" worktree remove --force "$d" >/dev/null 2>&1; done
  rm -rf "$BASE_RUN"
  git --git-dir="$M" worktree prune >/dev/null 2>&1
}
trap limpar EXIT

# ── 1. o commit, pelo espelho (um fetch por vez no nó) ─────────────────────────────────────────────────────────────
(
  flock -w 900 8 || { echo "PORTAO_INFRA espelho ocupado por 900 s"; exit 90; }
  # 28/12/2026: sem referência guardada, cada fetch --depth=1 trazia o retrato inteiro (197.512 KB; no it-campo, com a rede
  # dividida com o OCR, passou de 9 min e o portão desistiu dele). Com refs/portao/base o servidor manda só a diferença
  # (268 KB no mesmo par de commits). O gc substitui a limpeza por idade, que apagaria os objetos da própria base.
  if [ "$(find "$M/objects/pack" -maxdepth 1 -name 'pack-*.pack' 2>/dev/null | wc -l)" -gt 30 ]; then
    timeout -k 30 600 nice git --git-dir="$M" gc -q --prune=now 2>/dev/null
  fi
  git --git-dir="$M" worktree prune 2>/dev/null
  if ! git --git-dir="$M" cat-file -e "$SHA^{commit}" 2>/dev/null; then
    timeout -k 30 900 git --git-dir="$M" fetch -q --depth=1 "$ORIGEM" "$REF" >/tmp/portao-fetch-$RUN.log 2>&1 \
      || { git --git-dir="$M" update-ref -d refs/portao/base 2>/dev/null   # base ruim não se repete: a próxima vem inteira
           echo "PORTAO_INFRA fetch de $SHA falhou: $(tail -2 /tmp/portao-fetch-$RUN.log | tr '\n' ' ')"; exit 90; }
    git --git-dir="$M" cat-file -e "$SHA^{commit}" 2>/dev/null || { echo "PORTAO_INFRA $REF não trouxe $SHA"; exit 90; }
  fi
  git --git-dir="$M" update-ref refs/portao/base "$SHA" 2>/dev/null
  mkdir -p "$BASE_RUN"
  for k in $(seq 1 "$PAR"); do
    git --git-dir="$M" worktree add -q --detach -f "$BASE_RUN/w$k" "$SHA" >/dev/null 2>&1 \
      || { echo "PORTAO_INFRA worktree $k"; exit 90; }
  done
) 8>"$M/.portao.lock"
rc=$?; rm -f "/tmp/portao-fetch-$RUN.log"
[ "$rc" -eq 0 ] || exit "$rc"

# ── 2. o venv da suíte (o mesmo de tools/testar_na_vm2.sh: a TRAVA requirements-dev.lock, md5 marcado) ──
# 24/12/2026: montava do requirements.txt, que só diz «de tal versão para cima»: a suíte testava versões que não eram as da
# trava nem as dos workers. Agora testa exatamente o que vai ser instalado.
W1="$BASE_RUN/w1"
REQ=$(cat "$W1/requirements-dev.lock" | md5sum | cut -d' ' -f1)
(
  flock -w 1800 7 || { echo "PORTAO_INFRA venv ocupado por 1800 s"; exit 90; }
  [ "$(cat "$VENV/.req_md5" 2>/dev/null)" = "$REQ" ] && exit 0
  echo "[nó] requirements mudaram — remontando $VENV (minutos, uma vez)" >&2
  UV=$(command -v uv || ls "$HOME/.local/bin/uv" 2>/dev/null)
  rm -rf "$VENV.novo"
  if [ -n "$UV" ]; then
    ( set -e; "$UV" venv -q -p 3.12 "$VENV.novo"
      "$UV" pip install -q --python "$VENV.novo/bin/python" --require-hashes -r "$W1/requirements-dev.lock" )
  else
    ( set -e; python3.12 -m venv "$VENV.novo"
      nice -n 15 "$VENV.novo/bin/python" -m pip install -q --upgrade pip
      nice -n 15 "$VENV.novo/bin/python" -m pip install -q --require-hashes -r "$W1/requirements-dev.lock" )
  fi >"/tmp/jfn-suite-venv.log" 2>&1 || { echo "PORTAO_INFRA venv não montou (log no nó: /tmp/jfn-suite-venv.log)"; exit 90; }
  rm -rf "$VENV" && mv "$VENV.novo" "$VENV" && echo "$REQ" > "$VENV/.req_md5"
) 7>"$HOME/.jfn-suite-venv.lock"
rc=$?
[ "$rc" -eq 0 ] || exit "$rc"
[ -x "$VENV/bin/python" ] || infra "venv sem python"

# ── 2b. PostgreSQL DESCARTÁVEL da rodada (23/12/2026) ──────────────────────────────────────────────────────────────
# Sem `JFN_EVIDENCIAS_DSN` os 42 arquivos `@precisa_pg` (fila, supervisor, perícia) eram PULADOS em todo push, e a
# suite da VM-2 que os cobriria cedeu a vez 1.005 vezes: teste quebrado passava. O banco nasce vazio na pasta da rodada,
# atende só em 127.0.0.1 e morre com ela — NUNCA a produção (29/11: um teste com o DSN real mexeu na fila).
unset JFN_EVIDENCIAS_DSN
# Tela do Windows (WSLg): com DISPLAY apontando para ela, o Chromium sem janela abre e trava para sempre ao criar a página. Um arquivo
# de teste com navegador comia o TETO e levava os 90 a 166 do lote para a VM do banco em toda publicação (medido em 29/12/2026: com a
# variável, >22 s; sem ela, 0,7 s).
unset DISPLAY WAYLAND_DISPLAY
PGP=$("$VENV/bin/python" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
PGB=$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1)
if [ -n "$PGB" ] && "$PGB/initdb" -D "$BASE_RUN/pg" -U jfn_teste -A trust -E UTF8 --locale=C.UTF-8 -N >"$BASE_RUN/pg.log" 2>&1 \
   && "$PGB/pg_ctl" -D "$BASE_RUN/pg" -w -t 60 -l "$BASE_RUN/pg.log" start >/dev/null 2>&1 \
        -o "-p $PGP -c listen_addresses=127.0.0.1 -c unix_socket_directories=$BASE_RUN -c fsync=off -c full_page_writes=off -c max_connections=200"; then
  export JFN_EVIDENCIAS_DSN="postgresql://jfn_teste@127.0.0.1:$PGP/postgres"
else
  echo "PORTAO_SEM_PG $(hostname): testes @precisa_pg pulados ($(tail -1 "$BASE_RUN/pg.log" 2>/dev/null))"
fi

# ── 3. os lotes: round-robin pelos PAR worktrees, todos ao mesmo tempo ─────────────────────────────────────────────
# Limite POR TESTE (23/12/2026): eram 900 s, e lote normal de ~180 s + 900 = TETO de 1080 s. O lote morria com o teste
# preso ainda sem nome, e os 195 arquivos dele iam refazer noutro nó (17 lotes assim no registro). Com 300 s só o teste
# preso falha, com a pilha, e o lote termina.
TESTE_MAX=${JFN_PORTAO_TESTE_MAX:-300}
read -r -a LISTA <<< "$TESTES"
echo "[nó] $(hostname) load $(cut -d' ' -f1 /proc/loadavg) · ${#LISTA[@]} arquivo(s) em $PAR lote(s) · $SHA" >&2
for k in $(seq 1 "$PAR"); do
  lote=()
  for i in "${!LISTA[@]}"; do [ $(( i % PAR )) -eq $(( k - 1 )) ] && lote+=("${LISTA[$i]}"); done
  [ "${#lote[@]}" -eq 0 ] && { echo 0 > "$BASE_RUN/rc$k"; : > "$BASE_RUN/log$k"; continue; }
  rm -f "$BASE_RUN/junit$k.xml"
  ( cd "$BASE_RUN/w$k" || { echo 99 > "$BASE_RUN/rc$k"; exit 99; }
    PYTHONPATH=. PYTHONUNBUFFERED=1 timeout -k 30 "$TETO" nice -n 15 ionice -c3 "$VENV/bin/python" -m pytest \
      -v -rfE -p no:cacheprovider -p no:randomly --timeout="$TESTE_MAX" --junitxml="$BASE_RUN/junit$k.xml" \
      -o junit_family=xunit1 "${lote[@]}" >"$BASE_RUN/log$k" 2>&1 &
    echo $! > "$BASE_RUN/pid$k"
    wait $!
    echo $? > "$BASE_RUN/rc$k" ) &
done

# vigia de progresso: lote cujo log não cresce por PARADO s parou de andar (nó saturado, teste pendurado) — aborta
# cedo em vez de esperar o TETO. O pytest -v escreve o NOME de cada teste antes de rodá-lo (PYTHONUNBUFFERED: vai direto ao arquivo).
# (função entre marcadores: tests/test_portao_lote.py a extrai e roda com processos falsos)
# >>> vigiar
vigiar() {
  local -A TAM ULT
  local andando agora k t pid c passo=${VIGIA_PASSO:-15}
  while [ "${PARADO:-0}" -gt 0 ]; do
    andando=0
    agora=$(date +%s)
    for k in $(seq 1 "$PAR"); do
      [ -f "$BASE_RUN/rc$k" ] && continue
      andando=1
      [ -f "$BASE_RUN/pid$k" ] || continue
      t=$(stat -c%s "$BASE_RUN/log$k" 2>/dev/null || echo 0)
      if [ "${TAM[$k]:-x}" != "$t" ]; then
        TAM[$k]=$t; ULT[$k]=$agora
      elif [ $(( agora - ULT[$k] )) -ge "$PARADO" ] && [ ! -f "$BASE_RUN/parado$k" ]; then
        echo "$(( agora - ULT[$k] ))" > "$BASE_RUN/parado$k"
        pid=$(cat "$BASE_RUN/pid$k")
        kill -TERM "$pid" 2>/dev/null
        ( sleep 30; for c in $(pgrep -P "$pid"); do kill -KILL "$c" 2>/dev/null; done
          kill -KILL "$pid" 2>/dev/null ) &
      fi
    done
    [ "$andando" -eq 0 ] && break
    sleep "$passo"
  done
}
# <<< vigiar
vigiar
wait

# quantos arquivos do lote têm ao menos um caso no junit (passou, falhou, pulou ou deu erro de coleta): lote morto
# pelo TETO não grava o junit (0); sessão interrompida por erro de coleta não chega aos arquivos seguintes
_COLETA='import sys, xml.etree.ElementTree as ET
try:
    vistos = {c.get("file") for c in ET.parse(sys.argv[1]).iter("testcase")}
except (OSError, ET.ParseError):
    vistos = set()
print(len(vistos & set(sys.argv[2:])))'

# os arquivos do lote que têm caso no junit, nos nomes como foram enviados; roda no worktree (relpath contra ele)
_VISTOS='import os, sys, xml.etree.ElementTree as ET
def norm(p):
    p = os.path.normpath(p)
    return os.path.relpath(p) if os.path.isabs(p) else p
try:
    vistos = {norm(f) for c in ET.parse(sys.argv[1]).iter("testcase") if (f := c.get("file"))}
except (OSError, ET.ParseError):
    vistos = set()
print(" ".join(a for a in sys.argv[2:] if norm(a) in vistos))'

final=0
for k in $(seq 1 "$PAR"); do
  r=$(cat "$BASE_RUN/rc$k" 2>/dev/null || echo 99)
  [ -f "$BASE_RUN/parado$k" ] && r=124
  resumo=$(grep -E "[0-9]+ (passed|failed|error)|no tests ran" "$BASE_RUN/log$k" | tail -1)
  echo "PORTAO_LOTE $k rc=$r $resumo"
  lote=()
  for i in "${!LISTA[@]}"; do [ $(( i % PAR )) -eq $(( k - 1 )) ] && lote+=("${LISTA[$i]}"); done
  if [ "${#lote[@]}" -gt 0 ]; then
    echo "PORTAO_COLETA $k $("$VENV/bin/python" -c "$_COLETA" "$BASE_RUN/junit$k.xml" "${lote[@]}") ${lote[*]}"
    vistos=$(cd "$BASE_RUN/w$k" && "$VENV/bin/python" -c "$_VISTOS" "$BASE_RUN/junit$k.xml" "${lote[@]}")
    echo "PORTAO_VISTOS $k $vistos"
    if { [ "$r" = 0 ] || [ "$r" = 5 ]; } && [ -n "$resumo" ]; then
      for a in "${lote[@]}"; do
        case " $vistos " in *" $a "*) continue;; esac
        ( cd "$BASE_RUN/w$k" && PYTHONPATH=. timeout 300 "$VENV/bin/python" -m pytest --co -q -p no:cacheprovider \
            -p no:randomly "$a" >"$BASE_RUN/co$k.log" 2>&1 )
        [ $? -eq 5 ] && grep -q "no tests collected" "$BASE_RUN/co$k.log" && echo "PORTAO_ZERO $k $a"
      done
    fi
  fi
  grep -E "^(FAILED|ERROR) " "$BASE_RUN/log$k" | sed 's/^/PORTAO_FALHA /'
  case "$r" in
    0|5) ;;
    124) final=1
         if [ -f "$BASE_RUN/parado$k" ]; then
           echo "PORTAO_FALHA lote $k: parado — log sem crescer por $(cat "$BASE_RUN/parado$k") s (abortado, não terminou)"
         else
           echo "PORTAO_FALHA lote $k: TETO de $TETO s estourado (não terminou)"
         fi
         { echo "falharam antes de morrer:"; grep -aE " (FAILED|ERROR) +\[" "$BASE_RUN/log$k" | tail -8; echo "último teste (o preso):"
           tail -6 "$BASE_RUN/log$k"; } | sed "s/^/PORTAO_LOG $k| /";;
    *) final=1; tail -40 "$BASE_RUN/log$k" | sed "s/^/PORTAO_LOG $k| /";;
  esac
done
echo "PORTAO_FIM rc=$final"
