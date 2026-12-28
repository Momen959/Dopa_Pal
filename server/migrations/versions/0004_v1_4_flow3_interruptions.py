"""DopaPal v1.4 Flow 3 (Interruptions): interrupt_events, notification_preferences,
focus_modes, and bubble_queue_items (FR-INT-01..10, ERD v1.4).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).

Revision ID: 0004_v1_4_flow3_interruptions
Revises: 0003_v1_4_flow2_the_day
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0004_v1_4_flow3_interruptions"
down_revision = "0003_v1_4_flow2_the_day"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # 1. `interrupt_events` — strictly restricted to the three interrupt classes
    if not inspector.has_table("interrupt_events"):
        op.create_table(
            "interrupt_events",
            sa.Column("event_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cls", sa.String(length=24), nullable=False),
            sa.Column("subject_id", sa.Integer(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True),
            sa.Column("dedup_key", sa.String(length=120), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("message", sa.String(length=500), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="delivered"),
            sa.Column("raised_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("delivered_at", sa.DateTime(), nullable=True),
            sa.Column("acted_at", sa.DateTime(), nullable=True),
            sa.Column("fired_once", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("allow_speech", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.CheckConstraint(
                "cls IN ('checkup', 'closeout', 'hard_deadline')",
                name="ck_interrupt_events_cls_three_only",
            ),
        )
        op.create_index("ix_interrupt_events_account_id", "interrupt_events", ["account_id"])
        op.create_index("ix_interrupt_events_cls", "interrupt_events", ["cls"])
        op.create_index("ix_interrupt_events_subject_id", "interrupt_events", ["subject_id"])
        op.create_index("ix_interrupt_events_dedup_key", "interrupt_events", ["dedup_key"])
        op.create_index("ix_interrupt_events_status", "interrupt_events", ["status"])

    # 2. `notification_preferences` — composite PK (account_id, cls), server-stored (FR-INT-05)
    if not inspector.has_table("notification_preferences"):
        op.create_table(
            "notification_preferences",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cls", sa.String(length=24), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("account_id", "cls", name="pk_notification_preferences_account_cls"),
            sa.CheckConstraint(
                "cls IN ('checkup', 'closeout', 'hard_deadline')",
                name="ck_notification_preferences_cls_three_only",
            ),
        )
        op.create_index("ix_notification_preferences_account_id", "notification_preferences", ["account_id"])

    # 3. `focus_modes` — PK account_id, server-persisted across restarts (FR-INT-06)
    if not inspector.has_table("focus_modes"):
        op.create_table(
            "focus_modes",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False),
            sa.Column("on", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("ends_at", sa.DateTime(), nullable=True),
            sa.Column("priority_boost", sa.Float(), nullable=False, server_default="1.0"),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )

    # 4. `bubble_queue_items` — quiet non-interrupt queue stored on server (FR-INT-02, 08, 09)
    if not inspector.has_table("bubble_queue_items"):
        op.create_table(
            "bubble_queue_items",
            sa.Column("item_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(length=48), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("body", sa.String(length=500), nullable=True),
            sa.Column("subject_id", sa.String(length=64), nullable=True),
            sa.Column("payload_json", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="waiting"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("opened_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_bubble_queue_items_account_id", "bubble_queue_items", ["account_id"])
        op.create_index("ix_bubble_queue_items_kind", "bubble_queue_items", ["kind"])
        op.create_index("ix_bubble_queue_items_status", "bubble_queue_items", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    for tbl in ("bubble_queue_items", "focus_modes", "notification_preferences", "interrupt_events"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
