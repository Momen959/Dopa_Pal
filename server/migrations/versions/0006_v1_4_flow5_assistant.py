"""DopaPal v1.4 Flow 5 (The In-App Assistant): assistant_conversations and assistant_proposals
with atomic ChangeSet support, parent_proposal_id edit lineage, non-null expires_at, and
DB CHECK constraint on state (FR-AST-01..09, ERD v1.4 §17.5).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).

Revision ID: 0006_v1_4_flow5_assistant
Revises: 0005_v1_4_flow4_sync_queue
Create Date: 2026-12-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0006_v1_4_flow5_assistant"
down_revision = "0005_v1_4_flow4_sync_queue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # 1. `assistant_conversations` — ERD v1.4 Table 17 `conversation`
    if not inspector.has_table("assistant_conversations"):
        op.create_table(
            "assistant_conversations",
            sa.Column("conversation_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
            sa.Column("started_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_assistant_conversations_account_id", "assistant_conversations", ["account_id"])

    # 2. `assistant_proposals` — ERD v1.4 Table 19 `proposal`
    if not inspector.has_table("assistant_proposals"):
        op.create_table(
            "assistant_proposals",
            sa.Column("proposal_id", sa.String(length=64), primary_key=True),
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column(
                "conversation_id",
                sa.String(length=64),
                sa.ForeignKey("assistant_conversations.conversation_id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "parent_proposal_id",
                sa.String(length=64),
                sa.ForeignKey("assistant_proposals.proposal_id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("tool_name", sa.String(length=64), nullable=False),
            sa.Column("summary", sa.String(length=500), nullable=False),
            sa.Column("changes", sa.JSON(), nullable=False),
            sa.Column("result_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("state", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("resolved_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "state IN ('pending', 'accepted', 'cancelled', 'expired')",
                name="ck_assistant_proposals_state",
            ),
        )
        op.create_index("ix_assistant_proposals_account_id", "assistant_proposals", ["account_id"])
        op.create_index("ix_assistant_proposals_conversation_id", "assistant_proposals", ["conversation_id"])
        op.create_index("ix_assistant_proposals_parent_proposal_id", "assistant_proposals", ["parent_proposal_id"])
        op.create_index("ix_assistant_proposals_tool_name", "assistant_proposals", ["tool_name"])
        op.create_index("ix_assistant_proposals_created_at", "assistant_proposals", ["created_at"])
        op.create_index("ix_assistant_proposals_expires_at", "assistant_proposals", ["expires_at"])
        op.create_index("ix_assistant_proposals_state", "assistant_proposals", ["state"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    for tbl in ("assistant_proposals", "assistant_conversations"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
