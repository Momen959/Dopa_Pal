"""DopaPal v1.4 Flow 1 capture: nullable draft effort/energy and nullable task deadline (FR-CAP-04..05).

Revision ID: 0002_v1_4_flow1_capture
Revises: 0001_v1_2_phase1_baseline
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_v1_4_flow1_capture"
down_revision = "0001_v1_2_phase1_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    if inspector.has_table("task_drafts"):
        with op.batch_alter_table("task_drafts") as batch_op:
            batch_op.alter_column("estimated_hours", existing_type=sa.Float(), nullable=True)
            batch_op.alter_column("energy_price", existing_type=sa.Float(), nullable=True)

    if inspector.has_table("tasks"):
        with op.batch_alter_table("tasks") as batch_op:
            batch_op.alter_column("deadline", existing_type=sa.DateTime(), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    if inspector.has_table("task_drafts"):
        op.execute(sa.text("UPDATE task_drafts SET estimated_hours = 1.0 WHERE estimated_hours IS NULL"))
        op.execute(sa.text("UPDATE task_drafts SET energy_price = 12.0 WHERE energy_price IS NULL"))
        with op.batch_alter_table("task_drafts") as batch_op:
            batch_op.alter_column("estimated_hours", existing_type=sa.Float(), nullable=False)
            batch_op.alter_column("energy_price", existing_type=sa.Float(), nullable=False)
