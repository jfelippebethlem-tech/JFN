#!/usr/bin/env bash
# Decide se o nó pode reiniciar AGORA. Imprime: nao_precisa | agendado_+2min | adiado_fora_da_janela | adiado_sessao_ativa
# 13/12/2026: a agenda ficou 8 h travada; ao destravar, a atualização de domingo 04h30 rodou às 07h27 e reiniciou a
# VM-1 com as sessões do Claude Code do dono abertas. Reinício só na madrugada (03h–05h59) e sem sessão ativa
# (conversa gravada nos últimos 30 min). Adiado não se perde: a marca do kernel fica e a próxima rodada reinicia.
MARCA="${JFN_MARCA_REINICIO:-/var/run/reboot-required}"
HORA="${JFN_HORA:-$(date +%H)}"
PROJETOS="${JFN_PROJETOS_CLAUDE:-$HOME/.claude/projects}"
[ -f "$MARCA" ] || { echo nao_precisa; exit 0; }
h=$((10#$HORA))
if [ $h -lt 3 ] || [ $h -ge 6 ]; then echo adiado_fora_da_janela; exit 0; fi
if [ -d "$PROJETOS" ] && [ -n "$(find "$PROJETOS" -name '*.jsonl' -mmin -30 -print -quit 2>/dev/null)" ]; then
  echo adiado_sessao_ativa; exit 0
fi
echo agendado_+2min
