#!/usr/bin/env bash
# DopaPal Deployment Backup Scheduler Script (NFR-ENC-04)
# Runs an encrypted PostgreSQL backup (AES-256-CBC + PBKDF2) and prunes backups older than 30 days.
#
# Required environment variables in production deployment (outside the database):
#   DATABASE_URL           - PostgreSQL connection URI (e.g. postgresql://user:pass@host:5432/dopapal_db)
#   BACKUP_ENCRYPTION_KEY  - High-entropy symmetric secret held in deployment secret manager
#   BACKUP_DIR             - Target directory / mounted encrypted volume (default: /var/backups/dopapal)
#
# Example cron entry (daily at 03:15 UTC):
#   15 3 * * * /opt/dopapal/deploy/backup_postgres.sh >> /var/log/dopapal-backup.log 2>&1
#
# Note: On Supabase Pro managed Postgres, Point-in-Time Recovery (PITR) + daily encrypted backups
# supersede this script; retain 30-day expiry to align with FR-ACC-11 / NFR-ENC-04.

set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL must be set}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set outside the database}"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/dopapal}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/dopapal_${TIMESTAMP}.sql.gz.enc"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

echo "[$(date -u +%FT%TZ)] Starting encrypted PostgreSQL backup -> ${OUT_FILE}"
pg_dump "${DATABASE_URL}" --no-owner --no-privileges \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_ENCRYPTION_KEY -out "${OUT_FILE}"

chmod 600 "${OUT_FILE}"
sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"

# Enforce 30-day retention ceiling (NFR-ENC-04 / FR-ACC-11)
find "${BACKUP_DIR}" -type f \( -name "dopapal_*.sql.gz.enc" -o -name "dopapal_*.sql.gz.enc.sha256" \) -mtime +"${RETENTION_DAYS}" -delete

echo "[$(date -u +%FT%TZ)] Backup complete & >${RETENTION_DAYS}d archives pruned."
