"""SRS v1.4 Flow 11 (Settings) ORM models (ERD v1.4 §17.10 Tables 23 & 26, FR-SET-01..09).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).
DB-level CHECK constraints enforce allowed appearance materials, palettes, and text sizes.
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
from sqlalchemy.sql import func

from app.core.database import Base

ALLOWED_MATERIALS = ("gummy", "jelly", "putty")
ALLOWED_PALETTES = ("amber", "plum", "sage", "rose")
ALLOWED_TEXT_SIZES = ("compact", "standard", "large", "xlarge")
ALLOWED_THEMES = ("purple-white", "default", "calmed-light", "ocean", "sunset", "cyber", "gold")
LEGACY_THEME_MAP = {"paper-v12": "purple-white"}
ALLOWED_ASSISTANT_TONES = ("warm", "concise", "direct", "gentle")
ALLOWED_STORAGE_MODES = ("server", "local_export")


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class AccountSetting(Base):
    """ERD v1.4 Table 23 `setting` — composite PK `(account_id, key)` for wired account settings."""

    __tablename__ = "account_settings"
    __table_args__ = (
        PrimaryKeyConstraint("account_id", "key", name="pk_account_settings_account_key"),
    )

    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow_naive, server_default=func.now(), onupdate=_utcnow_naive
    )


class AccountAppearance(Base):
    """ERD v1.4 Table 26 `appearance` — server-persisted theme, material, palette, type scale, and motion."""

    __tablename__ = "account_appearances"
    __table_args__ = (
        CheckConstraint(
            "material IN ('gummy', 'jelly', 'putty')",
            name="ck_account_appearances_material",
        ),
        CheckConstraint(
            "palette IN ('amber', 'plum', 'sage', 'rose')",
            name="ck_account_appearances_palette",
        ),
        CheckConstraint(
            "text_size IN ('compact', 'standard', 'large', 'xlarge')",
            name="ck_account_appearances_text_size",
        ),
        CheckConstraint(
            "orb_material_override IS NULL OR orb_material_override IN ('gummy', 'jelly', 'putty')",
            name="ck_account_appearances_orb_material_override",
        ),
        CheckConstraint(
            "orb_palette_override IS NULL OR orb_palette_override IN ('amber', 'plum', 'sage', 'rose')",
            name="ck_account_appearances_orb_palette_override",
        ),
    )

    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    theme_id: Mapped[str] = mapped_column(
        String(48), nullable=False, default="purple-white", server_default="purple-white"
    )
    material: Mapped[str] = mapped_column(
        String(24), nullable=False, default="gummy", server_default="gummy"
    )
    palette: Mapped[str] = mapped_column(
        String(24), nullable=False, default="amber", server_default="amber"
    )
    text_size: Mapped[str] = mapped_column(
        String(16), nullable=False, default="standard", server_default="standard"
    )
    reduce_motion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    orb_material_override: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    orb_palette_override: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow_naive, server_default=func.now(), onupdate=_utcnow_naive
    )
