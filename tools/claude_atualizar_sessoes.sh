#!/usr/bin/env bash
# REGRA (dono, 27/11/2026): «deixar os Claudes atualizados tem que ser regra em todas as máquinas». O executável do
# Claude Code se atualiza sozinho, mas o PROCESSO segue na versão velha (exe «(deleted)») até reiniciar. Esta rotina
# (E17, a cada 15 min) reinicia o que está DESATUALIZADO e OCIOSO, e retoma:
#   · remote-control (laço ~/bin/claude-rc): encerra só se não tem sessão filha aberta; o laço religa em 15 s.
#   · sessão interativa no tmux (`claude --resume <id>`): ociosa = transcrição parada há OCIOSO_MIN, nenhuma tarefa em
#     2º plano (shell filho vivo) e a tela sem «esc to interrupt». Então /exit, religa com `--resume <mesmo id>` (o
#     contexto volta) e manda o aviso para retomar pela RETOMADA.
#   · sessão filha do remote-control (`--print --sdk-url`): não mexe (é do celular; termina sozinha).
# REINÍCIO DA MÁQUINA (29/12/2026): sessão no tmux não volta sozinha. `--registrar` anota as interativas abertas antes do
# reinício (tools/reinicio_seguro.sh chama); sai com 1 se alguma está em uso ou não dá para retomar. A primeira rodada
# depois do boot (ou `--retomar`) as reabre com `--resume`.
# Uso: tools/claude_atualizar_sessoes.sh [--simular | --registrar [--simular] [--mesmo-ocupadas] | --retomar]
# Saída: `claude_sessoes: {json}`
set -u
SIM=0; MODO=""; FORCAR=0
for a in "$@"; do case "$a" in --simular) SIM=1 ;; --registrar|--retomar) MODO="${a#--}" ;; --mesmo-ocupadas) FORCAR=1 ;; esac; done
REGISTRO="$HOME/.claude/.jfn_sessoes_reinicio.json"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"   # systemd-run --user
OCIOSO_MIN="${CLAUDE_OCIOSO_MIN:-30}"
AVISO="Sessão reiniciada automaticamente para atualizar o Claude Code (regra do dono: Claudes sempre atualizados). Retome de onde parou: leia ~/vault/RETOMADA.md e continue as tarefas e o objetivo que estavam em andamento."
acoes=(); esperando=()
eh_claude(){ case "$(basename "$(readlink "/proc/$1/exe" 2>/dev/null)")" in claude*) return 0;; esac; return 1; }
desatualizado(){ readlink "/proc/$1/exe" 2>/dev/null | grep -q "(deleted)"; }
cmd_de(){ tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null; }
descendentes(){ local f; for f in $(pgrep -P "$1"); do echo "$f"; descendentes "$f"; done; }
# o servidor MCP lançado por `sh -c …-mcp` vive junto com a sessão: não é tarefa (29/12: com ele, sessão nunca era ociosa)
tem_tarefa(){ local d c; for d in $(descendentes "$1"); do c=$(cat "/proc/$d/comm" 2>/dev/null); case "$(cmd_de "$d")" in "sh -c "*-mcp*) continue ;; esac; case "$c" in bash|sh|zsh|timeout) return 0;; esac; done; return 1; }
painel_de(){ local p=$1 a; while [ -n "$p" ] && [ "$p" != 1 ]; do a=$(tmux list-panes -a -F "#{pane_pid} #{pane_id}" 2>/dev/null | awk -v x="$p" '$1==x{print $2}'); [ -n "$a" ] && { echo "$a"; return; }; p=$(ps -o ppid= -p "$p" | xargs); done; }
# a sessão RETOMADA grava num arquivo NOVO (outro id) que carrega a cadeia — o id a retomar é a transcrição mais nova
# entre a de lançamento e as que a mencionam (27/11: retomar o id de lançamento voltaria à conversa de dias atrás)
id_atual(){ local id=$1 f melhor="" t=0 m; for f in "$HOME"/.claude/projects/*/"$id".jsonl $(grep -l -- "$id" "$HOME"/.claude/projects/*/*.jsonl 2>/dev/null); do
  [ -f "$f" ] || continue; m=$(stat -c %Y "$f"); [ "$m" -gt "$t" ] && { t=$m; melhor=$(basename "$f" .jsonl); }; done; echo "$melhor"; }
