#!/bin/bash
# BACKUP OFF-BOX DIÁRIO do compliance.db pela PORTA ÚNICA de armazenamento (docs/ARMAZENAMENTO.md).
# Histórico: semanal → B2 com rclone avulso (auditoria 2026-06-18: 1,3 GB SEM backup); 24/11/2026 (decisão delegada,
# vault/refatoracao/decisoes-delegadas-infra-20261124.md): DIÁRIO, pela porta única (classe backup_db =
# insubstituível: Drive + 2ª cópia no 1º remoto grátis de `segunda_copia` que couber — o pré-voo recusa o que
# estouraria o grátis) e retenção pela porta (`armazenamento podar`).
#   snapshot consistente A QUENTE (API de backup do SQLite em lotes, não trava escritores) +
#   quick_check do snapshot + gzip → guardar (hash conferido em cada cópia ANTES de apagar o local) → podar.
# Retenção (cabe no grátis: ~1,7 GB por cópia em 24/11): Drive guarda as 7 mais novas; cada outro remoto, as 2 mais
# novas DELE. A poda não roda se o backup de hoje não cumpriu a política (o de ontem não some por causa de hoje).
# Os 3 semanais antigos em b2:jfn-backup-jorge/compliance/ (rclone avulso) ficam como estão até a O8.2 decidir.
# 25/11/2026: o .gz é cifrado com age para as chaves SSH das 3 máquinas antes de subir (tools/cifrar_backup.sh, que
# prova a volta por sha256 antes de apagar o claro): sobe compliance-AAAAMMDD-HHMMSS.db.gz.age.
# VM-safe: ionice idle + nice 19. Linha "✓ off-box: …compliance-AAAAMMDD-HHMMSS.db.gz.age" é o que o sensor
# backup.compliance_idade_h lê (compliance_agent/fluxo/sensores.py) — não mudar o formato.
set -uo pipefail
cd /home/ubuntu/JFN || exit 1
DB=data/compliance.db
PY=.venv/bin/python
export PYTHONPATH=.
TS=$(date +%Y%m%d-%H%M%S)
ARQ="$PWD/data/backups/compliance-$TS.db.gz"   # absoluto: o índice guarda o caminho como recebido (onde/obter)
PREFIXO="vm1/JFN/data/backups/compliance-"
MANTER_PRINCIPAL="${BACKUP_MANTER_PRINCIPAL:-7}"
MANTER_OUTROS="${BACKUP_MANTER_OUTROS:-2}"
# 15/12/2026 (dono: «isso não é pra acontecer» + «mais de 30 dias deve ir pro hd2»): a poda mandava ao lixo do Drive
# (que o Google apaga em 30 dias) backups sem outra cópia. Agora o Drive guarda tudo até 30 dias e, antes de sair dele,
# a geração vai ao HD2 com hash conferido; no HD2 nada é podado.
DIAS_PRINCIPAL="${BACKUP_DIAS_PRINCIPAL:-30}"
ARQUIVO="${BACKUP_ARQUIVO:-hd2}"
mkdir -p data/backups

# 1) integridade: quem confere é o quick_check da CÓPIA (passo 2) — página corrompida na base vem corrompida na cópia, e
# base corrompida não sobe. Conferir também a base viva era o mesmo trabalho duas vezes (45 min em 23/12/2026).

# o cadastro da Receita dos credores viaja nesta cópia até os nós que fazem a perícia; falhou, vai a tabela de ontem
$PY -m compliance_agent.receita_credor materializar || echo "[backup] receita_credor NÃO refeita: segue a anterior"

# sobra CRUA (.db) de tentativa que morreu no meio: a trava desta rotina garante que nenhuma está em uso. 22/12/2026: 7
# cópias de até 9,7 GB (44 GB) num dia levaram o disco da VM-1 a 84%
find "$PWD/data/backups" -maxdepth 1 -name 'compliance-20[0-9]*.db*' ! -name '*.gz*' -print -delete \
  | sed 's/^/[backup] sobra de tentativa interrompida removida: /'

# 2) snapshot a quente + quick_check do snapshot + gzip (a mesma função do `encher` da porta). A cópia de uma tentativa
# interrompida DEPOIS de pronta é reaproveitada: em 23/12/2026 a das 11h12 estava íntegra e tudo recomeçou às 12h01.
# A já CIFRADA (volta conferida pelo cifrar_backup.sh; a coleta dos nós já a recebeu) segue direto para o envio: em
# 25/12/2026 o HD2 demorou a responder e a repetição refez 1 h de retrato à toa.
CIFRADA=$(find "$PWD/data/backups" -maxdepth 1 -name 'compliance-20[0-9]*.db.gz.age' -mmin -720 | sort | tail -1)
if [ -n "$CIFRADA" ]; then
  ARQ="$CIFRADA"; TS=$(basename "$ARQ" .db.gz.age); TS="${TS#compliance-}"
  echo "[backup] cópia de $TS já cifrada: segue para o envio"
