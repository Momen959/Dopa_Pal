#!/usr/bin/env bash
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL must be set}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set}"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/dopapal}"
BACKUP_CRON_SCHEDULE="${BACKUP_CRON_SCHEDULE:-15 3 * * *}"
BACKUP_RUN_ON_START="${BACKUP_RUN_ON_START:-true}"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

# Export env vars for cron jobs cleanly without putting secrets in crontab text
printenv | grep -E '^(DATABASE_URL|BACKUP_ENCRYPTION_KEY|BACKUP_DIR|RETENTION_DAYS|PG[A-Z_]+)=' > /run/dopapal_backup.env
chmod 600 /run/dopapal_backup.env

cat > /etc/crontabs/root <<EOF
${BACKUP_CRON_SCHEDULE} /bin/bash -c 'set -a; source /run/dopapal_backup.env; set +a; /usr/local/bin/backup_postgres.sh' >> /var/log/dopapal-backup.log 2>&1
EOF

echo "[$(date -u +%FT%TZ)] Scheduled backup cron installed: ${BACKUP_CRON_SCHEDULE}"

if [ "${BACKUP_RUN_ON_START}" = "true" ]; then
  /usr/local/bin/backup_postgres.sh
fi

exec crond -f -l 6
