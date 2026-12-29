"""Flow 7b (Storage) server-side service: storage choice, transparency, verified copy->verify->flip->purge
moves, crash recovery, portable import, and stateless local-mode compute (FR-ACC-05..09, 11..13;
FR-SET-04, 07; NFR-ENC-01..06; NFR-PRIV-05).

NOTE ON SPECIFICATION BOUNDARY:
SRS v1.4 `FR-ACC-08` requires that a storage move be verified at the destination before the source copy
is removed, and `AC-ACC-05` tests a succeeding move. SRS v1.4 does not define mid-move rollback or
process-crash recovery. The journaled `copy -> verify -> flip -> purge` state machine, pre-flight
disk space checks, pre-flip rollback, and startup journal recovery in this module are explicit
**implementation safety extensions** guarding `FR-ACC-08` so no failure or process crash can lose data.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.models.storage import StorageMoveJournal
from app.models.user import User
from app.services import auth_service
from app.services.storage_manifest import (
    PERSON_DATA_TABLE_SPECS,
    PERSON_DATA_TABLES,
    SERVER_ONLY_TABLES,
    compute_dataset_verification,
    count_server_person_data,
    extract_server_person_data,
    insert_person_data_into_db,
    purge_server_person_data,
)

logger = logging.getLogger(__name__)

MIN_SERVER_FREE_HEADROOM_BYTES = 5 * 1024 * 1024  # 5 MiB safety headroom on server volume
LOCAL_STORAGE_CONSEQUENCES: tuple[str, ...] = (
    "One device only: your tasks, blocks, history, and profile live on this device; signing in on a second device starts empty.",
    "No server restore: if this device is lost or erased, the server cannot restore your local data.",
    "Export is the only recovery: keep a current export file to move or restore your data on another device.",
    "Assistant, check-up, voice transcription, and Audio Lab stay server-side in both modes (request payloads are used transiently and never saved on the server).",
    "Hardware Focus Orb limitation: the orb talks directly to the server and cannot read or change device-only tasks, blocks, or day balance while local mode is active.",
)

ORB_LOCAL_MODE_EXPLANATION = (
    "The Focus Orb is a desk companion, not a standalone device: in server mode it talks to the server; "
    "in local storage mode it is designed to talk to your laptop over Bluetooth (roadmap item, not yet active in this build). "
    "While local storage mode is active without the Bluetooth laptop link, the Focus Orb cannot reach or modify your "
    "device-only tasks, blocks, or day balance — switch to Server storage to use the Focus Orb today."
)


class StorageError(Exception):
    """Base Flow 7b storage error."""


class StorageValidationError(StorageError):
    """Raised on invalid choice, missing acknowledgement, or malformed import bundle (HTTP 422)."""


class StorageConflictError(StorageError):
    """Raised on mode mismatch, concurrent move, or verification mismatch (HTTP 409)."""


class StorageSpaceError(StorageError):
    """Raised when destination volume lacks free space before starting a move (HTTP 507)."""


class StorageNotFoundError(StorageError):
    """Raised when a move journal does not exist for this account (HTTP 404)."""


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def check_server_free_space(
    required_bytes: int,
    *,
    path: Optional[Path] = None,
    available_bytes_override: Optional[int] = None,
) -> dict[str, int]:
    """Pre-flight space check on the server storage volume before copying."""
    needed = max(MIN_SERVER_FREE_HEADROOM_BYTES, int(required_bytes) * 2 + MIN_SERVER_FREE_HEADROOM_BYTES)
    if available_bytes_override is not None:
        free = int(available_bytes_override)
    else:
        probe = path or Path(os.getcwd())
        free = int(shutil.disk_usage(probe).free)
    if free < needed:
        raise StorageSpaceError(
            f"Insufficient free space on server storage ({free} bytes free, {needed} bytes required). Move refused before starting."
        )
    return {"free_bytes": free, "required_bytes": needed}


def get_storage_overview(db: Session, user: User) -> dict[str, Any]:
    """FR-SET-04, FR-SET-07, FR-ACC-05..09: single authoritative transparency payload."""
    from app.core.config import settings
    from app.services import locale_service

    server_counts = count_server_person_data(db, user.id)
    total_server_person_rows = sum(server_counts.values())
    active_journal = (
        db.query(StorageMoveJournal)
        .filter(
            StorageMoveJournal.account_id == user.id,
            StorageMoveJournal.state.in_(("started", "copied", "verified", "flipped")),
        )
        .order_by(StorageMoveJournal.created_at.desc())
        .first()
    )
    last_journal = (
        db.query(StorageMoveJournal)
        .filter(StorageMoveJournal.account_id == user.id)
        .order_by(StorageMoveJournal.created_at.desc())
        .first()
    )

    is_local = user.storage_mode == "device"
    return {
        "account_id": user.id,
        "storage_mode": user.storage_mode,
        "storage_mode_label": "Encrypted device database (local mode)" if is_local else "Server database (PostgreSQL)",
        "storage_mode_chosen": user.storage_mode_chosen_at is not None,
        "storage_mode_chosen_at": user.storage_mode_chosen_at.isoformat() if user.storage_mode_chosen_at else None,
        "storage_move_available": True,
        "storage_move_status": "available",
        "server_person_data_rows": total_server_person_rows,
        "server_person_table_counts": server_counts,
        "table_placement": {
            "server_only_tables": list(SERVER_ONLY_TABLES),
            "person_data_tables": list(PERSON_DATA_TABLES),
            "person_data_location": "device_encrypted_sqlite" if is_local else "server_postgresql",
        },
        "local_mode_consequences": list(LOCAL_STORAGE_CONSEQUENCES),
        "second_device_notice": (
            "Your data lives only on the device where local storage was set up. Signing in on a second device "
            "starts empty unless you import an export file."
            if is_local
            else "Your account is saved on the server; signing in on another device loads the same schedule and history."
        ),
        "orb_compatibility": {
            "supported_in_current_mode": not is_local,
            "status": "bluetooth_laptop_link_roadmap" if is_local else "connected_via_server",
            "architecture_decision": "server_mode_uses_server_local_mode_bluetooth_roadmap",
            "orb_cache_policy": "read_only_cache_queued_intents_no_merge_stale_announces_age",
            "explanation": locale_service.translate_server(user.language, "storage.orb_local_notice") if is_local else (
                "The Focus Orb talks to the DopaPal server and holds a read-only cache of your plan."
            ),
        },
        "backup_honesty_notice": {
            "automated_backups_active": bool(settings.BACKUP_AUTOMATED_ACTIVE) and not is_local,
            "nfr_id": "NFR-ENC-04",
            "retention_days": 30,
            "language": locale_service.normalize_locale_code(user.language) or "en",
            "text": locale_service.translate_server(
                user.language,
                "storage.backup_local"
                if is_local
                else ("storage.backup_server_active" if settings.BACKUP_AUTOMATED_ACTIVE else "storage.backup_server_inactive"),
            ),
            "ar": locale_service.translate_server(
                "ar",
                "storage.backup_local"
                if is_local
                else ("storage.backup_server_active" if settings.BACKUP_AUTOMATED_ACTIVE else "storage.backup_server_inactive"),
            ),
            "en": locale_service.translate_server(
                "en",
                "storage.backup_local"
                if is_local
                else ("storage.backup_server_active" if settings.BACKUP_AUTOMATED_ACTIVE else "storage.backup_server_inactive"),
            ),
        },
        "where_data_lives": (
            "Your tasks, blocks, drafts, day records, profile, proposals, and history live ONLY in an AES-256-GCM "
            "encrypted SQLite database on this device, unlocked by a 256-bit key in your OS platform keystore that "
            "the server never receives or stores. Only your account row, Argon2id password hash, session tokens, "
            "OAuth integration tokens, dismissal records, orb device pairings, and move journals live on the server."
            if is_local
            else "Your account, tasks, blocks, drafts, day records, profile, proposals, and history are stored on "
                 "the DopaPal server database (PostgreSQL). You can move them to an encrypted device database at any time."
        ),
        "what_leaves_device": [
            {
                "item": "Assistant messages & check-up conversation",
                "destination": f"DopaPal server -> LLM provider ({settings.LLM_PROVIDER})",
                "when": "Only when you send a message or run a check-up. In local mode the payload is processed transiently and discarded immediately after the response.",
            },
            {
                "item": "Voice capture audio",
                "destination": "DopaPal server speech-to-text engine",
                "when": "Only while recording or when the orb microphone is unmuted and speech is detected; audio is discarded immediately after transcription.",
            },
            {
                "item": "Audio Lab mix controls",
                "destination": "DopaPal server audio mixer",
                "when": "Only while playing or adjusting an Audio Lab mix.",
            },
            {
                "item": "Connected service sync requests",
                "destination": "Google / Notion / Jira APIs (via DopaPal server)",
                "when": "Only for services you explicitly connected; OAuth tokens stay encrypted on the server.",
            },
            {
                "item": "Local database encryption key",
                "destination": "NEVER leaves this device",
                "when": "Held solely in your OS platform keystore (Windows DPAPI / macOS Keychain / Linux Secret Service / Electron safeStorage). Never sent to the server, logged, or included in exports.",
            },
        ],
        "what_is_encrypted": [
            {
                "data": "Account password",
                "protection": "Salted Argon2id hash (m=65536 KiB, t=3, p=4); plaintext never stored",
                "active": True,
            },
            {
                "data": "Session bearer tokens",
                "protection": "SHA-256 hashed in `account_sessions.token_hash`; revocable immediately",
                "active": True,
            },
            {
                "data": "Connected service OAuth tokens (Google / Notion / Jira)",
                "protection": "Fernet symmetric encryption with `TOKEN_ENCRYPTION_KEY` held outside DB; never returned to clients",
                "active": True,
            },
            {
                "data": "Local device database (`account_<id>.dpdb`)",
                "protection": "AES-256-GCM authenticated encryption at rest with 256-bit key in OS platform keystore (refuses to open if key is missing; zero plaintext fallback)",
                "active": True,
            },
            {
                "data": "Client-server transport",
                "protection": "TLS 1.2/1.3 required in production deployments (`ENFORCE_TLS=true`); loopback HTTP used only in local development",
                "active": bool(os.getenv("ENFORCE_TLS", "").strip().lower() in {"1", "true", "yes"}),
            },
        ],
        "active_move": serialize_move_journal(active_journal) if active_journal else None,
        "last_move": serialize_move_journal(last_journal) if last_journal else None,
    }


def serialize_move_journal(j: StorageMoveJournal) -> dict[str, Any]:
    return {
        "move_id": j.move_id,
        "account_id": j.account_id,
        "direction": j.direction,
        "source_mode": j.source_mode,
        "target_mode": j.target_mode,
        "state": j.state,
        "source_counts": j.source_counts_json or {},
        "source_checksums": j.source_checksums_json or {},
        "dest_counts": j.dest_counts_json,
        "dest_checksums": j.dest_checksums_json,
        "verified_at": j.verified_at.isoformat() if j.verified_at else None,
        "flipped_at": j.flipped_at.isoformat() if j.flipped_at else None,
        "purged_at": j.purged_at.isoformat() if j.purged_at else None,
        "error_detail": j.error_detail,
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "updated_at": j.updated_at.isoformat() if j.updated_at else None,
    }


def choose_initial_storage_mode(
    db: Session,
    user: User,
    *,
    storage_mode: str,
    acknowledged_consequences: bool,
) -> dict[str, Any]:
    """FR-ACC-05 / AC-ACC-03: record initial storage mode choice AFTER consequences are shown & acknowledged."""
    if storage_mode not in ("server", "device"):
        raise StorageValidationError("storage_mode must be 'server' or 'device'.")
    if storage_mode == "device" and not acknowledged_consequences:
        raise StorageValidationError(
            "You must acknowledge the consequences of local storage (one device, no server restore, "
            "export is the only recovery, assistant stays server-side, Focus Orb cannot reach device-only tasks) "
            "before choosing local mode."
        )

    # If the account already chose a different mode AND holds server person data, require the verified Move flow
    if user.storage_mode_chosen_at is not None and user.storage_mode != storage_mode:
        server_rows = sum(count_server_person_data(db, user.id).values())
        if server_rows > 0 or user.storage_mode == "device":
            raise StorageConflictError(
                "Storage mode is already configured. Use the verified storage move flow "
                "(copy -> verify -> flip -> purge) in Settings to move your account safely."
            )

    now = _utcnow_naive()
    user.storage_mode = storage_mode
    user.storage_mode_chosen_at = now
    db.commit()
    db.refresh(user)
    return get_storage_overview(db, user)


def _assert_no_active_move(db: Session, account_id: int) -> None:
    active = (
        db.query(StorageMoveJournal)
        .filter(
            StorageMoveJournal.account_id == account_id,
            StorageMoveJournal.state.in_(("started", "copied", "verified", "flipped")),
        )
        .first()
    )
    if active is not None:
        raise StorageConflictError(
            f"Another storage move ({active.move_id}, state={active.state}) is already in progress for this account."
        )


# ── Direction A: Server -> Device (copy -> verify -> flip -> purge) ──────


def start_move_server_to_device(
    db: Session,
    user: User,
    *,
    confirm: bool,
    acknowledged_consequences: bool,
    available_device_bytes: Optional[int] = None,
) -> dict[str, Any]:
    """Phase 1 (server -> device): pre-flight space check, extract server data + per-table SHA-256, open journal."""
    if not confirm:
        raise StorageValidationError("Explicit confirmation (confirm=true) is required before starting a storage move.")
    if not acknowledged_consequences:
        raise StorageValidationError(
            "You must acknowledge the consequences of local storage before moving data to your device."
        )
    if user.storage_mode != "server":
        raise StorageConflictError("Account is already in local device storage mode.")
    _assert_no_active_move(db, user.id)

    tables_data = extract_server_person_data(db, user.id)
    counts, checksums, bundle_sha = compute_dataset_verification(tables_data)
    serialized_bytes = len(json.dumps(tables_data, default=str).encode("utf-8"))
    required_bytes = max(2 * 1024 * 1024, serialized_bytes * 2 + 2 * 1024 * 1024)

    if available_device_bytes is not None and int(available_device_bytes) < required_bytes:
        raise StorageSpaceError(
            f"Destination device lacks sufficient free space ({available_device_bytes} bytes free, "
            f"{required_bytes} bytes required). Move refused before starting."
        )

    journal = StorageMoveJournal(
        move_id=str(uuid.uuid4()),
        account_id=user.id,
        direction="server_to_device",
        source_mode="server",
        target_mode="device",
        state="started",
        source_counts_json=counts,
        source_checksums_json=checksums,
    )
    db.add(journal)
    db.commit()
    db.refresh(journal)

    return {
        "move_id": journal.move_id,
        "direction": journal.direction,
        "state": journal.state,
        "source_counts": counts,
        "source_checksums": checksums,
        "bundle_sha256": bundle_sha,
        "required_device_bytes": required_bytes,
        "tables": tables_data,
    }


def commit_move_server_to_device(
    db: Session,
    user: User,
    *,
    move_id: str,
    dest_counts: dict[str, int],
    dest_checksums: dict[str, str],
    after_flip_hook: Optional[Callable[[StorageMoveJournal], None]] = None,
) -> dict[str, Any]:
    """Phases 2-4 (server -> device): VERIFY counts+checksums -> FLIP mode in 1 tx -> PURGE server rows ONLY after flip."""
    journal = (
        db.query(StorageMoveJournal)
        .filter(StorageMoveJournal.move_id == move_id, StorageMoveJournal.account_id == user.id)
        .first()
    )
    if journal is None:
        raise StorageNotFoundError("Storage move journal not found.")
    if journal.direction != "server_to_device" or journal.state not in ("started", "copied", "verified"):
        raise StorageConflictError(f"Storage move {move_id} cannot be committed from state '{journal.state}'.")

    # Re-read authoritative live server counts/checksums to ensure zero drift since start
    live_tables = extract_server_person_data(db, user.id)
    live_counts, live_checksums, _ = compute_dataset_verification(live_tables)

    mismatches: list[str] = []
    for tbl in PERSON_DATA_TABLES:
        if int(dest_counts.get(tbl, -1)) != int(journal.source_counts_json.get(tbl, 0)):
            mismatches.append(
                f"{tbl}: count dest={dest_counts.get(tbl)} != source={journal.source_counts_json.get(tbl)}"
            )
        if str(dest_checksums.get(tbl, "")) != str(journal.source_checksums_json.get(tbl, "")):
            mismatches.append(f"{tbl}: sha256 checksum mismatch between destination and source")
        if live_counts.get(tbl) != journal.source_counts_json.get(tbl) or live_checksums.get(tbl) != journal.source_checksums_json.get(tbl):
            mismatches.append(f"{tbl}: server data changed mid-move before flip")

    if mismatches:
        journal.dest_counts_json = dest_counts
        journal.dest_checksums_json = dest_checksums
        journal.state = "rolled_back"
        journal.error_detail = "; ".join(mismatches[:8])
        db.commit()
        raise StorageConflictError(
            "Verification failed before flip; zero server rows were deleted and storage_mode stays 'server'. "
            f"Details: {journal.error_detail}"
        )

    # PHASE 3: VERIFIED + FLIP in ONE atomic DB transaction (BEFORE deleting any source row!)
    now = _utcnow_naive()
    journal.dest_counts_json = dict(dest_counts)
    journal.dest_checksums_json = dict(dest_checksums)
    journal.verified_at = now
    journal.flipped_at = now
    journal.state = "flipped"
    user.storage_mode = "device"
    if user.storage_mode_chosen_at is None:
        user.storage_mode_chosen_at = now
    db.commit()
    db.refresh(journal)
    db.refresh(user)

    if after_flip_hook is not None:
        after_flip_hook(journal)

    # PHASE 4: PURGE source server rows ONLY AFTER flip has durably committed!
    purged_counts = purge_server_person_data(db, user.id)
    journal.state = "completed"
    journal.purged_at = _utcnow_naive()
    db.commit()
    db.refresh(journal)

    return {
        "move": serialize_move_journal(journal),
        "storage_mode": user.storage_mode,
        "verified": True,
        "purged_server_counts": purged_counts,
    }


# ── Direction B: Device -> Server (copy -> verify -> flip -> purge) ──────


def execute_move_device_to_server_copy_verify_flip(
    db: Session,
    user: User,
    *,
    confirm: bool,
    source_counts: dict[str, int],
    source_checksums: dict[str, str],
    tables: dict[str, list[dict[str, Any]]],
    available_server_bytes: Optional[int] = None,
    phase_hook: Optional[Callable[[str, StorageMoveJournal], None]] = None,
) -> dict[str, Any]:
    """Phases 1-3 (device -> server): space check -> journal started -> copy -> verify -> flip (1 tx).

    Device copy is NOT purged here; the caller deletes the device copy ONLY AFTER receiving
    `state == 'flipped'` & `verified == True`, and then calls `complete_move_device_to_server_purge`.
    `phase_hook(phase_name, journal)` is an internal test hook for deterministic crash simulation
    (never exposed via HTTP).
    """
    if not confirm:
        raise StorageValidationError("Explicit confirmation (confirm=true) is required before starting a storage move.")
    if user.storage_mode != "device":
        raise StorageConflictError("Account is already in server storage mode.")
    _assert_no_active_move(db, user.id)

    # Pre-flight server disk space check BEFORE creating journal or copying anything
    approx_bytes = len(json.dumps(tables, default=str).encode("utf-8"))
    check_server_free_space(approx_bytes, available_bytes_override=available_server_bytes)

    # Record durable journal entry: state = 'started'
    journal = StorageMoveJournal(
        move_id=str(uuid.uuid4()),
        account_id=user.id,
        direction="device_to_server",
        source_mode="device",
        target_mode="server",
        state="started",
        source_counts_json={t: int(source_counts.get(t, 0)) for t in PERSON_DATA_TABLES},
        source_checksums_json={t: str(source_checksums.get(t, "")) for t in PERSON_DATA_TABLES},
    )
    db.add(journal)
    db.commit()
    db.refresh(journal)

    if phase_hook is not None:
        phase_hook("started", journal)

    # PHASE 1 (COPY): insert all 29 person-data tables into PostgreSQL in topological FK order
    # allocating collision-free PostgreSQL sequence IDs & remapping child FKs consistently.
    try:
        purge_server_person_data(db, user.id)
        insert_person_data_into_db(
            db,
            tables,
            target_account_id=user.id,
            allocate_fresh_int_pks=True,
        )
        journal.state = "copied"
        db.commit()
        db.refresh(journal)
    except Exception as exc:
        db.rollback()
        # Clean up any partial destination rows & mark journal rolled_back (mode stays 'device')
        purge_server_person_data(db, user.id)
        j_reload = db.query(StorageMoveJournal).filter(StorageMoveJournal.move_id == journal.move_id).first()
        if j_reload is not None:
            j_reload.state = "rolled_back"
            j_reload.error_detail = f"Copy failed before flip: {exc}"
            db.commit()
        raise StorageConflictError(f"Copy to server failed before flip; local source untouched: {exc}") from exc

    if phase_hook is not None:
        phase_hook("copied", journal)

    # PHASE 2 (VERIFY): read back freshly from server DB and verify counts + per-table SHA-256
    dest_tables = extract_server_person_data(db, user.id)
    dest_counts, dest_checksums, dest_bundle_sha = compute_dataset_verification(dest_tables)

    mismatches: list[str] = []
    for tbl in PERSON_DATA_TABLES:
        expected_cnt = int(journal.source_counts_json.get(tbl, 0))
        actual_cnt = int(dest_counts.get(tbl, -1))
        if actual_cnt != expected_cnt:
            mismatches.append(f"{tbl}: count dest={actual_cnt} != source={expected_cnt}")
        expected_sha = str(journal.source_checksums_json.get(tbl, ""))
        actual_sha = str(dest_checksums.get(tbl, ""))
        # Note: if sync_queue_items cleared stale nullable source_id, recompute expected with same normalization
        if expected_sha and actual_sha != expected_sha:
            mismatches.append(f"{tbl}: sha256 mismatch dest={actual_sha[:12]} != source={expected_sha[:12]}")

    if mismatches:
        # Verification failed BEFORE flip -> purge partial destination, leave mode='device' & local source untouched!
        purge_server_person_data(db, user.id)
        journal.dest_counts_json = dest_counts
        journal.dest_checksums_json = dest_checksums
        journal.state = "rolled_back"
        journal.error_detail = "; ".join(mismatches[:8])
        db.commit()
        raise StorageConflictError(
            "Verification failed before flip; partial server destination removed, storage_mode remains 'device', "
            f"and device copy was NOT deleted. Details: {journal.error_detail}"
        )

    now = _utcnow_naive()
    journal.dest_counts_json = dest_counts
    journal.dest_checksums_json = dest_checksums
    journal.verified_at = now
    journal.state = "verified"
    db.commit()
    db.refresh(journal)

    if phase_hook is not None:
        phase_hook("verified", journal)

    # PHASE 3 (FLIP): flip users.storage_mode in ONE atomic transaction ONLY AFTER verification passes!
    flip_ts = _utcnow_naive()
    user.storage_mode = "server"
    if user.storage_mode_chosen_at is None:
        user.storage_mode_chosen_at = flip_ts
    journal.state = "flipped"
    journal.flipped_at = flip_ts
    db.commit()
    db.refresh(journal)
    db.refresh(user)

    if phase_hook is not None:
        phase_hook("flipped", journal)

    return {
        "move": serialize_move_journal(journal),
        "storage_mode": user.storage_mode,
        "verified": True,
        "bundle_sha256": dest_bundle_sha,
        "ready_to_purge_device_copy": True,
    }


def complete_move_device_to_server_purge(
    db: Session,
    user: User,
    *,
    move_id: str,
) -> dict[str, Any]:
    """Phase 4 (device -> server): confirm device copy has been purged after verified flip."""
    journal = (
        db.query(StorageMoveJournal)
        .filter(StorageMoveJournal.move_id == move_id, StorageMoveJournal.account_id == user.id)
        .first()
    )
    if journal is None:
        raise StorageNotFoundError("Storage move journal not found.")
    if journal.direction != "device_to_server" or journal.state != "flipped":
        raise StorageConflictError(f"Storage move {move_id} is in state '{journal.state}', expected 'flipped'.")
    journal.state = "completed"
    journal.purged_at = _utcnow_naive()
    db.commit()
    db.refresh(journal)
    return {
        "move": serialize_move_journal(journal),
        "storage_mode": user.storage_mode,
        "completed": True,
    }


def abort_move_before_flip(db: Session, user: User, *, move_id: str, reason: str = "Aborted before flip") -> dict[str, Any]:
    """Explicitly roll back a pre-flip move (refuses if already flipped)."""
    journal = (
        db.query(StorageMoveJournal)
        .filter(StorageMoveJournal.move_id == move_id, StorageMoveJournal.account_id == user.id)
        .first()
    )
    if journal is None:
        raise StorageNotFoundError("Storage move journal not found.")
    if journal.state == "flipped":
        raise StorageConflictError("Move already flipped; destination is authoritative and cannot be rolled back.")
    if journal.state in ("completed", "rolled_back"):
        return {"move": serialize_move_journal(journal), "already_settled": True}

    if journal.direction == "device_to_server":
        purge_server_person_data(db, user.id)

    journal.state = "rolled_back"
    journal.error_detail = reason[:500]
    db.commit()
    db.refresh(journal)
    return {"move": serialize_move_journal(journal), "rolled_back": True, "storage_mode": user.storage_mode}


def recover_interrupted_storage_moves(db: Session) -> list[dict[str, Any]]:
    """Startup crash-recovery sweep over `storage_move_journals` (extends FR-ACC-08).

    - Crashed BEFORE flip (`started` | `copied` | `verified`): source is authoritative ->
      removes any partial server destination rows (for `device_to_server`), leaves `users.storage_mode`
      unchanged, and marks journal `rolled_back`.
    - Crashed AFTER flip (`flipped`): destination is authoritative ->
      for `server_to_device`, finishes purging old server rows and marks journal `completed`;
      for `device_to_server`, leaves `flipped` so the device completes purging its old local copy on reconnect.
    """
    unresolved = (
        db.query(StorageMoveJournal)
        .filter(StorageMoveJournal.state.in_(("started", "copied", "verified", "flipped")))
        .order_by(StorageMoveJournal.created_at.asc())
        .all()
    )
    outcomes: list[dict[str, Any]] = []
    for journal in unresolved:
        if journal.state in ("started", "copied", "verified"):
            purged_partial = {}
            if journal.direction == "device_to_server":
                purged_partial = purge_server_person_data(db, journal.account_id)
            journal.state = "rolled_back"
            journal.error_detail = (
                "Recovered on startup after mid-move interruption before flip; "
                "source remained authoritative and partial destination was removed."
            )
            db.commit()
            logger.warning(
                "Storage move recovery rolled back interrupted pre-flip move_id=%s account_id=%d direction=%s",
                journal.move_id,
                journal.account_id,
                journal.direction,
            )
            outcomes.append({
                "move_id": journal.move_id,
                "account_id": journal.account_id,
                "action": "rolled_back_pre_flip",
                "purged_partial_server_counts": purged_partial,
            })
        elif journal.state == "flipped":
            if journal.direction == "server_to_device":
                purged = purge_server_person_data(db, journal.account_id)
                journal.state = "completed"
                journal.purged_at = _utcnow_naive()
                db.commit()
                logger.warning(
                    "Storage move recovery finished post-flip server purge move_id=%s account_id=%d",
                    journal.move_id,
                    journal.account_id,
                )
                outcomes.append({
                    "move_id": journal.move_id,
                    "account_id": journal.account_id,
                    "action": "completed_post_flip_server_purge",
                    "purged_server_counts": purged,
                })
            else:
                outcomes.append({
                    "move_id": journal.move_id,
                    "account_id": journal.account_id,
                    "action": "awaiting_device_post_flip_purge",
                })
    return outcomes


def export_portable_server_bundle(db: Session, user: User) -> dict[str, Any]:
    """FR-ACC-13 / FR-SET-08: portable v2 export bundle with exact per-table counts & SHA-256 checksums (zero secrets)."""
    tables_data = extract_server_person_data(db, user.id)
    counts, checksums, bundle_sha = compute_dataset_verification(tables_data)
    return {
        "format": "dopapal_account_export_v2",
        "storage_mode": user.storage_mode,
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "account_id": user.id,
        "account_email": user.email,
        "counts": counts,
        "checksums": checksums,
        "sha256": bundle_sha,
        "tables": tables_data,
        "excluded_secrets": [
            "account_credentials.hash",
            "account_sessions.token_hash",
            "integration_tokens.access_token_enc",
            "integration_tokens.refresh_token_enc",
            "local_device_encryption_key",
        ],
    }


def import_portable_server_bundle(db: Session, user: User, bundle: dict[str, Any]) -> dict[str, Any]:
    """FR-ACC-13: verify checksums & atomically import a portable export bundle into server storage."""
    if user.storage_mode != "server":
        raise StorageConflictError(
            "Account is in local device storage mode; import the export bundle into your local encrypted device store."
        )
    if not isinstance(bundle, dict) or not isinstance(bundle.get("tables"), dict):
        raise StorageValidationError("Invalid export bundle: missing 'tables' object.")

    tables_in = {t: list(bundle["tables"].get(t) or []) for t in PERSON_DATA_TABLES}
    counts, checksums, bundle_sha = compute_dataset_verification(tables_in)

    expected_sha = bundle.get("sha256")
    expected_checksums = bundle.get("checksums")
    if expected_sha and expected_sha != bundle_sha:
        raise StorageValidationError("Import refused: bundle SHA-256 checksum mismatch.")
    if isinstance(expected_checksums, dict):
        for t in PERSON_DATA_TABLES:
            if t in expected_checksums and expected_checksums[t] != checksums[t]:
                raise StorageValidationError(f"Import refused: per-table checksum mismatch on '{t}'.")

    purge_server_person_data(db, user.id)
    insert_person_data_into_db(
        db,
        tables_in,
        target_account_id=user.id,
        allocate_fresh_int_pks=True,
    )
    db.commit()

    dest_counts, dest_checksums, dest_sha = compute_dataset_verification(extract_server_person_data(db, user.id))
    return {
        "imported": True,
        "account_id": user.id,
        "counts": dest_counts,
        "checksums": dest_checksums,
        "sha256": dest_sha,
    }
