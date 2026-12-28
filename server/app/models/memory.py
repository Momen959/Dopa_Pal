from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class ChatHistoryMessage(Base):
    """Persisted conversational turn between user and DopaPal AI."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(32), default="agent")
    tools_used_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime,
        default=_utcnow_naive,
        index=True,
    )


class UserMemory(Base):
    """Long-term dynamic identity, schedule, and preference memory per user."""

    __tablename__ = "user_memories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(64), index=True)
    fact_key: Mapped[str] = mapped_column(String(128), index=True)
    fact_value: Mapped[str] = mapped_column(String(500))
    confidence: Mapped[float] = mapped_column(Float, default=0.8)
    source_excerpt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime,
        default=_utcnow_naive,
        onupdate=_utcnow_naive,
    )


class PendingAgentAction(Base):
    """Confirmation-gated agent action awaiting explicit user approval."""

    __tablename__ = "agent_pending_actions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tool_name: Mapped[str] = mapped_column(String(64), index=True)
    summary: Mapped[str] = mapped_column(String(500))
    arguments_json: Mapped[dict] = mapped_column(JSON, default=dict)
    preview_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    result_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=_utcnow_naive, index=True)
    expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime,
        default=lambda: _utcnow_naive() + datetime.timedelta(hours=24),
        nullable=True,
        index=True,
    )
    resolved_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)


class TaskDraft(Base):
    """SRS v1.2 Flow 1 capture draft awaiting explicit user confirmation before creating a task."""

    __tablename__ = "task_drafts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source_type: Mapped[str] = mapped_column(String(50), default="assistant")
    source_message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    deadline: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    deadline_matched_text: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    deadline_ambiguous: Mapped[bool] = mapped_column(Boolean, default=False)
    no_deadline_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    estimated_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    energy_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    intensity_class: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    interest_tag: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    external_provider: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    external_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    blocks_json: Mapped[list] = mapped_column(JSON, default=list)
    parse_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    created_task_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=_utcnow_naive, index=True)
    confirmed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
