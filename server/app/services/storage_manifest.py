"""Canonical Table Placement Manifest & Deterministic Per-Table Checksum Engine (Flow 7b).

Single source of truth settling the storage split between Server-only tables (FR-ACC-06, FR-ACC-07)
and Person-data tables that move between PostgreSQL (`server`) and the encrypted device SQLite
store (`device` / local mode).

Reconciles the internal contradiction in ERD v1.4 Table 31; see
`docs/ERD_TABLE_31_STORAGE_PLACEMENT.md` for the full table-by-table reconciliation.
"""

from __future__ import annotations

import datetime
import decimal
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from app.models.assistant import AssistantConversation, AssistantProposal
from app.models.day import DayRecord, DayResizeProposal, EnergyCalibrationLog, ProfileField
from app.models.interrupt import (
    BubbleQueueItem,
    FocusModeRecord,
    InterruptEvent,
    NotificationPreference,
)
from app.models.memory import ChatHistoryMessage, PendingAgentAction, TaskDraft, UserMemory
from app.models.onboarding import OnboardingAnswer, OnboardingSession
from app.models.orb import ChecklistItem, DoorAlertLog
from app.models.reward import Reward
from app.models.settings import AccountAppearance, AccountSetting
from app.models.state import StateLog
from app.models.sync import SourceLink, SyncQueueItem, SyncRun
from app.models.task import SubBlock, Task
from app.models.work import PPLedgerEntry, PropagationJob, SpreadProposal, TaskMoveRecord


# Server-only tables: NEVER move to the device database (FR-ACC-06, FR-ACC-07, NFR-ENC-02, NFR-SEC-07)
SERVER_ONLY_TABLES: tuple[str, ...] = (
    "users",
    "account_credentials",
    "account_sessions",
    "integration_tokens",
    "orb_devices",
    "dismissal_records",
    "storage_move_journals",
)


@dataclass(frozen=True)
class TableSpec:
    table_name: str
    model: type
    owner_column: Optional[str]  # Direct FK column to users.id, or None if scoped via parent join
    pk_columns: tuple[str, ...]
    parent_join: Optional[tuple[type, str, str]] = None  # (ParentModel, child_fk_col, parent_owner_col)
    nullable_server_fks: tuple[str, ...] = ()  # FK cols referencing server-only tables
    autoincrement_pk: bool = False  # True if PK is a single auto-increment integer surrogate `id`
    fk_remaps: tuple[tuple[str, str], ...] = ()  # ((local_col_name, parent_table_name), ...)


