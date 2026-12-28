"""DopaPal v1.4 Flow 4 (The Daily Sync Queue): sync_runs, sync_queue_items,
dismissal_records, source_links, and additive external link columns on task_drafts
(FR-SYN-01..13, ERD v1.4 §17.4).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).

Revision ID: 0005_v1_4_flow4_sync_queue
Revises: 0004_v1_4_flow3_interruptions
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0005_v1_4_flow4_sync_queue"
down_revision = "0004_v1_4_flow3_interruptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # 1. `sync_runs` — scheduled or manual sync execution log per account
    if not inspector.has_table("sync_runs"):
        op.create_table(
            "sync_runs",
            sa.Column("run_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("started_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("trigger", sa.String(length=24), nullable=False),
            sa.Column("results", sa.JSON(), nullable=False),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "trigger IN ('schedule', 'manual')",
                name="ck_sync_runs_trigger",
            ),
        )
        op.create_index("ix_sync_runs_account_id", "sync_runs", ["account_id"])

    # 2. `sync_queue_items` — staged items awaiting Keep or Dismiss (FR-SYN-01..09)
    if not inspector.has_table("sync_queue_items"):
        op.create_table(
            "sync_queue_items",
            sa.Column("item_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_id", sa.Integer(), sa.ForeignKey("integration_tokens.id", ondelete="SET NULL"), nullable=True),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("sub_source", sa.String(length=48), nullable=True),
            sa.Column("external_id", sa.String(length=255), nullable=False),
            sa.Column("external_url", sa.String(length=500), nullable=True),
            sa.Column("title", sa.String(length=500), nullable=False),
            sa.Column("raw_text", sa.Text(), nullable=True),
            sa.Column("item_date", sa.Date(), nullable=True),
            sa.Column("deadline_at", sa.DateTime(), nullable=True),
            sa.Column("interest_tag", sa.String(length=100), nullable=True),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0.5"),
            sa.Column("state", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("draft_id", sa.String(length=64), sa.ForeignKey("task_drafts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("found_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint(
                "account_id",
                "provider",
                "external_id",
                name="uq_sync_queue_items_account_provider_ext",
            ),
            sa.CheckConstraint(
                "provider IN ('google', 'notion', 'jira')",
                name="ck_sync_queue_items_provider",
            ),
            sa.CheckConstraint(
                "state IN ('queued', 'kept', 'dismissed')",
                name="ck_sync_queue_items_state",
            ),
        )
        op.create_index("ix_sync_queue_items_account_id", "sync_queue_items", ["account_id"])
        op.create_index("ix_sync_queue_items_provider", "sync_queue_items", ["provider"])
        op.create_index("ix_sync_queue_items_sub_source", "sync_queue_items", ["sub_source"])
        op.create_index("ix_sync_queue_items_state", "sync_queue_items", ["state"])
        op.create_index("ix_sync_queue_items_draft_id", "sync_queue_items", ["draft_id"])

    # 3. `dismissal_records` — permanent refusal record (FR-SYN-05, 06, 08)
    if not inspector.has_table("dismissal_records"):
        op.create_table(
            "dismissal_records",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_id", sa.String(length=255), nullable=False),
            sa.Column("reason", sa.String(length=24), nullable=False),
            sa.Column("item_shape", sa.String(length=120), nullable=True),
            sa.Column("recorded_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint(
                "account_id",
                "provider",
                "external_id",
                name="pk_dismissal_records_account_provider_ext",
            ),
            sa.CheckConstraint(
                "reason IN ('not_work', 'not_mine')",
                name="ck_dismissal_records_reason",
            ),
        )

    # 4. `source_links` — links confirmed Tasks back to external source items (UC-SYN-02)
    if not inspector.has_table("source_links"):
        op.create_table(
            "source_links",
            sa.Column("link_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_id", sa.String(length=255), nullable=False),
            sa.Column("external_url", sa.String(length=500), nullable=True),
            sa.Column("may_propagate", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("last_propagated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint(
                "account_id",
                "provider",
                "external_id",
                name="uq_source_links_account_provider_ext",
            ),
        )
        op.create_index("ix_source_links_account_id", "source_links", ["account_id"])
        op.create_index("ix_source_links_task_id", "source_links", ["task_id"])

    # 5. Additive nullable external-link columns on `task_drafts` so kept drafts create `source_links` on confirm
    if inspector.has_table("task_drafts"):
        existing_cols = {c["name"] for c in inspector.get_columns("task_drafts")}
        with op.batch_alter_table("task_drafts") as batch_op:
            if "external_provider" not in existing_cols:
                batch_op.add_column(sa.Column("external_provider", sa.String(length=50), nullable=True))
            if "external_id" not in existing_cols:
                batch_op.add_column(sa.Column("external_id", sa.String(length=255), nullable=True))
            if "external_url" not in existing_cols:
                batch_op.add_column(sa.Column("external_url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    if inspector.has_table("task_drafts"):
        existing_cols = {c["name"] for c in inspector.get_columns("task_drafts")}
        with op.batch_alter_table("task_drafts") as batch_op:
            for col in ("external_url", "external_id", "external_provider"):
                if col in existing_cols:
                    batch_op.drop_column(col)

    for tbl in ("source_links", "dismissal_records", "sync_queue_items", "sync_runs"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
