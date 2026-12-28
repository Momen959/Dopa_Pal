"""DopaPal v1.4 Flow 8 (Managing & Moving Work): spread_proposals, task_move_records,
propagation_jobs, pp_ledger_entries, and additive move tracking on tasks
(FR-TSK-01..16, ERD v1.4 §17.3).

Revision ID: 0008_v1_4_flow8_tasks
Revises: 0007_v1_4_flow11_settings
Create Date: 2026-12-28

Strictly additive migration (C-03). Every new table carries a non-null `account_id`
referencing `users.id` (FR-ACC-01).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_v1_4_flow8_tasks"
down_revision = "0007_v1_4_flow11_settings"
branch_labels = None
depends_on = None


def _table_exists(bind, table_name: str) -> bool:
    return sa.inspect(bind).has_table(table_name)


def _column_exists(bind, table_name: str, column_name: str) -> bool:
    cols = {c["name"] for c in sa.inspect(bind).get_columns(table_name)}
    return column_name in cols


def upgrade() -> None:
    bind = op.get_bind()

    if _table_exists(bind, "tasks"):
        if not _column_exists(bind, "tasks", "moved_from_date"):
            op.add_column("tasks", sa.Column("moved_from_date", sa.Date(), nullable=True))
        if not _column_exists(bind, "tasks", "moved_count"):
            op.add_column(
                "tasks",
                sa.Column("moved_count", sa.Integer(), nullable=False, server_default="0"),
            )

    if not _table_exists(bind, "spread_proposals"):
        op.create_table(
            "spread_proposals",
            sa.Column("proposal_id", sa.String(length=64), primary_key=True),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "task_id",
                sa.Integer(),
                sa.ForeignKey("tasks.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("cause", sa.String(length=24), nullable=False),
            sa.Column("old_deadline", sa.DateTime(), nullable=True),
            sa.Column("proposed_deadline", sa.DateTime(), nullable=True),
            sa.Column("old_blocks", sa.JSON(), nullable=False),
            sa.Column("blocks", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("confirmed_at", sa.DateTime(), nullable=True),
            sa.Column("cancelled_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "cause IN ('deadline', 'duration', 'move')",
                name="ck_spread_proposals_cause",
            ),
        )
        op.create_index("ix_spread_proposals_account_id", "spread_proposals", ["account_id"])
        op.create_index("ix_spread_proposals_task_id", "spread_proposals", ["task_id"])

    if not _table_exists(bind, "task_move_records"):
        op.create_table(
            "task_move_records",
            sa.Column("move_id", sa.String(length=64), primary_key=True),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "task_id",
                sa.Integer(),
                sa.ForeignKey("tasks.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("from_date", sa.Date(), nullable=False),
            sa.Column("to_date", sa.Date(), nullable=False),
            sa.Column("reason", sa.String(length=120), nullable=True),
            sa.Column("moved_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_task_move_records_account_id", "task_move_records", ["account_id"])
        op.create_index("ix_task_move_records_task_id", "task_move_records", ["task_id"])

    if not _table_exists(bind, "propagation_jobs"):
        op.create_table(
            "propagation_jobs",
            sa.Column("job_id", sa.String(length=64), primary_key=True),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "task_id",
                sa.Integer(),
                sa.ForeignKey("tasks.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_id", sa.String(length=255), nullable=False),
            sa.Column("target_state", sa.String(length=24), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("next_retry_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("succeeded_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "provider IN ('google', 'notion', 'jira')",
                name="ck_propagation_jobs_provider",
            ),
            sa.CheckConstraint(
                "target_state IN ('completed', 'pending', 'deleted')",
                name="ck_propagation_jobs_target_state",
            ),
            sa.CheckConstraint(
                "status IN ('pending', 'succeeded', 'failed')",
                name="ck_propagation_jobs_status",
            ),
        )
        op.create_index("ix_propagation_jobs_account_id", "propagation_jobs", ["account_id"])
        op.create_index("ix_propagation_jobs_task_id", "propagation_jobs", ["task_id"])
        op.create_index("ix_propagation_jobs_status", "propagation_jobs", ["status"])

    if not _table_exists(bind, "pp_ledger_entries"):
        op.create_table(
            "pp_ledger_entries",
            sa.Column("entry_id", sa.String(length=64), primary_key=True),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "task_id",
                sa.Integer(),
                sa.ForeignKey("tasks.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "block_id",
                sa.Integer(),
                sa.ForeignKey("sub_blocks.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("kind", sa.String(length=32), nullable=False),
            sa.Column("dedup_key", sa.String(length=128), nullable=False, unique=True),
            sa.Column("base_pp", sa.Integer(), nullable=False),
            sa.Column("multiplier", sa.Float(), nullable=False, server_default="1.0"),
            sa.Column("awarded_pp", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "kind IN ('task_complete', 'block_complete')",
                name="ck_pp_ledger_entries_kind",
            ),
        )
        op.create_index("ix_pp_ledger_entries_account_id", "pp_ledger_entries", ["account_id"])
        op.create_index("ix_pp_ledger_entries_task_id", "pp_ledger_entries", ["task_id"])
        op.create_index("ix_pp_ledger_entries_dedup_key", "pp_ledger_entries", ["dedup_key"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()

    if _table_exists(bind, "pp_ledger_entries"):
        op.drop_table("pp_ledger_entries")
    if _table_exists(bind, "propagation_jobs"):
        op.drop_table("propagation_jobs")
    if _table_exists(bind, "task_move_records"):
        op.drop_table("task_move_records")
    if _table_exists(bind, "spread_proposals"):
        op.drop_table("spread_proposals")

    if _table_exists(bind, "tasks"):
        if _column_exists(bind, "tasks", "moved_count"):
            op.drop_column("tasks", "moved_count")
        if _column_exists(bind, "tasks", "moved_from_date"):
            op.drop_column("tasks", "moved_from_date")
