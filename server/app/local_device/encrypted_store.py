"""AES-256-GCM Encrypted Device Database for Local Storage Mode (FR-ACC-07, FR-ACC-09, FR-ACC-13, NFR-ENC-03).

Wire format on disk (`account_<id>.dpdb`):
  - Magic header: `b"DPDBENC1"` (8 bytes)
  - Nonce:        12-byte CSPRNG nonce (fresh on every write)
  - Ciphertext:   AES-256-GCM encrypted SQLite database binary image (`sqlite3.Connection.serialize()`) + 16-byte tag
  - AAD:          `b"dopapal-local-db-v1:account:<account_id>"`

Guarantees:
1. Plaintext SQLite bytes NEVER touch disk (`sqlite3` operates strictly in `:memory:` and serializes to AES-GCM).
2. Key comes ONLY from `PlatformKeystore` (OS DPAPI / Keychain / Secret Service). Never passed over HTTP,
   never stored in PostgreSQL, config files, logs, or exports.
3. Missing or unreadable keystore key -> HARD REFUSAL (`LocalKeyMissingError`). Wrong key, tampered file, or
   unencrypted plaintext SQLite file -> HARD REFUSAL (`LocalStoreDecryptionError`). ZERO plaintext fallback!
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
from typing import Any, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import create_engine, delete, insert, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.local_device.platform_keystore import (
    PlatformKeystore,
    PlatformKeystoreError,
    PlatformKeystoreMissingError,
)
from app.services.storage_manifest import (
    PERSON_DATA_TABLE_SPECS,
    PERSON_DATA_TABLES,
    canonicalize_row,
    compute_dataset_verification,
    insert_person_data_into_db,
)

DPDB_MAGIC = b"DPDBENC1"
DPDB_NONCE_LEN = 12
DPDB_MIN_DISK_OVERHEAD_BYTES = 2 * 1024 * 1024  # 2 MiB headroom above payload size


class LocalStoreError(Exception):
    """Base error for encrypted local device store."""


class LocalKeyMissingError(LocalStoreError):
    """Raised when the platform keystore key cannot be retrieved; refuses to open without plaintext fallback."""


class LocalStoreDecryptionError(LocalStoreError):
    """Raised when the local database cannot be decrypted/authenticated or is unencrypted plaintext."""


class InsufficientDeviceSpaceError(LocalStoreError):
    """Raised when the destination volume lacks sufficient free disk space before starting a move."""


def default_local_store_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "DopaPal" / "local_stores"
    return Path.home() / ".local" / "share" / "dopapal" / "local_stores"


def _aad_for_account(account_id: int) -> bytes:
    return f"dopapal-local-db-v1:account:{int(account_id)}".encode("utf-8")


def encrypt_sqlite_bytes(raw_sqlite: bytes, key: bytes, account_id: int) -> bytes:
    """Encrypt an in-memory SQLite binary image with AES-256-GCM + account-bound AAD."""
    nonce = secrets.token_bytes(DPDB_NONCE_LEN)
    aes = AESGCM(key)
    ct = aes.encrypt(nonce, raw_sqlite, _aad_for_account(account_id))
    return DPDB_MAGIC + nonce + ct


def decrypt_sqlite_bytes(blob: bytes, key: bytes, account_id: int) -> bytes:
    """Decrypt & authenticate a `.dpdb` blob. Refuses plaintext SQLite or tampered blobs unconditionally."""
    if blob.startswith(b"SQLite format 3"):
        raise LocalStoreDecryptionError(
            "Refusing to open unencrypted SQLite file; local mode requires AES-256-GCM encryption at rest."
        )
    if len(blob) < len(DPDB_MAGIC) + DPDB_NONCE_LEN + 16 or not blob.startswith(DPDB_MAGIC):
        raise LocalStoreDecryptionError(
            "Local encrypted database header is invalid or corrupted; refusing plaintext fallback."
        )
    nonce = blob[len(DPDB_MAGIC) : len(DPDB_MAGIC) + DPDB_NONCE_LEN]
    ciphertext = blob[len(DPDB_MAGIC) + DPDB_NONCE_LEN :]
    aes = AESGCM(key)
    try:
        return aes.decrypt(nonce, ciphertext, _aad_for_account(account_id))
    except InvalidTag as exc:
        raise LocalStoreDecryptionError(
            "Local encrypted database decryption failed (wrong key or tampered data); refusing to open."
        ) from exc


def _create_person_data_tables(conn: sqlite3.Connection) -> None:
    """Create the exact 31 person-data tables inside an in-memory SQLite connection (no server-only tables)."""
    # Ensure server-only parent table metadata (`users`, `integration_tokens`, `orb_devices`) is registered
    # on `Base.metadata` so SQLAlchemy FK reflection succeeds even in standalone scripts.
    from app.models import integration as _m_int, orb as _m_orb, user as _m_user  # noqa: F401

    engine = create_engine("sqlite://", creator=lambda: conn, poolclass=StaticPool)
    # Build ONLY person-data tables; keep foreign_keys=OFF inside isolated local store because
    # server-only parent rows (`users`, `integration_tokens`) live on the server, not in the device DB.
    tables_to_create = [spec.model.__table__ for spec in PERSON_DATA_TABLE_SPECS]
    Base.metadata.create_all(bind=engine, tables=tables_to_create)
    engine.dispose(close=False)


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    with open(tmp_path, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, target_path)


class LocalEncryptedStore:
    """Per-account AES-256-GCM encrypted SQLite device store backed by `PlatformKeystore`."""

    def __init__(
        self,
        account_id: int,
        *,
        store_dir: Optional[Path] = None,
        keystore: Optional[PlatformKeystore] = None,
    ) -> None:
        self.account_id = int(account_id)
        self.store_dir = Path(store_dir) if store_dir is not None else default_local_store_dir()
        self.keystore = keystore if keystore is not None else PlatformKeystore()
        self.db_path = self.store_dir / f"account_{self.account_id}.dpdb"
        self.staging_path = self.store_dir / f"account_{self.account_id}.dpdb.staging"
        self.journal_path = self.store_dir / f"account_{self.account_id}.move_journal.json"

    def exists(self) -> bool:
        return self.db_path.exists()

    def check_free_space(self, required_bytes: int) -> dict[str, int]:
        """Refuse a move/write when the destination volume lacks space instead of starting it."""
        self.store_dir.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(self.store_dir)
        needed = max(DPDB_MIN_DISK_OVERHEAD_BYTES, int(required_bytes) * 2 + DPDB_MIN_DISK_OVERHEAD_BYTES)
        if usage.free < needed:
            raise InsufficientDeviceSpaceError(
                f"Insufficient free space on device storage ({usage.free} bytes free, {needed} bytes required)."
            )
        return {"free_bytes": int(usage.free), "required_bytes": int(needed)}

    def initialize_empty(self) -> dict[str, Any]:
        """Create a brand-new encrypted empty local database with a fresh platform-keystore key."""
        self.check_free_space(1024 * 1024)
        key = self.keystore.get_or_create_key(self.account_id)
        conn = sqlite3.connect(":memory:")
        try:
            _create_person_data_tables(conn)
            raw_bytes = conn.serialize()
        finally:
            conn.close()
        encrypted = encrypt_sqlite_bytes(raw_bytes, key, self.account_id)
        _atomic_write_bytes(self.db_path, encrypted)
        return {
            "initialized": True,
            "account_id": self.account_id,
            "path": str(self.db_path),
            "cipher": "AES-256-GCM",
            "keystore_backend": self.keystore.backend_name,
        }

    def _open_decrypted_connection(self, path: Optional[Path] = None) -> tuple[sqlite3.Connection, bytes]:
        """Open & authenticate the encrypted DB file into `:memory:`. Refuses hard if key is missing."""
        target = path or self.db_path
        if not target.exists():
            raise LocalStoreError(f"Local encrypted database does not exist at {target}.")

        try:
            key = self.keystore.retrieve_key(self.account_id)
        except PlatformKeystoreMissingError as exc:
            raise LocalKeyMissingError(
                "Refusing to open local encrypted database: encryption key could not be retrieved "
                "from the platform keystore. No plaintext fallback is permitted; restore from your export file."
            ) from exc
        except PlatformKeystoreError as exc:
            raise LocalKeyMissingError(f"Platform keystore error: {exc}") from exc

        encrypted = target.read_bytes()
        raw_sqlite = decrypt_sqlite_bytes(encrypted, key, self.account_id)
        conn = sqlite3.connect(":memory:")
        try:
            conn.deserialize(raw_sqlite)
        except Exception as exc:
            conn.close()
            raise LocalStoreDecryptionError(f"Decrypted payload is not a valid SQLite database: {exc}") from exc
        return conn, key

    def _save_connection(self, conn: sqlite3.Connection, key: bytes, target: Optional[Path] = None) -> None:
        raw_bytes = conn.serialize()
        encrypted = encrypt_sqlite_bytes(raw_bytes, key, self.account_id)
        _atomic_write_bytes(target or self.db_path, encrypted)

    def open_session_and_mutate(self, fn) -> Any:
        """Open the encrypted store into memory, run `fn(Session)`, and persist atomically back to `.dpdb`."""
        conn, key = self._open_decrypted_connection()
        engine = create_engine("sqlite://", creator=lambda: conn, poolclass=StaticPool)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        db = SessionLocal()
        try:
            result = fn(db)
            db.commit()
            self._save_connection(conn, key)
            return result
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
            engine.dispose()
            conn.close()

    def open_session_readonly(self, fn) -> Any:
        """Open the encrypted store read-only into memory (verifies keystore key & GCM tag)."""
        conn, _key = self._open_decrypted_connection()
        engine = create_engine("sqlite://", creator=lambda: conn, poolclass=StaticPool)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        db = SessionLocal()
        try:
            return fn(db)
        finally:
            db.close()
            engine.dispose()
            conn.close()

    def _extract_from_conn(self, conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
        engine = create_engine("sqlite://", creator=lambda: conn, poolclass=StaticPool)
        db = Session(bind=engine)
        try:
            out: dict[str, list[dict[str, Any]]] = {}
            for spec in PERSON_DATA_TABLE_SPECS:
                tbl = spec.model.__table__
                rows = [dict(r) for r in db.execute(select(tbl)).mappings().all()]
                out[spec.table_name] = [canonicalize_row(spec, r) for r in rows]
            return out
        finally:
            db.close()
            engine.dispose()

    def read_all_person_data(self, *, from_staging: bool = False) -> dict[str, list[dict[str, Any]]]:
        """Decrypt & read all 29 person-data tables from the live (or staging) `.dpdb` file."""
        target = self.staging_path if from_staging else self.db_path
        conn, _key = self._open_decrypted_connection(target)
        try:
            return self._extract_from_conn(conn)
        finally:
            conn.close()

    def verify_dataset(self, *, from_staging: bool = False) -> tuple[dict[str, int], dict[str, str], str]:
        """Decrypt & compute exact per-table row counts and SHA-256 checksums."""
        data = self.read_all_person_data(from_staging=from_staging)
        return compute_dataset_verification(data)

    def write_person_data_to_staging(
        self,
        tables_data: dict[str, list[dict[str, Any]]],
        *,
        rewrite_account_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Write all 29 person-data tables into an encrypted `.dpdb.staging` file without touching live `.dpdb`."""
        approx_bytes = len(json.dumps(tables_data, default=str).encode("utf-8"))
        self.check_free_space(approx_bytes)
        key = self.keystore.get_or_create_key(self.account_id)

        conn = sqlite3.connect(":memory:")
        try:
            _create_person_data_tables(conn)
            engine = create_engine("sqlite://", creator=lambda: conn, poolclass=StaticPool)
            db = Session(bind=engine)
            try:
                insert_person_data_into_db(
                    db,
                    tables_data,
                    target_account_id=int(rewrite_account_id if rewrite_account_id is not None else self.account_id),
                    allocate_fresh_int_pks=False,
                )
                db.commit()
            finally:
                db.close()
                engine.dispose(close=False)

            self._save_connection(conn, key, target=self.staging_path)
        finally:
            conn.close()

        counts, checksums, bundle_sha = self.verify_dataset(from_staging=True)
        return {
            "staging_path": str(self.staging_path),
            "counts": counts,
            "checksums": checksums,
            "bundle_sha256": bundle_sha,
        }

    def promote_staging_to_live(self) -> None:
        """Atomically promote verified `.dpdb.staging` to `.dpdb`."""
        if not self.staging_path.exists():
            raise LocalStoreError("No staged local database exists to promote.")
        os.replace(self.staging_path, self.db_path)

    def remove_staging(self) -> bool:
        if self.staging_path.exists():
            self.staging_path.unlink()
            return True
        return False

    def export_portable_bundle(self, *, account_email: Optional[str] = None) -> dict[str, Any]:
        """FR-ACC-13 / AC-ACC-05: export the entire local account as one verified JSON file (ZERO keys/secrets)."""
        tables_data = self.read_all_person_data(from_staging=False)
        counts, checksums, bundle_sha = compute_dataset_verification(tables_data)
        return {
            "format": "dopapal_account_export_v2",
            "storage_mode": "device",
            "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "account_email": account_email,
            "counts": counts,
            "checksums": checksums,
            "sha256": bundle_sha,
            "tables": tables_data,
        }

    def import_portable_bundle(self, bundle: dict[str, Any]) -> dict[str, Any]:
        """FR-ACC-13 / AC-ACC-05: verify checksums & import a portable export bundle onto a clean device."""
        if not isinstance(bundle, dict) or not isinstance(bundle.get("tables"), dict):
            raise LocalStoreError("Invalid export bundle: missing 'tables' object.")

        tables_in: dict[str, list[dict[str, Any]]] = {
            t: list(bundle["tables"].get(t) or []) for t in PERSON_DATA_TABLES
        }

        # Verify source checksums BEFORE writing anything
        counts, checksums, bundle_sha = compute_dataset_verification(tables_in)
        expected_sha = bundle.get("sha256")
        expected_checksums = bundle.get("checksums")
        if expected_sha and expected_sha != bundle_sha:
            raise LocalStoreError("Import refused: bundle SHA-256 checksum mismatch (file corrupted or modified).")
        if isinstance(expected_checksums, dict):
            for t in PERSON_DATA_TABLES:
                if t in expected_checksums and expected_checksums[t] != checksums[t]:
                    raise LocalStoreError(f"Import refused: per-table checksum mismatch on '{t}'.")

        # Rewrite account ownership columns to the clean device's signed-in account_id if needed
        self.write_person_data_to_staging(tables_in, rewrite_account_id=self.account_id)
        dest_counts, dest_checksums, dest_sha = self.verify_dataset(from_staging=True)
        if dest_counts != counts:
            self.remove_staging()
            raise LocalStoreError("Import refused: destination row counts did not match bundle counts.")
        self.promote_staging_to_live()
        return {
            "imported": True,
            "account_id": self.account_id,
            "counts": dest_counts,
            "checksums": dest_checksums,
            "bundle_sha256": dest_sha,
            "path": str(self.db_path),
        }

    def delete_device_copy(self, *, remove_key: bool = True) -> dict[str, Any]:
        """FR-ACC-11: explicitly remove local encrypted DB copy, staging file, journal, and optional keystore key."""
        removed_db = False
        if self.db_path.exists():
            self.db_path.unlink()
            removed_db = True
        removed_staging = self.remove_staging()
        removed_journal = False
        if self.journal_path.exists():
            self.journal_path.unlink()
            removed_journal = True
        removed_key = self.keystore.delete_key(self.account_id) if remove_key else False
        return {
            "deleted_device_db": removed_db,
            "deleted_staging": removed_staging,
            "deleted_journal": removed_journal,
            "deleted_keystore_key": removed_key,
        }

    # ── Local move journal helpers (zero keys, zero user content) ─────────

    def write_local_journal(self, entry: dict[str, Any]) -> None:
        raw = json.dumps(entry, sort_keys=True, indent=2).encode("utf-8")
        _atomic_write_bytes(self.journal_path, raw)

    def read_local_journal(self) -> Optional[dict[str, Any]]:
        if not self.journal_path.exists():
            return None
        try:
            return json.loads(self.journal_path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def clear_local_journal(self) -> None:
        if self.journal_path.exists():
            self.journal_path.unlink()