log(){ if [ $SIM = 1 ]; then echo "SIMULAR: $*" >&2; fi; }

j(){ printf '%s\n' "$@" | python3 -c 'import json,sys; print(json.dumps([l.strip() for l in sys.stdin if l.strip()], ensure_ascii=False))'; }
# só as opções que se repetem na retomada (o resto da linha de comando pode ser o prompt inicial)
flags_de(){ tr '\0' '\n' < "/proc/$1/cmdline" 2>/dev/null | awk '
  pega{ if ($0 ~ /^[A-Za-z0-9._\[\]-]+$/) printf " %s %s", pega, $0; pega=""; next }
  $0=="--dangerously-skip-permissions"{ printf " %s", $0 }
  $0=="--model" || $0=="--permission-mode"{ pega=$0 }'; }
# motivo pelo qual NÃO se pode encerrar agora (vazio = ociosa)
ocupada(){ local p=$1 pane=$2 idade
  # ociosidade pela ATIVIDADE do painel (a tela redesenha enquanto trabalha), não pelo arquivo
  idade=$(( ( $(date +%s) - $(tmux display-message -p -t "$pane" "#{window_activity}") ) / 60 ))
  if [ "$idade" -lt "$OCIOSO_MIN" ]; then echo "ativa_ha_${idade}min"
  elif tem_tarefa "$p"; then echo "tarefa_em_2o_plano"
  elif tmux capture-pane -p -t "$pane" 2>/dev/null | tail -5 | grep -qi "esc to interrupt"; then echo "trabalhando_na_tela"; fi; }

# sessões interativas vivas, pelo registro do próprio Claude Code (~/.claude/sessions/<pid>.json)
registrar(){
  local f p id cwd estado pane nome motivo linhas=() presas=()
  for f in "$HOME"/.claude/sessions/*.json; do
    [ -f "$f" ] || continue
    IFS=$'\t' read -r p id cwd estado < <(python3 -c 'import json,sys
d=json.load(open(sys.argv[1]))
if d.get("kind")=="interactive" and d.get("entrypoint")=="cli": print(d["pid"],d["sessionId"],d.get("cwd") or "-",d.get("status") or "-",sep="\t")' "$f" 2>/dev/null)
    [ -n "${p:-}" ] && eh_claude "$p" || continue
    case " $(cmd_de "$p")" in *" -p "*|*" --print "*) continue ;; esac
    pane=$(painel_de "$p")
    if [ -z "$pane" ]; then presas+=("sessao:${id:0:8}:fora_do_tmux"); continue; fi
    motivo=$(ocupada "$p" "$pane"); [ -z "$motivo" ] && [ "$estado" = "busy" ] && motivo="ocupada"
    [ -n "$motivo" ] && [ $FORCAR = 0 ] && presas+=("sessao:${id:0:8}:$motivo")
    nome=$(tmux display-message -p -t "$pane" "#{session_name}")
    linhas+=("$id"$'\t'"$nome"$'\t'"$cwd"$'\t'"$(flags_de "$p")")
  done
  if [ $SIM = 0 ] && [ ${#presas[@]} -eq 0 ]; then
    mkdir -p "$(dirname "$REGISTRO")"
    printf '%s\n' "${linhas[@]:-}" | python3 -c 'import json,sys,time
s=[dict(zip(("id","tmux","cwd","flags"),l.rstrip("\n").split("\t"))) for l in sys.stdin if l.strip()]
json.dump({"boot_id":sys.argv[1],"em":time.time(),"sessoes":s},open(sys.argv[2],"w"))' "$(boot_id)" "$REGISTRO"
  fi
  echo "claude_sessoes: {\"no\": \"$(hostname)\", \"modo\": \"registrar\", \"simular\": $SIM, \"registradas\": ${#linhas[@]}, \"esperando\": $(j "${presas[@]:-}")}"
  [ ${#presas[@]} -eq 0 ]
}
boot_id(){ echo "${JFN_BOOT_ID:-$(cat /proc/sys/kernel/random/boot_id)}"; }

# Pergunta «Trust this folder?». Dono, 29/12/2026: «1 sim», para responder «sim» SÓ na pasta pessoal; em qualquer outra a
# pergunta fica na tela para ele. Só dá Enter depois de ver o cursor no «Yes». Sai com 1 se a pergunta continua aberta.
confiar_na_pessoal(){
  local alvo="=$1:" tela
  tela=$(tmux capture-pane -p -t "$alvo" 2>/dev/null)
  grep -q "Trust this folder" <<< "$tela" || return 0
  [ "$(readlink -f "$2")" = "$(readlink -f "$HOME")" ] || return 1
  grep -q "❯ *Yes, I trust" <<< "$tela" || { tmux send-keys -t "$alvo" Down; sleep 1; }
  tmux capture-pane -p -t "$alvo" 2>/dev/null | grep -q "❯ *Yes, I trust" || return 1
  tmux send-keys -t "$alvo" Enter; sleep "${JFN_ESPERA_CONFIANCA:-20}"
  ! tmux capture-pane -p -t "$alvo" 2>/dev/null | grep -q "Trust this folder"
}

# depois do boot: reabre o que foi registrado. Registro feito mais de 30 min antes deste boot é velho (reinício
# cancelado e máquina reiniciada dias depois) e não reabre nada.
retomar(){
  [ -f "$REGISTRO" ] || return 0
  local id nome cwd flags n=0 claude scope=()
  # o motor parte do systemd sem os caminhos do usuário: a sessão reaberta não achava `uv` nem `gitnexus` (29/12/2026)
  local caminho="$HOME/.local/bin:$HOME/.npm-global/bin:$PATH"
  claude=$(PATH="$caminho" command -v claude || echo "$HOME/.npm-global/bin/claude")
  # o servidor tmux nasce num escopo próprio: dentro do escopo do job do motor ele morreria junto com o job
  if ! tmux list-sessions >/dev/null 2>&1 && command -v systemd-run >/dev/null; then scope=(systemd-run --user --scope --quiet); fi
  while IFS=$'\t' read -r id nome cwd flags; do
    [[ "$id" =~ ^[0-9a-f-]{36}$ ]] || continue
    log "tmux $nome: claude --resume $id $flags"
    if [ $SIM = 0 ]; then
      tmux has-session -t "=$nome" 2>/dev/null && nome="$nome-retomada-${id:0:4}"
      [ -d "$cwd" ] || cwd="$HOME"
      "${scope[@]}" tmux new-session -d -s "$nome" -c "$cwd" "env PATH='$caminho' $claude --resume $id $flags" || continue
      scope=()
      sleep "${JFN_ESPERA_RETOMADA:-25}"
      if ! confiar_na_pessoal "$nome" "$cwd"; then
        esperando+=("sessao:${id:0:8}:pergunta_de_confianca_na_tela"); continue
      fi
      tmux send-keys -t "=$nome:" "$AVISO" Enter
    fi
    n=$((n+1))
  done < <(python3 -c 'import json,sys,time
d=json.load(open(sys.argv[1])); ligado=time.time()-float(open("/proc/uptime").read().split()[0])
if d["boot_id"]!=sys.argv[2] and ligado-d["em"]<1800:
    for s in d["sessoes"]: print(s["id"],s["tmux"],s["cwd"],s.get("flags","").strip(),sep="\t")' "$REGISTRO" "$(boot_id)" 2>/dev/null)
  # mesmo boot: o reinício ainda não aconteceu, o registro fica
  if [ $SIM = 0 ] && ! grep -q "$(boot_id)" "$REGISTRO"; then mv -f "$REGISTRO" "$REGISTRO.feito"; fi
  [ $n -gt 0 ] && acoes+=("reinicio:$n:sessoes_reabertas")
  return 0
}
case "$MODO" in
  registrar) registrar; exit $? ;;
  retomar) retomar; echo "claude_sessoes: {\"no\": \"$(hostname)\", \"modo\": \"retomar\", \"simular\": $SIM, \"acoes\": $(j "${acoes[@]:-}"), \"esperando\": $(j "${esperando[@]:-}")}"; exit 0 ;;
esac
retomar
# o EXECUTÁVEL também tem de estar no último (na VM-2 a instalação é por npm e não se atualiza sozinha): a cada 6 h
CARIMBO="$HOME/.claude/.jfn_claude_update"
if [ $SIM = 0 ] && [ -z "$(find "$CARIMBO" -mmin -360 2>/dev/null)" ]; then
  timeout 600 claude update >/dev/null 2>&1 && acoes+=("executavel:atualizado_ou_ja_no_ultimo"); touch "$CARIMBO"
fi
for p in $(pgrep -u "$(id -u)" -f "claude"); do
  eh_claude "$p" || continue
  desatualizado "$p" || continue
  c=$(cmd_de "$p")
  case "$c" in
    *"--print"*"--sdk-url"*) continue ;;                                           # filha do remote-control
    *"remote-control"*)
      filhas=$(for d in $(descendentes "$p"); do eh_claude "$d" && echo "$d"; done)
      if [ -n "$filhas" ]; then
        # sessão do celular parada: nenhuma transcrição da máquina mudou em FILHA_OCIOSA_MIN → encerra a parte LOCAL
        # (a sessão fica na nuvem e se retoma pelo app); o daemon reinicia na rodada seguinte, já atualizado
        recente=$(find "$HOME"/.claude/projects -name '*.jsonl' -mmin -"${FILHA_OCIOSA_MIN:-120}" 2>/dev/null | head -1)
        if [ -z "$recente" ]; then
          log "kill filhas $filhas (sessão do celular parada há ≥ ${FILHA_OCIOSA_MIN:-120} min)"
          [ $SIM = 0 ] && kill $filhas; acoes+=("rc:$p:filha_ociosa_encerrada")
        else esperando+=("rc:$p:sessao_filha_ativa"); fi
        continue
      fi
      log "kill $p (remote-control desatualizado, sem sessão filha; o laço religa)"
      [ $SIM = 0 ] && kill "$p"; acoes+=("rc:$p:reiniciado") ;;
    *"--resume "*)
      lanc=$(echo "$c" | grep -oE -- "--resume [0-9a-f-]{36}" | awk '{print $2}')
      id=$(id_atual "$lanc"); pane=$(painel_de "$p")
      [ -z "$pane" ] || [ -z "$id" ] && { esperando+=("sessao:$p:sem_painel_ou_transcricao"); continue; }
      motivo=$(ocupada "$p" "$pane")
      if [ -n "$motivo" ]; then esperando+=("sessao:${id:0:8}:$motivo"); continue; fi
      flags=$(flags_de "$p")
      log "tmux $pane: /exit; claude --resume $id$flags; aviso de retomada"
      if [ $SIM = 0 ]; then
        sessao=$(tmux display-message -p -t "$pane" "#{session_name}")
        tmux send-keys -t "$pane" "/exit" Enter
        for _ in $(seq 1 30); do kill -0 "$p" 2>/dev/null || break; sleep 2; done
        kill -0 "$p" 2>/dev/null && kill "$p"
        sleep 2
        if tmux list-panes -a -F "#{pane_id}" | grep -qx "$pane"; then
          tmux respawn-pane -k -t "$pane" "claude --resume $id$flags"
        else
          pane=$(tmux new-window -d -P -F "#{pane_id}" -t "$sessao" -c "$HOME" "claude --resume $id$flags")
        fi
        sleep 25
        tmux send-keys -t "$pane" "$AVISO" Enter
      fi
      acoes+=("sessao:${id:0:8}:reiniciada") ;;
    *) esperando+=("outro:$p:sem_regra") ;;
  esac
done
echo "claude_sessoes: {\"no\": \"$(hostname)\", \"simular\": $SIM, \"versao_instalada\": \"$(claude --version 2>/dev/null | awk '{print $1}')\", \"acoes\": $(j "${acoes[@]:-}"), \"esperando\": $(j "${esperando[@]:-}")}"
