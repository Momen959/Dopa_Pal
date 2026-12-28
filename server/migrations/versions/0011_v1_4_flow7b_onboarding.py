"""DopaPal v1.4 Flow 7b Part 2 (Onboarding & Localization): `onboarding_sessions`,
`onboarding_answers`, and additive locale/onboarding columns on `users`
(FR-ONB-01..18, FR-LOC-01..11, ERD v1.4 §5 Table 3).

Revision ID: 0011_v1_4_flow7b_onboarding
Revises: 0010_v1_4_flow7b_storage
Create Date: 2026-12-28 23:10:00
"""

from __future__ import annotations

import datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_v1_4_flow7b_onboarding"
down_revision: Union[str, Sequence[str], None] = "0010_v1_4_flow7b_storage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    user_cols = {c["name"] for c in inspector.get_columns("users")}

    # 1. Additive nullable columns on `users` (preserves all existing rows!)
    if "spoken_language" not in user_cols:
        op.add_column("users", sa.Column("spoken_language", sa.String(length=10), nullable=True))
    if "locale_detected" not in user_cols:
        op.add_column("users", sa.Column("locale_detected", sa.String(length=10), nullable=True))
    if "onboarding_completed_at" not in user_cols:
        op.add_column("users", sa.Column("onboarding_completed_at", sa.DateTime(), nullable=True))

    # Backfill existing pre-Flow-7b-Part-2 users so migrated accounts are not unexpectedly
    # blocked behind first-time onboarding while every newly registered account starts with NULL.
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    op.execute(
        sa.text(
            "UPDATE users SET onboarding_completed_at = :now "
            "WHERE onboarding_completed_at IS NULL"
        ).bindparams(now=now)
    )

    # 2. `onboarding_sessions` (ERD v1.4 §5 Table 3, non-null account_id)
    if not inspector.has_table("onboarding_sessions"):
        op.create_table(
            "onboarding_sessions",
            sa.Column("session_id", sa.String(length=64), primary_key=True),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("depth", sa.String(length=24), nullable=False, server_default="onboarding"),
            sa.Column("cursor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("input_mode", sa.String(length=16), nullable=False, server_default="voice"),
            sa.Column("repeat_counts_json", sa.JSON(), nullable=False),
            sa.Column("started_at", sa.DateTime(), nullable=False),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "depth IN ('onboarding', 'checkup', 'closeout')",
                name="ck_onboarding_sessions_depth",
            ),
            sa.CheckConstraint("cursor >= 0", name="ck_onboarding_sessions_cursor"),
            sa.CheckConstraint(
                "input_mode IN ('voice', 'text')",
                name="ck_onboarding_sessions_input_mode",
            ),
        )
        op.create_index("ix_onboarding_sessions_account_id", "onboarding_sessions", ["account_id"])

    # 3. `onboarding_answers` (ERD v1.4 §5 Table 3, non-null account_id)
    if not inspector.has_table("onboarding_answers"):
        op.create_table(
            "onboarding_answers",
            sa.Column(
                "session_id",
                sa.String(length=64),
                sa.ForeignKey("onboarding_sessions.session_id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("question_id", sa.String(length=64), nullable=False),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("value", sa.JSON(), nullable=True),
            sa.Column("skipped", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("input_channel", sa.String(length=16), nullable=False, server_default="tap"),
            sa.Column("answered_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("session_id", "question_id", name="pk_onboarding_answers_session_question"),
            sa.CheckConstraint(
                "input_channel IN ('tap', 'voice', 'text', 'skip')",
                name="ck_onboarding_answers_input_channel",
            ),
        )
        op.create_index("ix_onboarding_answers_account_id", "onboarding_answers", ["account_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("onboarding_answers"):
        op.drop_table("onboarding_answers")
    if inspector.has_table("onboarding_sessions"):
        op.drop_table("onboarding_sessions")
    user_cols = {c["name"] for c in inspector.get_columns("users")}
    if "onboarding_completed_at" in user_cols:
        op.drop_column("users", "onboarding_completed_at")
    if "locale_detected" in user_cols:
        op.drop_column("users", "locale_detected")
    if "spoken_language" in user_cols:
        op.drop_column("users", "spoken_language")
