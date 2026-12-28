"""Flow 2 (The Day) persistence models implementing SRS v1.4 FR-DAY-01..22 & ERD v1.4.

Every table created in Flow 2+ carries a non-null `account_id` (FK -> users.id)
so Flow 7 auth/isolation requires zero query retrofits (FR-ACC-01).
"""

from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    PrimaryKeyConstraint,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class DayRecord(Base):
    """ERD v1.4 Table 12 `day_record`: exactly one record per (account_id, day)."""

    __tablename__ = "day_records"
    __table_args__ = (
        PrimaryKeyConstraint("account_id", "day", name="pk_day_records_account_day"),
    )

    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day: Mapped[datetime.date] = mapped_column(Date, nullable=False, index=True)
    balance_set: Mapped[int] = mapped_column(Integer, nullable=False, default=70)
    balance_spent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkup_answers: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    checkup_status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    # NULL until close-out runs (TBD-11); then 'opened', 'continued', or 'accepted'.
    closeout_outcome: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    completed_summary: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    moved: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    end_of_day_hour: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ProfileField(Base):
    """ERD v1.4 Table 10 `profile_field`: one row per (account_id, facet) with source & date."""

    __tablename__ = "profile_fields"
    __table_args__ = (
        PrimaryKeyConstraint("account_id", "facet", name="pk_profile_fields_account_facet"),
    )

    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    facet: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    recorded_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False
    )
    provisional_until: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(), nullable=True
    )


class EnergyCalibrationLog(Base):
    """FR-DAY-07 / AC-DAY-03: records estimated vs actual cost per completion to refine future pricing."""

    __tablename__ = "energy_calibration_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sub_block_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sub_blocks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    intensity_class: Mapped[str] = mapped_column(String(64), nullable=False)
    estimated_cost: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_cost: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    recorded_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False
    )


class DayResizeProposal(Base):
    """FR-DAY-12 / AC-DAY-05: check-up proposed day resize shown before moving anything."""

    __tablename__ = "day_resize_proposals"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day: Mapped[datetime.date] = mapped_column(Date, nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    proposed_balance: Mapped[int] = mapped_column(Integer, nullable=False)
    proposed_moves: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False
    )
    resolved_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(), nullable=True)
