"""Flow 7b (Storage) durable move journal model.

Implementation safety protocol extending SRS v1.4 FR-ACC-08 & AC-ACC-05:
SRS v1.4 requires verification before removing the source copy (`FR-ACC-08`) but defines no
mid-move rollback or crash recovery. `StorageMoveJournal` records every phase boundary
(`started` -> `copied` -> `verified` -> `flipped` -> `completed` | `rolled_back` | `failed`)
with per-table row counts and SHA-256 checksums so a crash mid-move always recovers cleanly
on next startup (source stays authoritative until the single-transaction `flipped` commit).
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class StorageMoveJournal(Base):
    """Server-side durable journal for storage moves (always server-side; carries non-null account_id)."""

    __tablename__ = "storage_move_journals"
    __table_args__ = (
        CheckConstraint(
            "direction IN ('server_to_device', 'device_to_server')",
            name="ck_storage_move_journals_direction",
        ),
        CheckConstraint(
            "source_mode IN ('server', 'device')",
            name="ck_storage_move_journals_source_mode",
        ),
        CheckConstraint(
            "target_mode IN ('server', 'device')",
            name="ck_storage_move_journals_target_mode",
        ),
        CheckConstraint(
            "state IN ('started', 'copied', 'verified', 'flipped', 'completed', 'rolled_back', 'failed')",
            name="ck_storage_move_journals_state",
        ),
        Index("ix_storage_move_journals_account_state", "account_id", "state"),
    )

    move_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    direction: Mapped[str] = mapped_column(String(32), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    target_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="started")
    source_counts_json: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    source_checksums_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    dest_counts_json: Mapped[Optional[dict[str, int]]] = mapped_column(JSON, nullable=True)
    dest_checksums_json: Mapped[Optional[dict[str, str]]] = mapped_column(JSON, nullable=True)
    verified_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    flipped_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    purged_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    error_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), onupdate=func.now(), nullable=False
    )
