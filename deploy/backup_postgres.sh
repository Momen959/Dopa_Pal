#!/usr/bin/env bash
# DopaPal Scheduled Encrypted PostgreSQL Backup Script (NFR-ENC-04)
# Writes atomic AES-256-CBC (PBKDF2-HMAC-SHA256, 200k iterations) encrypted dumps + SHA-256 digest
# and prunes backups strictly older than RETENTION_DAYS (default: 30 days).

set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL must be set}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set outside the database}"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/dopapal}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/dopapal_${TIMESTAMP}.sql.gz.enc"
TMP_FILE="${OUT_FILE}.tmp.$$"
TMP_SHA="${OUT_FILE}.sha256.tmp.$$"

cleanup() {
  rm -f "${TMP_FILE}" "${TMP_SHA}"
}
trap cleanup EXIT

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

echo "[$(date -u +%FT%TZ)] Starting encrypted PostgreSQL backup -> ${OUT_FILE}"
pg_dump "${DATABASE_URL}" --no-owner --no-privileges \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_ENCRYPTION_KEY -out "${TMP_FILE}"

chmod 600 "${TMP_FILE}"
(cd "${BACKUP_DIR}" && sha256sum "$(basename "${TMP_FILE}")" | sed "s|$(basename "${TMP_FILE}")|$(basename "${OUT_FILE}")|") > "${TMP_SHA}"
chmod 600 "${TMP_SHA}"

mv -f "${TMP_FILE}" "${OUT_FILE}"
mv -f "${TMP_SHA}" "${OUT_FILE}.sha256"

# Enforce 30-day retention ceiling (NFR-ENC-04 / FR-ACC-11):
# -mtime +30 removes files strictly older than 30 full days (e.g. 31-day-old deleted, 29-day-old survives).
find "${BACKUP_DIR}" -maxdepth 1 -type f \( -name "dopapal_*.sql.gz.enc" -o -name "dopapal_*.sql.gz.enc.sha256" \) -mtime +"${RETENTION_DAYS}" -print -delete

echo "[$(date -u +%FT%TZ)] Backup complete: ${OUT_FILE}"
