#!/usr/bin/env bash
# grafo_pos_commit.sh — manutenção dos grafos de navegação DEPOIS do commit, fora do caminho dele (O2.5, Esteira Única).
#
# POR QUE EXISTE. Medido em 24/11 (VM-1, load 7): `graphify update` leva 410 s e 2,7 GB de RAM, e o pre-commit o rodava
# SÍNCRONO sempre que o load de 1 min estava ≤ 4 no início do hook — com várias frentes commitando, o load oscila em
# torno de 4 e o commit levava >6 min. Compressão do snapshot do dia anterior (`zstd -19` de 54 MB): mais 98 s. Nenhum
# dos dois é CHECAGEM (não bloqueiam nada); são manutenção do índice que o graphify/agentes consultam.
#
# O QUE FAZ, lançado em 2º plano pelo post-commit (com JFN_PORTAO_V2=1 — ver tools/pre_commit_v2.sh):
#   1. graphify update no it-campo (24 fios, 19 GB): o código vem do COMMIT (espelho git do portão, ~/JFN-portao.git),
#      o graphify-out/ vai e volta por rsync. Sem o it-campo: na VM-1, nice/ionice, só com load < 4 (o mesmo critério
#      do hook antigo), senão fica para o próximo commit — dito no log, nunca calado.
#   2. a compressão dos snapshots antigos (tools/graphify_snapshots_comprimir.sh), com nice/ionice.
#   3. codegraph sync, se instalado (hoje não está na VM-1: `command -v` falha).
# Um por vez: commit que chega com outro rodando só marca "pendente" e o que roda faz mais uma volta (coalesce).
#
#   bash tools/grafo_pos_commit.sh            # o post-commit chama assim, com setsid/nohup
set -u
RAIZ="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
COMUM="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"     # graphify-out vive no checkout principal
LOG=/tmp/jfn-grafo-pos-commit.log
TRAVA=/tmp/jfn-grafo-pos-commit.lock
PENDENTE=/tmp/jfn-grafo-pos-commit.pendente
FEITO="$COMUM/graphify-out/.main_feito"      # sha do main que o grafo já reflete
export PATH="$HOME/.npm-global/bin:$HOME/.local/bin:$PATH"
exec 7>"$TRAVA"
if ! flock -n 7; then : > "$PENDENTE"; exit 0; fi
exec >>"$LOG" 2>&1

remoto() {   # graphify update no it-campo; 0 = feito
  local ref sha
  # 26/12/2026: ia o ramo de QUEM commitou; com 9 frentes o it-campo baixava o código e refazia o grafo a cada commit, na
  # mesma trava do portão, e o grafo principal ficava com o conteúdo de um ramo. É só o main, e só quando ele andou.
  ref=refs/heads/main
  sha="$(git -C "$RAIZ" rev-parse "$ref")" || return 1
  [ "$(cat "$FEITO" 2>/dev/null)" = "$sha" ] && { echo "grafo já é do main ${sha:0:8}"; return 0; }
  timeout 1800 ssh -o BatchMode=yes -o ConnectTimeout=10 it-campo 'wsl -d Ubuntu bash -s' <<EOF
set -e
export PATH=\$HOME/.local/bin:\$PATH
command -v graphify >/dev/null || { echo "graphify ausente no it-campo (uv tool install graphifyy@latest)"; exit 2; }
M=\$HOME/JFN-portao.git; D=\$HOME/jfn-graphify/arvore
[ -d \$M ] || git init -q --bare \$M
( flock -w 900 8; git --git-dir=\$M fetch -q --depth=1 ssh://vm1-ts$COMUM $ref
  git --git-dir=\$M cat-file -e $sha^{commit}
  [ -d \$D ] || git --git-dir=\$M worktree add -q --detach -f \$D $sha
  git -C \$D checkout -q --detach -f $sha ) 8>\$M/.portao.lock
rsync -a --delete vm1-ts:$COMUM/graphify-out/ \$D/graphify-out/
nice -n 10 graphify update \$D >/tmp/jfn-graphify-update.log 2>&1 \
  || grep -q "Refusing to overwrite" /tmp/jfn-graphify-update.log || { tail -5 /tmp/jfn-graphify-update.log; exit 3; }
rsync -a \$D/graphify-out/ vm1-ts:$COMUM/graphify-out/
echo "graphify no it-campo ok ($sha)"
EOF
  local rc=$?; [ $rc = 0 ] && echo "$sha" > "$FEITO"; return $rc
}

while :; do
  rm -f "$PENDENTE"
  echo "=== $(date '+%F %T') $(git -C "$RAIZ" rev-parse --short HEAD)"
  if ! remoto; then
    # 25/12/2026: a volta local (nice 19) levou 85 min e pôs a fila de CPU da VM-1 em 90%; pausada, 36%. O governador lê essa
    # fila e parava de lançar rotinas. São 2 vCPU: sem o it-campo o grafo espera o próximo commit.
    echo "it-campo não fez — graphify ADIADO para o próximo commit"
  fi
  [ -x "$COMUM/tools/graphify_snapshots_comprimir.sh" ] && nice -n 19 ionice -c3 bash "$COMUM/tools/graphify_snapshots_comprimir.sh" "$COMUM"
  command -v codegraph >/dev/null && nice -n 19 codegraph sync -q "$COMUM"
  [ -e "$PENDENTE" ] || break
done
exit 0
