"""Flow 7b Part 2 — Onboarding & Shared Conversation Engine persistence models
(SRS v1.4 FR-ONB-01..18, ERD v1.4 §5 Table 3 `onboarding_session` & `onboarding_answer`).

Every table carries a non-null `account_id` (FK -> users.id) and lives inside the
31-table person-data manifest so local-mode accounts persist ZERO rows on PostgreSQL.
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    PrimaryKeyConstraint,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


ALLOWED_CONVERSATION_DEPTHS = ("onboarding", "checkup", "closeout")
ALLOWED_INPUT_MODES = ("voice", "text")
ALLOWED_INPUT_CHANNELS = ("tap", "voice", "text", "skip")


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class OnboardingSession(Base):
    """ERD v1.4 §5 `onboarding_session`: one resumable pass through the shared conversation engine at a depth."""

    __tablename__ = "onboarding_sessions"
    __table_args__ = (
        CheckConstraint(
            "depth IN ('onboarding', 'checkup', 'closeout')",
            name="ck_onboarding_sessions_depth",
        ),
        CheckConstraint("cursor >= 0", name="ck_onboarding_sessions_cursor"),
        CheckConstraint(
            "input_mode IN ('voice', 'text')",
            name="ck_onboarding_sessions_input_mode",
        ),
    )

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    depth: Mapped[str] = mapped_column(String(24), nullable=False, default="onboarding")
    cursor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="voice")
    repeat_counts_json: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False, default=_utcnow_naive)
    completed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)


class OnboardingAnswer(Base):
    """ERD v1.4 §5 `onboarding_answer`: one answer per (session_id, question_id).

    FR-ONB-12: when `skipped=True`, `value` MUST remain NULL — never filled with a default.
    """

    __tablename__ = "onboarding_answers"
    __table_args__ = (
        PrimaryKeyConstraint("session_id", "question_id", name="pk_onboarding_answers_session_question"),
        CheckConstraint(
            "input_channel IN ('tap', 'voice', 'text', 'skip')",
            name="ck_onboarding_answers_input_channel",
        ),
    )

    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("onboarding_sessions.session_id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    input_channel: Mapped[str] = mapped_column(String(16), nullable=False, default="tap")
    answered_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False, default=_utcnow_naive)
