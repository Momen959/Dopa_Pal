"""DopaPal v1.2 Phase 1 baseline: capture task_drafts, proposal expiry, and existing schema.

Revision ID: 0001_v1_2_phase1_baseline
Revises:
Create Date: 2026-12-26
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0001_v1_2_phase1_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # Create any missing tables from ORM metadata (safe on both fresh DBs and pre-existing dev DBs).
    from app.core.database import Base
    import app.models.user  # noqa: F401
    import app.models.task  # noqa: F401
    import app.models.state  # noqa: F401
    import app.models.reward  # noqa: F401
    import app.models.integration  # noqa: F401
    import app.models.memory  # noqa: F401
    import app.models.orb  # noqa: F401

    Base.metadata.create_all(bind=bind)

    # Ensure additive v1.2 Phase 1 columns exist on pre-existing tables.
    if inspector.has_table("tasks"):
        task_cols = {c["name"] for c in inspector.get_columns("tasks")}
        for col, col_type in (
            ("external_provider", sa.String(50)),
            ("external_id", sa.String(255)),
            ("external_url", sa.String(500)),
        ):
            if col not in task_cols:
                op.add_column("tasks", sa.Column(col, col_type, nullable=True))

    if inspector.has_table("agent_pending_actions"):
        action_cols = {c["name"] for c in inspector.get_columns("agent_pending_actions")}
        if "expires_at" not in action_cols:
            op.add_column("agent_pending_actions", sa.Column("expires_at", sa.DateTime(), nullable=True))
            op.create_index("ix_agent_pending_actions_expires_at", "agent_pending_actions", ["expires_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if inspector.has_table("task_drafts"):
        op.drop_table("task_drafts")
    if inspector.has_table("agent_pending_actions"):
        action_cols = {c["name"] for c in inspector.get_columns("agent_pending_actions")}
        if "expires_at" in action_cols:
            with op.batch_alter_table("agent_pending_actions") as batch_op:
                batch_op.drop_index("ix_agent_pending_actions_expires_at")
                batch_op.drop_column("expires_at")