else
PRONTA=$(find "$PWD/data/backups" -maxdepth 1 -name 'compliance-20[0-9]*.db.gz' -mmin -720 | sort | tail -1)
if [ -n "$PRONTA" ] && ionice -c3 nice -n19 gzip -t "$PRONTA" 2>/dev/null; then
  ARQ="$PRONTA"; TS=$(basename "$ARQ" .db.gz); TS="${TS#compliance-}"
  echo "[backup] cópia de $TS já pronta e íntegra: segue dela"
elif ! ionice -c3 nice -n19 $PY -c "import sys; from pathlib import Path
from compliance_agent.armazenamento import snapshot_sqlite_gz
snapshot_sqlite_gz(Path(sys.argv[1]), Path(sys.argv[2]))" "$DB" "$ARQ"; then
  echo "[backup] ⛔ snapshot falhou"; rm -f "${ARQ%.gz}" "$ARQ"; exit 1
fi
rm -f "${ARQ%.gz}-shm" "${ARQ%.gz}-wal"    # sobras do quick_check do snapshot (o .db já virou .gz)
# snapshots locais de dias que não subiram: o de hoje os substitui (cada um tem ~1,7 GB de disco)
find "$PWD/data/backups" -maxdepth 1 -name 'compliance-*.db.gz*' ! -name "$(basename "$ARQ")" -print -delete \
  | sed 's/^/[backup] snapshot local antigo removido: /'

# 2a) a MESMA cópia consistente vira a fonte da coleta dos nós (E6/E9/E10/E11/E16 fora da VM-1): o .gz já conferido
# vai à VM-2 e ao it-campo, que conferem o md5, descompactam, conferem o tamanho e trocam atomicamente
# (compliance_agent/fluxo/fonte_coleta.py, 26/11/2026). Falha aqui NÃO derruba o backup: fica no log, e a cópia de
# cada nó vence em 48 h (o nó deixa de anunciar fonte_coleta → BLOQUEADO visível, nunca dado velho calado).
PUB=$(ionice -c3 nice -n15 timeout 7200 $PY -m compliance_agent.fluxo.fonte_coleta publicar "$ARQ" 2>&1); echo "[backup] ${PUB##*$'\n'}"

# 2b) cifra (age, 3 chaves SSH existentes) com a volta conferida; sem isso o backup não sobe (nunca em claro)
if ! CIF=$(tools/cifrar_backup.sh "$ARQ"); then
  echo "[backup] ⛔ cifragem falhou — snapshot local em claro mantido em $ARQ; nada subiu"; exit 1
fi
ARQ="$CIF"
fi

# 3) guardar pela porta única (2 provedores, hash conferido, só então apaga o local)
OUT=$(nice -n 15 timeout 10800 $PY -m compliance_agent.armazenamento guardar "$ARQ" --classe backup_db --apagar-local \
  --reserva-principal "$ARQUIVO")   # Drive recusou → o HD2 ocupa a vaga do principal nesta geração (dono 15/12)
RC=$?
echo "[backup] guardar rc=$RC $OUT"
DEST=$($PY -c "import json,sys
try:
    r = json.loads(sys.argv[1].strip().splitlines()[-1])
except (ValueError, IndexError):
    sys.exit(1)
ok = sorted(d for d, s in r['copias'].items() if s == 'ok')
print('+'.join(ok) if r.get('apagado') else '')" "$OUT")
if [ $RC -ne 0 ] || [ -z "$DEST" ]; then
  echo "[backup] ⚠️ política não cumprida (cópias acima) — snapshot local mantido em $ARQ; nada foi podado"
  exit 2
fi
echo "[backup] ✓ off-box: $DEST:$PREFIXO$TS.db.gz.age (porta única, cifrado)"

# 3b) o Google recusa o arquivo de 3 GB vindo do IP desta VM: o it-campo repassa do HD2 (sem efeito se o Drive já tem)
$PY -m compliance_agent.armazenamento repassar "$PREFIXO$TS.db.gz.age" 2>&1 | tail -1 | sed 's/^/[backup] repassar /'

# 4) retenção pela porta (a trava da mais nova está DENTRO do podar)
$PY -m compliance_agent.armazenamento podar --prefixo "$PREFIXO" --manter-principal "$MANTER_PRINCIPAL" \
  --manter-outros "$MANTER_OUTROS" --dias-principal "$DIAS_PRINCIPAL" --arquivo "$ARQUIVO" --aplicar | sed 's/^/[backup] podar /'
