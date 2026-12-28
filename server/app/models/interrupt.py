"""Flow 3 (Interruptions) persistence models implementing SRS v1.4 FR-INT-01..10 & ERD v1.4.

All four new tables carry a non-null `account_id` (FK -> users.id ON DELETE CASCADE)
so Focus Mode, Notification Preferences, Interrupt Events, and the Bubble Queue live on the
server and survive restarts cleanly (FR-ACC-01, FR-INT-05, FR-INT-06, AC-INT-03, AC-INT-04).
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    JSON,
    PrimaryKeyConstraint,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base

ALLOWED_INTERRUPT_CLASSES = ("checkup", "closeout", "hard_deadline")


class InterruptEvent(Base):
    """ERD v1.4 `interrupt_event`: strictly limited to the three interrupt classes."""

    __tablename__ = "interrupt_events"
    __table_args__ = (
        CheckConstraint(
            "cls IN ('checkup', 'closeout', 'hard_deadline')",
            name="ck_interrupt_events_cls_three_only",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cls: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    subject_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    dedup_key: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    payload_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # 'held' (during focus mode) | 'delivered' | 'acted' | 'suppressed'
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="delivered", index=True)
    raised_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False
    )
    delivered_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    acted_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    fired_once: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_speech: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class NotificationPreference(Base):
    """ERD v1.4 `notification_preference`: per-account, per-class server-stored toggle."""

    __tablename__ = "notification_preferences"
    __table_args__ = (
        PrimaryKeyConstraint("account_id", "cls", name="pk_notification_preferences_account_cls"),
        CheckConstraint(
            "cls IN ('checkup', 'closeout', 'hard_deadline')",
            name="ck_notification_preferences_cls_three_only",
        ),
    )

    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cls: Mapped[str] = mapped_column(String(24), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class FocusModeRecord(Base):
    """ERD v1.4 `focus_mode`: server-persisted focus block that survives app/server restart."""

    __tablename__ = "focus_modes"

    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    started_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    ends_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
    priority_boost: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class BubbleQueueItem(Base):
    """Class Diagram `HeldQueue` / `Bubble`: quiet waiting items that never interrupt, pulse, sound, or speak."""

    __tablename__ = "bubble_queue_items"

    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # e.g. 'sync_findings', 'pp_earned', 'assistant_proposal', 'orb_remark', 'overdue_task', 'reminder'
    kind: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    subject_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payload_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # 'waiting' | 'seen' | 'dismissed'
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="waiting", index=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False
    )
    opened_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
