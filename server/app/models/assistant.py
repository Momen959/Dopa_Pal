"""SRS v1.4 Flow 5 (The In-App Assistant) ORM models (ERD v1.4 §17.5, FR-AST-01..09).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).
DB-level CHECK constraints enforce:
- `assistant_proposals.state IN ('pending', 'accepted', 'cancelled', 'expired')` (ERD v1.4 Table 19).
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base

ALLOWED_PROPOSAL_STATES = ("pending", "accepted", "cancelled", "expired")


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class AssistantConversation(Base):
    """ERD v1.4 Table 17 `conversation` — scoped conversation container per account."""

    __tablename__ = "assistant_conversations"

    conversation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    started_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class AssistantProposal(Base):
    """ERD v1.4 Table 19 `proposal` — atomic structural ChangeSet awaiting user confirmation.

    - `account_id`: non-null FK -> users.id (FR-ACC-01, FR-AST-09).
    - `changes`: JSON ChangeSet holding items[], snapshots, affected IDs, edit diffs, and split rationale.
    - `parent_proposal_id`: points to the previous proposal when created by an edit (FR-AST-08).
    - `expires_at`: non-null expiry timestamp enforced server-side on accept & listing (FR-AST-06).
    - `state`: DB CHECK enforced to ('pending', 'accepted', 'cancelled', 'expired').
    """

    __tablename__ = "assistant_proposals"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'accepted', 'cancelled', 'expired')",
            name="ck_assistant_proposals_state",
        ),
    )

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("assistant_conversations.conversation_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    parent_proposal_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("assistant_proposals.proposal_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    changes: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    result_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow_naive, server_default=func.now(), index=True
    )
    expires_at: Mapped[datetime.datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: _utcnow_naive() + datetime.timedelta(hours=24),
        index=True,
    )
    state: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", server_default="pending", index=True
    )
    resolved_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
