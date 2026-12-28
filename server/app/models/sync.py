"""SRS v1.4 Flow 4 (The Daily Sync Queue) ORM models (ERD v1.4 §17.4, FR-SYN-01..13).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).
DB-level CHECK constraints enforce:
- `sync_runs.trigger IN ('schedule', 'manual')`
- `sync_queue_items.provider IN ('google', 'notion', 'jira')`
- `sync_queue_items.state IN ('queued', 'kept', 'dismissed')`
- `dismissal_records.reason IN ('not_work', 'not_mine')`
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base

ALLOWED_SYNC_PROVIDERS = ("google", "notion", "jira")
ALLOWED_SYNC_TRIGGERS = ("schedule", "manual")
ALLOWED_QUEUE_STATES = ("queued", "kept", "dismissed")
ALLOWED_DISMISSAL_REASONS = ("not_work", "not_mine")


class SyncRun(Base):
    """ERD v1.4 §17.4 `sync_run` — one scheduled or manual sync execution across connected services."""

    __tablename__ = "sync_runs"
    __table_args__ = (
        CheckConstraint(
            "trigger IN ('schedule', 'manual')",
            name="ck_sync_runs_trigger",
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    trigger: Mapped[str] = mapped_column(String(24), nullable=False)
    results: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    finished_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)


class SyncQueueItem(Base):
    """ERD v1.4 §17.4 `queue_item` — staged external item awaiting Keep or Dismiss (FR-SYN-01..09)."""

    __tablename__ = "sync_queue_items"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "provider",
            "external_id",
            name="uq_sync_queue_items_account_provider_ext",
        ),
        CheckConstraint(
            "provider IN ('google', 'notion', 'jira')",
            name="ck_sync_queue_items_provider",
        ),
        CheckConstraint(
            "state IN ('queued', 'kept', 'dismissed')",
            name="ck_sync_queue_items_state",
        ),
    )

    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("integration_tokens.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    sub_source: Mapped[Optional[str]] = mapped_column(String(48), nullable=True, index=True)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    external_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    raw_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    item_date: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    deadline_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    interest_tag: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    draft_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("task_drafts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    found_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class DismissalRecord(Base):
    """ERD v1.4 §17.4 `dismissal_record` — permanent per-item refusal with two categories (FR-SYN-05, 06, 08)."""

    __tablename__ = "dismissal_records"
    __table_args__ = (
        CheckConstraint(
            "reason IN ('not_work', 'not_mine')",
            name="ck_dismissal_records_reason",
        ),
    )

    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), primary_key=True, nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), primary_key=True, nullable=False)
    reason: Mapped[str] = mapped_column(String(24), nullable=False)
    item_shape: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    recorded_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class SourceLink(Base):
    """ERD v1.4 §17.4 `source_link` — links a confirmed Task to its external source item (UC-SYN-02)."""

    __tablename__ = "source_links"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "provider",
            "external_id",
            name="uq_source_links_account_provider_ext",
        ),
    )

    link_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    external_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    may_propagate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    last_propagated_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime, nullable=True
    )