# Person-data tables in strict topological parent -> child order for safe FK-ordered copy, verify & purge.
# Every single table here lives on PostgreSQL in `server` mode and ONLY in the encrypted device DB in `device` mode.
PERSON_DATA_TABLE_SPECS: tuple[TableSpec, ...] = (
    TableSpec("tasks", Task, "user_id", ("id",), autoincrement_pk=True),
    TableSpec(
        "sub_blocks",
        SubBlock,
        None,
        ("id",),
        parent_join=(Task, "task_id", "user_id"),
        autoincrement_pk=True,
        fk_remaps=(("task_id", "tasks"),),
    ),
    TableSpec("chat_messages", ChatHistoryMessage, "user_id", ("id",), autoincrement_pk=True),
    TableSpec(
        "task_drafts",
        TaskDraft,
        "user_id",
        ("id",),
        fk_remaps=(("created_task_id", "tasks"), ("source_message_id", "chat_messages")),
    ),
    TableSpec("day_records", DayRecord, "account_id", ("account_id", "day")),
    TableSpec("profile_fields", ProfileField, "account_id", ("account_id", "facet")),
    TableSpec("onboarding_sessions", OnboardingSession, "account_id", ("session_id",)),
    TableSpec("onboarding_answers", OnboardingAnswer, "account_id", ("session_id", "question_id")),
    TableSpec(
        "energy_calibration_logs",
        EnergyCalibrationLog,
        "account_id",
        ("id",),
        autoincrement_pk=True,
        fk_remaps=(("task_id", "tasks"), ("sub_block_id", "sub_blocks")),
    ),
    TableSpec("day_resize_proposals", DayResizeProposal, "account_id", ("id",)),
    TableSpec(
        "interrupt_events",
        InterruptEvent,
        "account_id",
        ("event_id",),
        fk_remaps=(("subject_id", "tasks"),),
    ),
    TableSpec("notification_preferences", NotificationPreference, "account_id", ("account_id", "cls")),
    TableSpec("focus_modes", FocusModeRecord, "account_id", ("account_id",)),
    TableSpec("bubble_queue_items", BubbleQueueItem, "account_id", ("item_id",)),
    TableSpec("sync_runs", SyncRun, "account_id", ("run_id",)),
    TableSpec(
        "sync_queue_items",
        SyncQueueItem,
        "account_id",
        ("item_id",),
        nullable_server_fks=("source_id",),
    ),
    TableSpec(
        "source_links",
        SourceLink,
        "account_id",
        ("link_id",),
        fk_remaps=(("task_id", "tasks"),),
    ),
    TableSpec("assistant_conversations", AssistantConversation, "account_id", ("conversation_id",)),
    TableSpec("assistant_proposals", AssistantProposal, "account_id", ("proposal_id",)),
    TableSpec("user_memories", UserMemory, "user_id", ("id",), autoincrement_pk=True),
    TableSpec("agent_pending_actions", PendingAgentAction, "user_id", ("id",)),
    TableSpec("account_settings", AccountSetting, "account_id", ("account_id", "key")),
    TableSpec("account_appearances", AccountAppearance, "account_id", ("account_id",)),
    TableSpec(
        "spread_proposals",
        SpreadProposal,
        "account_id",
        ("proposal_id",),
        fk_remaps=(("task_id", "tasks"),),
    ),
    TableSpec(
        "task_move_records",
        TaskMoveRecord,
        "account_id",
        ("move_id",),
        fk_remaps=(("task_id", "tasks"),),
    ),
    TableSpec(
        "propagation_jobs",
        PropagationJob,
        "account_id",
        ("job_id",),
        fk_remaps=(("task_id", "tasks"),),
    ),
    TableSpec(
        "pp_ledger_entries",
        PPLedgerEntry,
        "account_id",
        ("entry_id",),
        fk_remaps=(("task_id", "tasks"), ("block_id", "sub_blocks")),
    ),
    TableSpec("rewards", Reward, "user_id", ("id",), autoincrement_pk=True),
    TableSpec("state_logs", StateLog, "user_id", ("id",), autoincrement_pk=True),
    TableSpec("checklist_items", ChecklistItem, "user_id", ("id",), autoincrement_pk=True),
    TableSpec(
        "door_alert_logs",
        DoorAlertLog,
        "user_id",
        ("id",),
        nullable_server_fks=("device_id",),
        autoincrement_pk=True,
    ),
)

PERSON_DATA_TABLES: tuple[str, ...] = tuple(s.table_name for s in PERSON_DATA_TABLE_SPECS)
PERSON_DATA_SPEC_BY_NAME: dict[str, TableSpec] = {s.table_name: s for s in PERSON_DATA_TABLE_SPECS}


def canonicalize_value(val: Any) -> Any:
    """Normalize SQLAlchemy/Python/SQLite values into a canonical JSON-safe form for cross-DB checksums."""
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, datetime.datetime):
        # Normalize naive/aware timestamps to UTC naive ISO truncated to microseconds
        if val.tzinfo is not None:
            val = val.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return val.isoformat(timespec="microseconds")
    if isinstance(val, datetime.date):
        return val.isoformat()
    if isinstance(val, datetime.time):
        return val.isoformat()
    if isinstance(val, decimal.Decimal):
        return float(val)
    if isinstance(val, float):
        return 0.0 if val == 0.0 else round(val, 8)
    if isinstance(val, (int, str)):
        return val
    if isinstance(val, bytes):
        return val.hex()
    if isinstance(val, dict):
        return {str(k): canonicalize_value(v) for k, v in sorted(val.items(), key=lambda kv: str(kv[0]))}
    if isinstance(val, (list, tuple)):
        return [canonicalize_value(v) for v in val]
    return str(val)


