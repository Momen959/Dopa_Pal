"""SRS v1.4 Flow 7a (Identity & Access) ORM models (ERD v1.4 §17.1 Tables 8 & 9, FR-ACC-01..14).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).
DB-level CHECK constraints enforce:
- `account_credentials.kind IN ('password', 'google')` (TBD-07 locked: email+password base, Google optional link)
No plaintext password column and no plaintext session token column exist anywhere.
"""

from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base

ALLOWED_CREDENTIAL_KINDS = ("password", "google")


class AccountCredential(Base):
    """ERD v1.4 §17.1 Table 8 `credential` — Argon2id salted password hash & optional Google link (FR-ACC-14, TBD-07)."""

    __tablename__ = "account_credentials"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('password', 'google')",
            name="ck_account_credentials_kind",
        ),
    )

    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="password", server_default="password")
    # PHC-encoded Argon2id hash string (embeds random 16-byte salt & params); NULL only until a legacy
    # migrated account sets its real password via `/auth/claim-migrated`.
    hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Optional Google OAuth subject linked later (TBD-07: Google is optional and never the sole way in).
    google_sub: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, unique=True)
    requires_password_setup: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    verified_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AccountSession(Base):
    """ERD v1.4 §17.1 Table 9 `session` — SHA-256 hashed expiring & revocable bearer session (FR-ACC-04, FR-ACC-10).

    Rows survive sign-out with `revoked_at` set so revoked tokens stay permanently refused.
    """

    __tablename__ = "account_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True, nullable=False)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    issued_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False, index=True)
    revoked_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
