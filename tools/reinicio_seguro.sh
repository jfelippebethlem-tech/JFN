#!/usr/bin/env bash
# Decide se o nó pode reiniciar AGORA. Imprime: nao_precisa | agendado_+2min | adiado_fora_da_janela |
# adiado_coleta_ou_copia | adiado_sessao_ativa | adiado_sessao_em_uso
# 13/12/2026: a agenda ficou 8 h travada; ao destravar, a atualização de domingo 04h30 rodou às 07h27 e reiniciou a
# VM-1 com as sessões do Claude Code do dono abertas. Reinício só na madrugada (03h–05h59, hora de BRASÍLIA: a VM-2
# está em UTC e a janela pela hora local nunca abria para a rotina das 04h30) e sem sessão ativa (conversa gravada nos
# últimos 30 min). Pendente há mais de 14 dias (29/12/2026: a VM-1 sempre tem conversa gravada, inclusive as do motor),
# nem conversa nem sessão ocupada adiam mais (a de trabalho contínuo nunca fica ociosa; dono, 29/12: «essa sessao tem q
# reiniciar dps da vm reiniciar e vc continuar trabalhando» e «tem q ser automatico nas proximas vezes»): todas são
# registradas e reabertas depois do boot (tools/claude_atualizar_sessoes.sh). Só a que não dá para reabrir (fora do tmux) adia.
# Uso: reinicio_seguro.sh [--marcar]   (--marcar só anota desde quando está pendente)
MARCA="${JFN_MARCA_REINICIO:-/var/run/reboot-required}"
HORA="${JFN_HORA:-$(TZ=America/Sao_Paulo date +%H)}"
PROJETOS="${JFN_PROJETOS_CLAUDE:-$HOME/.claude/projects}"
ESTADO="${JFN_PENDENTE_DESDE:-$HOME/.claude/.jfn_reinicio_pendente}"
BOOT="${JFN_BOOT:-/boot}"
SIMULAR="${JFN_SIMULAR:-0}"
REGISTRAR="${JFN_REGISTRAR:-bash $(dirname "$0")/claude_atualizar_sessoes.sh --registrar}"
[ "$SIMULAR" = 1 ] && REGISTRAR="$REGISTRAR --simular"

# kernel instalado DEPOIS do boot e diferente do que roda também é pendência, mesmo sem a marca (se ele é anterior ao
# boot e não subiu, reiniciar de novo não resolve: seria um laço de reinícios)
kernel_novo(){
  local v ligado
  v=$(ls "$BOOT"/vmlinuz-* 2>/dev/null | sed 's#.*/vmlinuz-##' | sort -V | tail -1)
  [ -n "$v" ] && [ "$v" != "$(uname -r)" ] || return 1
  ligado=$(( $(date +%s) - $(cut -d. -f1 /proc/uptime) ))
  [ "$(stat -c %Z "$BOOT/vmlinuz-$v")" -gt "$ligado" ]
}
if [ ! -f "$MARCA" ] && ! kernel_novo; then [ "$SIMULAR" = 1 ] || rm -f "$ESTADO"; echo nao_precisa; exit 0; fi

# desde quando: a marca é regravada a cada pacote novo, então a 1ª vez vista neste boot fica anotada
boot_id=$(cat /proc/sys/kernel/random/boot_id)
desde=$(awk -v b="$boot_id" '$1==b{print $2}' "$ESTADO" 2>/dev/null)
if [ -z "$desde" ]; then
  desde=$(stat -c %Y "$MARCA" 2>/dev/null || date +%s)
  [ "$SIMULAR" = 1 ] || { mkdir -p "$(dirname "$ESTADO")" && echo "$boot_id $desde" > "$ESTADO"; }
fi
[ "${1:-}" = "--marcar" ] && { echo pendente; exit 0; }

h=$((10#$HORA))
if [ $h -lt 3 ] || [ $h -ge 6 ]; then echo adiado_fora_da_janela; exit 0; fi
# 29/12/2026: às 5h30 a coleta das 5h do SIAFE estaria no meio (sessão presa no servidor traz o aviso da SEFAZ), e a cópia do
# banco já terminou às 6h20. A rotina tenta 3 vezes na madrugada; aqui só não corta quem está trabalhando.
if pgrep -f -- "${JFN_NAO_CORTAR:-siafe_(runner|ob_orcamentaria|drenar|documento|recoletar|gd|contrato)|backup_compliance[.]sh}" >/dev/null; then
  echo adiado_coleta_ou_copia; exit 0
fi
if [ $(( $(date +%s) - desde )) -ge $(( ${JFN_ADIAR_MAX_DIAS:-14} * 86400 )) ]; then
  REGISTRAR="$REGISTRAR --mesmo-ocupadas"     # esperou o bastante: a sessão ocupada também é registrada e reaberta
elif [ -d "$PROJETOS" ] && [ -n "$(find "$PROJETOS" -name '*.jsonl' -mmin -30 -print -quit 2>/dev/null)" ]; then
  echo adiado_sessao_ativa; exit 0
fi
$REGISTRAR >&2 || { echo adiado_sessao_em_uso; exit 0; }
echo agendado_+2min
