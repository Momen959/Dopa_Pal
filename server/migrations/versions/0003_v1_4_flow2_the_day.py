"""DopaPal v1.4 Flow 2 (The Day): day_records, profile_fields, energy calibration, resize proposals,
and additive task/block energy columns (FR-DAY-01..22, ERD v1.4).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).

Revision ID: 0003_v1_4_flow2_the_day
Revises: 0002_v1_4_flow1_capture
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_v1_4_flow2_the_day"
down_revision = "0002_v1_4_flow1_capture"
branch_labels = None
depends_on = None


def _col_names(inspector, table: str) -> set[str]:
    if not inspector.has_table(table):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # 1. Additive columns on `tasks` (ERD Table 11, FR-DAY-03, 06, 08, TBD-09, TBD-10)
    task_cols = _col_names(inspector, "tasks")
    if task_cols:
        with op.batch_alter_table("tasks") as batch_op:
            if "energy_price" not in task_cols:
                batch_op.add_column(sa.Column("energy_price", sa.Integer(), nullable=True))
            if "intensity_class" not in task_cols:
                batch_op.add_column(sa.Column("intensity_class", sa.String(length=64), nullable=True))
            if "hard_deadline" not in task_cols:
                batch_op.add_column(
                    sa.Column("hard_deadline", sa.Boolean(), nullable=False, server_default=sa.false())
                )
            if "interest_score" not in task_cols:
                batch_op.add_column(sa.Column("interest_score", sa.Float(), nullable=True))
            if "completed_at" not in task_cols:
                batch_op.add_column(sa.Column("completed_at", sa.DateTime(), nullable=True))
            if "deleted_at" not in task_cols:
                batch_op.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))

    # 2. Additive column on `sub_blocks` (ERD Table 12 `actual_cost`, FR-DAY-07)
    sb_cols = _col_names(inspector, "sub_blocks")
    if sb_cols and "actual_cost" not in sb_cols:
        with op.batch_alter_table("sub_blocks") as batch_op:
            batch_op.add_column(sa.Column("actual_cost", sa.Integer(), nullable=True))

    # 3. Additive column on `task_drafts` (`intensity_class`, FR-DAY-06)
    draft_cols = _col_names(inspector, "task_drafts")
    if draft_cols and "intensity_class" not in draft_cols:
        with op.batch_alter_table("task_drafts") as batch_op:
            batch_op.add_column(sa.Column("intensity_class", sa.String(length=64), nullable=True))

    # 4. New table `day_records` — composite PK (account_id, day) enforces 1 record per day (ERD Rule #3)
    if not inspector.has_table("day_records"):
        op.create_table(
            "day_records",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("balance_set", sa.Integer(), nullable=False, server_default="70"),
            sa.Column("balance_spent", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("checkup_answers", sa.JSON(), nullable=True),
            sa.Column("checkup_status", sa.String(length=24), nullable=False, server_default="open"),
            sa.Column("closeout_outcome", sa.String(length=32), nullable=True),
            sa.Column("completed_summary", sa.JSON(), nullable=True),
            sa.Column("moved", sa.JSON(), nullable=True),
            sa.Column("end_of_day_hour", sa.Integer(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("account_id", "day", name="pk_day_records_account_day"),
        )
        op.create_index("ix_day_records_account_id", "day_records", ["account_id"])
        op.create_index("ix_day_records_day", "day_records", ["day"])

    # 5. New table `profile_fields` — composite PK (account_id, facet) (ERD Table 10)
    if not inspector.has_table("profile_fields"):
        op.create_table(
            "profile_fields",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("facet", sa.String(length=64), nullable=False),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("source", sa.String(length=32), nullable=False, server_default="default"),
            sa.Column("recorded_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("provisional_until", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("account_id", "facet", name="pk_profile_fields_account_facet"),
        )
        op.create_index("ix_profile_fields_account_id", "profile_fields", ["account_id"])

    # 6. New table `energy_calibration_logs` — non-null account_id (FR-DAY-07)
    if not inspector.has_table("energy_calibration_logs"):
        op.create_table(
            "energy_calibration_logs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True),
            sa.Column("sub_block_id", sa.Integer(), sa.ForeignKey("sub_blocks.id", ondelete="SET NULL"), nullable=True),
            sa.Column("intensity_class", sa.String(length=64), nullable=False),
            sa.Column("estimated_cost", sa.Integer(), nullable=False),
            sa.Column("actual_cost", sa.Integer(), nullable=False),
            sa.Column("duration_minutes", sa.Integer(), nullable=False),
            sa.Column("recorded_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_energy_calibration_logs_account_id", "energy_calibration_logs", ["account_id"])
        op.create_index("ix_energy_calibration_logs_task_id", "energy_calibration_logs", ["task_id"])
        op.create_index("ix_energy_calibration_logs_sub_block_id", "energy_calibration_logs", ["sub_block_id"])

    # 7. New table `day_resize_proposals` — non-null account_id (FR-DAY-12)
    if not inspector.has_table("day_resize_proposals"):
        op.create_table(
            "day_resize_proposals",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("reason", sa.String(length=255), nullable=False),
            sa.Column("proposed_balance", sa.Integer(), nullable=False),
            sa.Column("proposed_moves", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("resolved_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_day_resize_proposals_account_id", "day_resize_proposals", ["account_id"])
        op.create_index("ix_day_resize_proposals_day", "day_resize_proposals", ["day"])
        op.create_index("ix_day_resize_proposals_status", "day_resize_proposals", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    for tbl in ("day_resize_proposals", "energy_calibration_logs", "profile_fields", "day_records"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)

    draft_cols = _col_names(inspector, "task_drafts")
    if "intensity_class" in draft_cols:
        with op.batch_alter_table("task_drafts") as batch_op:
            batch_op.drop_column("intensity_class")

    sb_cols = _col_names(inspector, "sub_blocks")
    if "actual_cost" in sb_cols:
        with op.batch_alter_table("sub_blocks") as batch_op:
            batch_op.drop_column("actual_cost")

    task_cols = _col_names(inspector, "tasks")
    drop_task_cols = [
        c for c in ("deleted_at", "completed_at", "interest_score", "hard_deadline", "intensity_class", "energy_price")
        if c in task_cols
    ]
    if drop_task_cols:
        with op.batch_alter_table("tasks") as batch_op:
            for col in drop_task_cols:
                batch_op.drop_column(col)
