#!/usr/bin/env bash
# Atualização SEMANAL de um nó (E17 manter; dono 27/11/2026: «uma vez por semana isso acontecesse sem eu precisar pedir»).
# Roda NO nó. Uso: tools/atualizar_no.sh <vm1|vm2|vm3|itcampo> [--simular | --so-reinicio]
#   --so-reinicio (todo dia): não atualiza nada, só reinicia se estiver pendente e der (a semanal costuma acabar depois
#   das 06h, fora da janela, e o reinício ficava sempre para o domingo seguinte)
#   1. apt: update + upgrade --with-new-pkgs (entra kernel novo, que pede pacote novo; nada é removido; não interativo, mantém config local); limpeza do que sobrou
#      (na VM-3, docker, postgres e nginx ficam: são os serviços da Aidea, do Coach e do corvo-nfse no ar)
#   2. Claude Code (CLI) e os programas de terceiros de config/programas.yaml (graphify, gitnexus, plugins…), com teste e
#      volta: tools/atualizar_programas.py
#   3. reinício SÓ se o kernel pedir (/var/run/reboot-required) e o nó não for o it-campo (lá o kernel é do Windows) nem a VM-3 (serviços no ar: o dono marca a hora):
#      só de madrugada e sem sessão do Claude Code ativa (tools/reinicio_seguro.sh; fora disso fica para a próxima rodada);
#      agendado para +2 min, DEPOIS de registrar o resultado — o motor devolve os jobs (parada não gasta tentativa) e
#      os serviços sobem sozinhos (systemd); a saúde do nó é conferida pelos sensores do E18 na volta.
# Não mexe: dependências Python dos venvs (só pelo lock com hashes, revisado), driver de GPU e Windows (do dono).
# Saída: uma linha `atualizar_no: {json}` (o efeito da rotina confere essa linha).
set -u
NO="${1:?nó: vm1|vm2|vm3|itcampo}"; MODO="${2:-}"
SIM=0; [ "$MODO" = "--simular" ] && SIM=1
SO_REINICIO=0; [ "$MODO" = "--so-reinicio" ] && SO_REINICIO=1
export DEBIAN_FRONTEND=noninteractive
if [ "$(id -u)" = "0" ]; then SU=""; else SU="sudo -n"; fi
USUARIO="${JFN_USUARIO_NO:-$(logname 2>/dev/null || echo "${SUDO_USER:-$USER}")}"
como_usuario(){ if [ "$(id -u)" = "0" ] && [ -n "$USUARIO" ] && [ "$USUARIO" != "root" ]; then su - "$USUARIO" -c "$*"; else bash -lc "$*"; fi; }
rodar(){ if [ $SIM = 1 ]; then echo "SIMULAR: $*" >&2; else eval "$@"; fi; }
ini=$(date +%s); erros=()

# 1) sistema
SEGURAR=""
if [ "$NO" = "vm3" ]; then
  prefs=$(mktemp); trap 'rm -f "$prefs"' EXIT
  printf 'Package: docker* containerd* runc postgresql* nginx* libnginx*\nPin: release *\nPin-Priority: -1\n' > "$prefs"; chmod 644 "$prefs"
  SEGURAR="-o Dir::Etc::Preferences=$prefs"
fi
if [ $SO_REINICIO = 0 ]; then
$SU apt-get update -qq >/dev/null 2>&1 || erros+=("apt update")
pend=$(apt list --upgradable 2>/dev/null | grep -vc "^Listing")
if [ "$pend" -gt 0 ]; then
  rodar "$SU apt-get $SEGURAR -y -qq -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef upgrade --with-new-pkgs >/dev/null 2>&1" \
    || erros+=("apt upgrade")
  rodar "$SU apt-get $SEGURAR -y -qq autoremove >/dev/null 2>&1" || true
fi
restam=$(apt list --upgradable 2>/dev/null | grep -vc "^Listing")

# 2) Claude Code (do usuário do nó). No it-campo o Claude Code é a instalação do WINDOWS (o `claude` do WSL é
#    o atalho do npm do Windows): quem atualiza é tools/atualizar_itcampo.sh, do lado Windows.
else pend=0; restam=0; fi

if [ $SO_REINICIO = 1 ]; then cc_antes="-"; cc_depois="-"
elif [ "$NO" = "itcampo" ]; then cc_antes="windows"; cc_depois="windows"; else
cc_antes=$(como_usuario "claude --version 2>/dev/null" | awk '{print $1}')
rodar "como_usuario 'claude update >/dev/null 2>&1'" || erros+=("claude update")
cc_depois=$(como_usuario "claude --version 2>/dev/null" | awk '{print $1}')
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
[ $SIM = 1 ] && modo="--ensaio" || modo="--aplicar"
(cd "$RAIZ" && timeout 4500 "$RAIZ/.venv/bin/python" -m tools.atualizar_programas --no "$NO" $modo) || erros+=("programas de terceiros (data/programas_$NO.json)")
fi

# 3) reinício só quando o kernel pede (nunca no it-campo: o kernel do WSL é do Windows)
decidir(){ JFN_SIMULAR=$SIM JFN_PROJETOS_CLAUDE="$CASA_NO/.claude/projects" JFN_PENDENTE_DESDE="$CASA_NO/.claude/.jfn_reinicio_pendente" \
  bash "$(dirname "$0")/reinicio_seguro.sh" "$@"; }
reinicio="nao_precisa"
if [ "$NO" = "itcampo" ]; then
  [ -f /var/run/reboot-required ] && reinicio="pendente_windows"
else
  CASA_NO=$(como_usuario 'echo $HOME')
  if [ "$NO" = "vm3" ]; then [ "$(decidir --marcar)" = "pendente" ] && reinicio="pendente_dono"
  else reinicio=$(decidir); fi
fi

erros_json=$(printf '%s\n' "${erros[@]:-}" | python3 -c 'import json,sys; print(json.dumps([l.strip() for l in sys.stdin if l.strip()], ensure_ascii=False))')
echo "atualizar_no: {\"no\": \"$NO\", \"simular\": $SIM, \"apt_pendentes\": $pend, \"apt_restam\": $restam, \"claude\": \"$cc_antes→$cc_depois\", \"reinicio\": \"$reinicio\", \"erros\": $erros_json, \"s\": $(( $(date +%s) - ini ))}"
if [ "$reinicio" = "agendado_+2min" ] && [ $SIM = 0 ]; then $SU shutdown -r +2 "atualização semanal do JFN (E17)" >/dev/null 2>&1; fi
[ ${#erros[@]} -eq 0 ]