def canonicalize_row(spec: TableSpec, raw_row: dict[str, Any]) -> dict[str, Any]:
    """Produce a canonical column dictionary matching the SQLAlchemy model columns."""
    col_names = [c.name for c in spec.model.__table__.columns]
    out: dict[str, Any] = {}
    for col in col_names:
        val = raw_row.get(col)
        col_obj = spec.model.__table__.columns[col]
        if val is not None and str(col_obj.type).upper() == "BOOLEAN":
            val = bool(val)
        elif isinstance(val, str) and "JSON" in str(col_obj.type).upper():
            try:
                val = json.loads(val)
            except (ValueError, TypeError):
                pass
        elif isinstance(val, str) and "DATETIME" in str(col_obj.type).upper():
            try:
                val = datetime.datetime.fromisoformat(val.replace("Z", "+00:00"))
            except ValueError:
                pass
        elif isinstance(val, str) and str(col_obj.type).upper() == "DATE":
            try:
                val = datetime.date.fromisoformat(val[:10])
            except ValueError:
                pass
        out[col] = canonicalize_value(val)
    return out


def _pk_sort_key(spec: TableSpec, row: dict[str, Any]) -> tuple[str, ...]:
    return tuple("" if row.get(pk) is None else str(row.get(pk)) for pk in spec.pk_columns)


def _content_sort_key_without_id(row: dict[str, Any]) -> str:
    content = {k: v for k, v in row.items() if k != "id"}
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _canonicalize_dataset_for_checksums(
    tables_data: dict[str, list[dict[str, Any]]]
) -> dict[str, list[dict[str, Any]]]:
    """Normalize an account's 29-table dataset into a storage-engine- and account-ID-invariant form.

    - Maps `user_id` / `account_id` to sentinel `"$ACCOUNT"` (so clean-device import under a different
      account ID passes identical SHA-256 verification).
    - Maps `nullable_server_fks` (`sync_queue_items.source_id`, `door_alert_logs.device_id`) to `None`.
    - Maps auto-increment integer surrogate PKs (`tasks.id`, `sub_blocks.id`, `chat_messages.id`, etc.)
      to deterministic 1-based content-sorted ordinals AND rewrites every child FK column through the
      same ordinal map. This detects ANY row loss, edit, or broken FK link while remaining 100%
      invariant to multi-tenant PostgreSQL sequence allocation (`tasks.id = 1` -> `tasks.id = 22`).
    """
    ordinal_maps: dict[str, dict[int, int]] = {}
    normalized: dict[str, list[dict[str, Any]]] = {}

    for spec in PERSON_DATA_TABLE_SPECS:
        raw_rows = tables_data.get(spec.table_name) or []
        prepped: list[tuple[Any, dict[str, Any]]] = []
        for raw in raw_rows:
            row = canonicalize_row(spec, raw)
            orig_id = row.get("id") if spec.autoincrement_pk else None
            if spec.owner_column is not None:
                row[spec.owner_column] = "$ACCOUNT"
            for srv_fk in spec.nullable_server_fks:
                if srv_fk in row:
                    row[srv_fk] = None
            for fk_col, parent_tbl in spec.fk_remaps:
                old_fk = row.get(fk_col)
                if old_fk is not None and parent_tbl in ordinal_maps:
                    row[fk_col] = ordinal_maps[parent_tbl].get(old_fk, old_fk)
            prepped.append((orig_id, row))

        if spec.autoincrement_pk:
            # Sort purely by content (tie-break by original id) and assign dense 1..N ordinals
            prepped.sort(key=lambda item: (_content_sort_key_without_id(item[1]), str(item[0] or "")))
            omap: dict[int, int] = {}
            out_rows: list[dict[str, Any]] = []
            for idx, (orig_id, row) in enumerate(prepped, start=1):
                if orig_id is not None:
                    try:
                        omap[int(orig_id)] = idx
                    except (TypeError, ValueError):
                        pass
                row["id"] = idx
                out_rows.append(row)
            ordinal_maps[spec.table_name] = omap
            normalized[spec.table_name] = out_rows
        else:
            out_rows = sorted((row for _, row in prepped), key=lambda r: _pk_sort_key(spec, r))
            normalized[spec.table_name] = out_rows

    return normalized


