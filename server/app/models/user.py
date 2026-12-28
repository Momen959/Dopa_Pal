from __future__ import annotations

import datetime
from typing import List, Optional, TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, String, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.task import Task
    from app.models.state import StateLog
    from app.models.reward import Reward
    from app.models.integration import IntegrationToken


class User(Base):
    """Account table (`ERD v1.4` §17.1 Table 7 `account`, FR-ACC-01..14).

    Kept on existing table name `users` for strictly additive migration compatibility (C-03)
    so every existing foreign key and row from Flows 1-8 & 11 stays intact.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "state IN ('active', 'deleting', 'deleted')",
            name="ck_users_state",
        ),
        CheckConstraint(
            "storage_mode IN ('server', 'device')",
            name="ck_users_storage_mode",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(10), default="en")
    # Flow 7b Part 2 additive locale & onboarding columns (FR-LOC-04, FR-LOC-10, FR-ONB-01)
    spoken_language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    locale_detected: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    onboarding_completed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    wake_time_pref: Mapped[datetime.time] = mapped_column(Time)
    # Flow 7a additive account columns (ERD v1.4 Table 7)
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", server_default="active")
    storage_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="server", server_default="server")
    storage_mode_chosen_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    last_used_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    # Relationships
    tasks: Mapped[List["Task"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    state_logs: Mapped[List["StateLog"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    rewards: Mapped[List["Reward"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    integration_tokens: Mapped[List["IntegrationToken"]] = relationship(back_populates="user", cascade="all, delete-orphan")
