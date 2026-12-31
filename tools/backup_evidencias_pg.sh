#!/usr/bin/env bash
# Backup noturno do banco da plataforma de evidências (PostgreSQL da VM-2, banco jfn_evidencias) — Fase 3 (23/11/2026).
# pg_dump formato custom na VM-2 → arquivo na VM-1 → porta única de armazenamento (classe backup_db = insubstituível:
# Drive + 2ª cópia num remoto grátis; hash conferido antes de apagar o local). Sem binário novo, sem nuvem paga.
# Restauração: age -d -i ~/.ssh/id_ed25519 <arquivo>.age > <arquivo>; pg_restore -d jfn_evidencias <arquivo>
# (ver deploy/vm2/postgres/restaurar_teste.sh). Argumento `brain` = banco do segundo cérebro (24/12/2026: não tinha cópia).
# 25/11/2026: cifrado com age (tools/cifrar_backup.sh) antes de subir.
set -u
cd /home/ubuntu/JFN || exit 1
case "${1:-evidencias}" in
  evidencias) banco=jfn_evidencias; nome=evidencias_pg ;;
  brain) banco=brain; nome=cerebro_pg ;;
  *) echo "banco desconhecido: $1"; exit 2 ;;
esac
mkdir -p data/backups
arq="data/backups/${nome}_$(date +%Y%m%d).dump"
# 31/12/2026: a base foi a 34 GB e o teto de 30 min cortou a cópia (20 min na véspera)
if ! timeout 5400 ssh -o BatchMode=yes -o ConnectTimeout=20 vm2-ts \
     "sudo -n -u postgres pg_dump -Fc -d $banco" > "$arq.tmp"; then
  echo "$(date '+%F %T') pg_dump falhou — backup NÃO feito (o anterior segue no armazenamento)"; rm -f "$arq.tmp"; exit 1
fi
[ -s "$arq.tmp" ] || { echo "$(date '+%F %T') dump vazio — backup NÃO feito"; rm -f "$arq.tmp"; exit 1; }
mv "$arq.tmp" "$arq"
echo "$(date '+%F %T') dump ok: $(stat -c %s "$arq") bytes"
if ! arq=$(tools/cifrar_backup.sh "$arq"); then
  echo "$(date '+%F %T') cifragem falhou — backup NÃO subiu (o dump em claro fica só no disco local)"; exit 1
fi
PYTHONPATH=. nice -n 15 timeout 3600 .venv/bin/python -m compliance_agent.armazenamento guardar "$arq" \
  --classe backup_db --apagar-local
rc=$?
echo "$(date '+%F %T') armazenamento rc=$rc"
exit $rc