def compute_table_checksum(table_name: str, rows: list[dict[str, Any]]) -> str:
    """Compute a deterministic SHA-256 hex digest over sorted canonical rows of a single table."""
    spec = PERSON_DATA_SPEC_BY_NAME[table_name]
    canonical_rows = sorted(
        (canonicalize_row(spec, r) for r in rows),
        key=lambda r: _pk_sort_key(spec, r),
    )
    payload = json.dumps(
        {"table": table_name, "rows": canonical_rows},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_dataset_verification(
    tables_data: dict[str, list[dict[str, Any]]]
) -> tuple[dict[str, int], dict[str, str], str]:
    """Return `(row_counts_per_table, sha256_per_table, bundle_sha256)` over all 29 person-data tables."""
    norm = _canonicalize_dataset_for_checksums(tables_data)
    counts: dict[str, int] = {}
    checksums: dict[str, str] = {}
    for spec in PERSON_DATA_TABLE_SPECS:
        rows = norm.get(spec.table_name) or []
        counts[spec.table_name] = len(rows)
        payload = json.dumps(
            {"table": spec.table_name, "rows": rows},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        checksums[spec.table_name] = hashlib.sha256(payload).hexdigest()

    bundle_payload = json.dumps(
        {"counts": counts, "checksums": checksums},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    bundle_sha256 = hashlib.sha256(bundle_payload).hexdigest()
    return counts, checksums, bundle_sha256


def extract_server_person_data(db: Session, account_id: int) -> dict[str, list[dict[str, Any]]]:
    """Read every row of all 29 person-data tables for `account_id` from the server DB."""
    result: dict[str, list[dict[str, Any]]] = {}
    for spec in PERSON_DATA_TABLE_SPECS:
        table = spec.model.__table__
        if spec.owner_column is not None:
            stmt = select(table).where(table.c[spec.owner_column] == account_id)
        else:
            assert spec.parent_join is not None
            parent_model, child_fk, parent_owner = spec.parent_join
            parent_tbl = parent_model.__table__
            stmt = (
                select(table)
                .select_from(table.join(parent_tbl, table.c[child_fk] == parent_tbl.c.id))
                .where(parent_tbl.c[parent_owner] == account_id)
            )
        raw_rows = [dict(r) for r in db.execute(stmt).mappings().all()]
        result[spec.table_name] = sorted(
            (canonicalize_row(spec, r) for r in raw_rows),
            key=lambda r: _pk_sort_key(spec, r),
        )
    return result


def count_server_person_data(db: Session, account_id: int) -> dict[str, int]:
    """Return exact per-table row counts for `account_id` across all 29 person-data tables on the server."""
    extracted = extract_server_person_data(db, account_id)
    return {t: len(rows) for t, rows in extracted.items()}


def purge_server_person_data(db: Session, account_id: int) -> dict[str, int]:
    """Delete all 29 person-data tables' rows for `account_id` from PostgreSQL in reverse FK order.

    Leaves all server-only tables (`users`, `account_credentials`, `account_sessions`,
    `integration_tokens`, `orb_devices`, `dismissal_records`, `storage_move_journals`) untouched.
    Caller controls transaction commit/rollback.
    """
    deleted_counts: dict[str, int] = {}
    for spec in reversed(PERSON_DATA_TABLE_SPECS):
        table = spec.model.__table__
        if spec.table_name == "assistant_proposals":
            # Break self-referential parent_proposal_id FK cleanly before delete
            db.execute(
                update(table)
                .where(table.c.account_id == account_id)
                .values(parent_proposal_id=None)
            )
        if spec.owner_column is not None:
            res = db.execute(delete(table).where(table.c[spec.owner_column] == account_id))
        else:
            assert spec.parent_join is not None
            parent_model, child_fk, parent_owner = spec.parent_join
            parent_tbl = parent_model.__table__
            owned_parent_ids = select(parent_tbl.c.id).where(parent_tbl.c[parent_owner] == account_id)
            res = db.execute(delete(table).where(table.c[child_fk].in_(owned_parent_ids)))
        deleted_counts[spec.table_name] = int(res.rowcount or 0)
    return deleted_counts


def coerce_row_for_sqlalchemy(
    spec: TableSpec,
    row: dict[str, Any],
    *,
    target_account_id: Optional[int] = None,
) -> dict[str, Any]:
    """Convert canonical JSON values back to Python types suitable for SQLAlchemy Core INSERT."""
    out: dict[str, Any] = {}
    for col in spec.model.__table__.columns:
        name = col.name
        if name not in row:
            continue
        val = row[name]
        if target_account_id is not None and spec.owner_column == name:
            val = target_account_id
        if val is not None:
            col_type = str(col.type).upper()
            if "DATETIME" in col_type and isinstance(val, str):
                dt = datetime.datetime.fromisoformat(val.replace("Z", "+00:00"))
                val = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
            elif col_type == "DATE" and isinstance(val, str):
                val = datetime.date.fromisoformat(val[:10])
            elif col_type == "TIME" and isinstance(val, str):
                val = datetime.time.fromisoformat(val)
            elif col_type == "BOOLEAN":
                val = bool(val)
        out[name] = val
    return out


def insert_person_data_into_db(
    db: Session,
    tables_data: dict[str, list[dict[str, Any]]],
    *,
    target_account_id: int,
    allocate_fresh_int_pks: bool = True,
) -> dict[str, dict[int, int]]:
    """Insert all 29 person-data tables in topological FK order into `db`.

    When `allocate_fresh_int_pks=True` (required for multi-tenant PostgreSQL so a local SQLite
    account with `tasks.id = 1` never collides with an existing server account's `tasks.id = 1`
    and never desynchronizes PostgreSQL sequences), surrogate integer PKs are omitted on INSERT
    and captured via `RETURNING id`, with every child FK column remapped consistently.
    """
    id_maps: dict[str, dict[int, int]] = {}

    for spec in PERSON_DATA_TABLE_SPECS:
        rows = list(tables_data.get(spec.table_name) or [])
        if not rows:
            if spec.autoincrement_pk:
                id_maps[spec.table_name] = {}
            continue

        # Ensure self-referential parent_proposal_id rows insert roots before children
        if spec.table_name == "assistant_proposals":
            rows.sort(key=lambda r: (0 if r.get("parent_proposal_id") is None else 1, str(r.get("proposal_id") or "")))

        tbl = spec.model.__table__
        if spec.autoincrement_pk and allocate_fresh_int_pks:
            table_map: dict[int, int] = {}
            for raw in rows:
                old_id = raw.get("id")
                coerced = coerce_row_for_sqlalchemy(spec, raw, target_account_id=target_account_id)
                coerced.pop("id", None)
                for fk_col, parent_tbl in spec.fk_remaps:
                    old_fk = coerced.get(fk_col)
                    if old_fk is not None and parent_tbl in id_maps:
                        coerced[fk_col] = id_maps[parent_tbl].get(int(old_fk), old_fk)
                for srv_fk in spec.nullable_server_fks:
                    if srv_fk in coerced:
                        coerced[srv_fk] = None
                new_id = db.execute(insert(tbl).values(**coerced).returning(tbl.c.id)).scalar_one()
                if old_id is not None:
                    table_map[int(old_id)] = int(new_id)
            id_maps[spec.table_name] = table_map
        else:
            coerced_batch: list[dict[str, Any]] = []
            for raw in rows:
                coerced = coerce_row_for_sqlalchemy(spec, raw, target_account_id=target_account_id)
                for fk_col, parent_tbl in spec.fk_remaps:
                    old_fk = coerced.get(fk_col)
                    if old_fk is not None and parent_tbl in id_maps:
                        coerced[fk_col] = id_maps[parent_tbl].get(int(old_fk), old_fk)
                for srv_fk in spec.nullable_server_fks:
                    if srv_fk in coerced:
                        coerced[srv_fk] = None
                coerced_batch.append(coerced)
            db.execute(insert(tbl), coerced_batch)

    return id_maps
