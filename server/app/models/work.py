"""SRS v1.4 Flow 8 (Managing & Moving Work) ORM models (ERD v1.4 §17.3, FR-TSK-01..16).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).
DB-level CHECK constraints enforce:
- `spread_proposals.cause IN ('deadline', 'duration', 'move')`
- `propagation_jobs.provider IN ('google', 'notion', 'jira')`
- `propagation_jobs.target_state IN ('completed', 'pending', 'deleted')`
- `propagation_jobs.status IN ('pending', 'succeeded', 'failed')`
- `pp_ledger_entries.kind IN ('task_complete', 'block_complete')`
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base

ALLOWED_SPREAD_CAUSES = ("deadline", "duration", "move")
ALLOWED_PROPAGATION_PROVIDERS = ("google", "notion", "jira")
ALLOWED_PROPAGATION_STATES = ("completed", "pending", "deleted")
ALLOWED_PROPAGATION_STATUSES = ("pending", "succeeded", "failed")
ALLOWED_PP_KINDS = ("task_complete", "block_complete")


class SpreadProposal(Base):
    """ERD v1.4 §17.3 `spread_proposal` (p. 32) — deadline/block spread preview awaiting confirm/cancel (FR-TSK-02, 03, 06)."""

    __tablename__ = "spread_proposals"
    __table_args__ = (
        CheckConstraint(
            "cause IN ('deadline', 'duration', 'move')",
            name="ck_spread_proposals_cause",
        ),
    )

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cause: Mapped[str] = mapped_column(String(24), nullable=False)
    old_deadline: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    proposed_deadline: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    old_blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    confirmed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)


class TaskMoveRecord(Base):
    """FR-TSK-14: durable history recording when a task moved to tomorrow and from which date."""

    __tablename__ = "task_move_records"

    move_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    to_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    moved_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class PropagationJob(Base):
    """FR-TSK-10, FR-TSK-11, AC-TSK-08: automatic state propagation to linked external services with failure reporting & retry."""

    __tablename__ = "propagation_jobs"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('google', 'notion', 'jira')",
            name="ck_propagation_jobs_provider",
        ),
        CheckConstraint(
            "target_state IN ('completed', 'pending', 'deleted')",
            name="ck_propagation_jobs_target_state",
        ),
        CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed')",
            name="ck_propagation_jobs_status",
        ),
    )

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    target_state: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
    succeeded_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)


class PPLedgerEntry(Base):
    """FR-TSK-04, FR-TSK-12, AC-TSK-03: idempotent Productivity Points award ledger (unique dedup_key ensures PP awarded once)."""

    __tablename__ = "pp_ledger_entries"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('task_complete', 'block_complete')",
            name="ck_pp_ledger_entries_kind",
        ),
    )

    entry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    block_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("sub_blocks.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    base_pp: Mapped[int] = mapped_column(Integer, nullable=False)
    multiplier: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1.0")
    awarded_pp: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
