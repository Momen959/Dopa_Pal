"""SQLAlchemy models for Focus Orb hardware devices, Leave-Home RFID checklist, and Door Node logs."""

from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class OrbDevice(Base):
    """Paired physical or virtual Focus Orb / Wireless Door Node device."""

    __tablename__ = "orb_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), default="Focus Orb")
    device_type: Mapped[str] = mapped_column(String(32), default="focus_orb")  # "focus_orb" | "door_node"
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    token_hint: Mapped[str] = mapped_column(String(32), default="")
    is_online: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    # Active display & safety settings
    current_state: Mapped[str] = mapped_column(String(32), default="idle")
    brightness_limit: Mapped[int] = mapped_column(Integer, default=80)
    quiet_hours_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    quiet_start: Mapped[str] = mapped_column(String(8), default="22:00")
    quiet_end: Mapped[str] = mapped_column(String(8), default="07:00")
    alerts_muted: Mapped[bool] = mapped_column(Boolean, default=False)
    presence_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Synchronized sprint session state
    active_sub_block_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    session_started_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    session_end_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    remaining_seconds_snapshot: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_spoken_tip: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=_utcnow_naive)


class ChecklistItem(Base):
    """Phase 2 Smart Leave-Home checklist item tied to an RFID tag UID."""

    __tablename__ = "checklist_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    rfid_uid: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    is_armed: Mapped[bool] = mapped_column(Boolean, default=True)
    is_scanned: Mapped[bool] = mapped_column(Boolean, default=False)
    last_scanned_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=_utcnow_naive)


class DoorAlertLog(Base):
    """Phase 2 Wireless Door Node event and missing-item alert history."""

    __tablename__ = "door_alert_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[Optional[int]] = mapped_column(ForeignKey("orb_devices.id", ondelete="SET NULL"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), default="door_opened")
    missing_items_json: Mapped[list] = mapped_column(JSON, default=list)
    alert_triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=_utcnow_naive, index=True)
