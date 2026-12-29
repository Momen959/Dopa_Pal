#!/usr/bin/env bash
# DopaPal Verified Encrypted PostgreSQL Restore Script (NFR-ENC-04)
#
# Safety guarantees (never half-loads a corrupted dump):
# 1. Verifies the companion `.sha256` digest BEFORE decrypting.
# 2. Decrypts AES-256-CBC (PBKDF2) and decompresses gzip completely into a verified temp SQL file
#    BEFORE opening any connection to PostgreSQL.
# 3. Validates non-empty PostgreSQL dump header before executing.
# 4. Runs `psql -v ON_ERROR_STOP=1 --single-transaction` so any SQL error rolls back 100% atomically.

set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "Usage: $0 <backup_file.sql.gz.enc> <target_database_url>" >&2
  exit 2
fi

BACKUP_FILE="$1"
TARGET_DB_URL="$2"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set}"

if [ ! -f "${BACKUP_FILE}" ]; then
  echo "ERROR: Backup file does not exist: ${BACKUP_FILE}" >&2
  exit 1
fi

SHA_FILE="${BACKUP_FILE}.sha256"
if [ ! -f "${SHA_FILE}" ]; then
  echo "ERROR: Missing checksum file ${SHA_FILE}; refusing unverified restore." >&2
  exit 1
fi

# Gate 1: Verify SHA-256 checksum before decryption
echo "[$(date -u +%FT%TZ)] Verifying SHA-256 digest for ${BACKUP_FILE}..."
if ! (cd "$(dirname "${BACKUP_FILE}")" && sha256sum -c "$(basename "${SHA_FILE}")" >/dev/null 2>&1); then
  echo "ERROR: SHA-256 checksum mismatch on ${BACKUP_FILE}; refusing restore (target DB untouched)." >&2
  exit 1
fi

TMP_SQL="$(mktemp /tmp/dopapal_restore_XXXXXX.sql)"
cleanup() {
  rm -f "${TMP_SQL}"
}
trap cleanup EXIT

# Gate 2: Decrypt + decompress fully to temporary SQL BEFORE touching PostgreSQL
echo "[$(date -u +%FT%TZ)] Decrypting & verifying gzip stream..."
if ! openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_ENCRYPTION_KEY -in "${BACKUP_FILE}" \
  | gzip -dc > "${TMP_SQL}"; then
  echo "ERROR: Decryption or gzip verification failed on ${BACKUP_FILE}; refusing restore (target DB untouched)." >&2
  exit 1
fi

# Gate 3: Sanity check SQL payload is a genuine non-empty pg_dump
if [ ! -s "${TMP_SQL}" ] || ! head -n 20 "${TMP_SQL}" | grep -q "PostgreSQL database dump"; then
  echo "ERROR: Decrypted payload is not a valid PostgreSQL dump; refusing restore (target DB untouched)." >&2
  exit 1
fi

# Gate 4: Atomic single-transaction restore (all-or-nothing)
echo "[$(date -u +%FT%TZ)] Restoring verified SQL atomically into target database..."
psql "${TARGET_DB_URL}" -v ON_ERROR_STOP=1 --single-transaction -f "${TMP_SQL}" >/dev/null

echo "[$(date -u +%FT%TZ)] Verified restore completed cleanly."
