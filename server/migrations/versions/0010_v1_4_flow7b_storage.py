"""DopaPal v1.4 Flow 7b (Storage): `users.storage_mode_chosen_at` & durable `storage_move_journals`
table supporting verified copy -> verify -> flip -> purge storage moves and crash recovery
(FR-ACC-05..09, FR-ACC-12, FR-ACC-13, FR-SET-04, FR-SET-07, NFR-ENC-03).

Revision ID: 0010_v1_4_flow7b_storage
Revises: 0009_v1_4_flow7a_accounts
Create Date: 2026-12-28

Strictly additive & reversible. New table `storage_move_journals` carries a non-null `account_id`
referencing `users.id`.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_v1_4_flow7b_storage"
down_revision = "0009_v1_4_flow7a_accounts"
branch_labels = None
depends_on = None


def _table_exists(bind, table_name: str) -> bool:
    return sa.inspect(bind).has_table(table_name)


def _column_exists(bind, table_name: str, column_name: str) -> bool:
    cols = {c["name"] for c in sa.inspect(bind).get_columns(table_name)}
    return column_name in cols


def upgrade() -> None:
    bind = op.get_bind()

    if _table_exists(bind, "users") and not _column_exists(bind, "users", "storage_mode_chosen_at"):
        op.add_column(
            "users",
            sa.Column("storage_mode_chosen_at", sa.DateTime(), nullable=True),
        )
        # Preserve existing pre-7b server accounts cleanly without forcing re-onboarding on existing data
        bind.execute(
            sa.text(
                "UPDATE users SET storage_mode_chosen_at = COALESCE(created_at, CURRENT_TIMESTAMP) "
                "WHERE storage_mode_chosen_at IS NULL"
            )
        )

    if not _table_exists(bind, "storage_move_journals"):
        op.create_table(
            "storage_move_journals",
            sa.Column("move_id", sa.String(length=64), primary_key=True, nullable=False),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("direction", sa.String(length=32), nullable=False),
            sa.Column("source_mode", sa.String(length=24), nullable=False),
            sa.Column("target_mode", sa.String(length=24), nullable=False),
            sa.Column("state", sa.String(length=24), nullable=False, server_default="started"),
            sa.Column("source_counts_json", sa.JSON(), nullable=False),
            sa.Column("source_checksums_json", sa.JSON(), nullable=False),
            sa.Column("dest_counts_json", sa.JSON(), nullable=True),
            sa.Column("dest_checksums_json", sa.JSON(), nullable=True),
            sa.Column("verified_at", sa.DateTime(), nullable=True),
            sa.Column("flipped_at", sa.DateTime(), nullable=True),
            sa.Column("purged_at", sa.DateTime(), nullable=True),
            sa.Column("error_detail", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "direction IN ('server_to_device', 'device_to_server')",
                name="ck_storage_move_journals_direction",
            ),
            sa.CheckConstraint(
                "source_mode IN ('server', 'device')",
                name="ck_storage_move_journals_source_mode",
            ),
            sa.CheckConstraint(
                "target_mode IN ('server', 'device')",
                name="ck_storage_move_journals_target_mode",
            ),
            sa.CheckConstraint(
                "state IN ('started', 'copied', 'verified', 'flipped', 'completed', 'rolled_back', 'failed')",
                name="ck_storage_move_journals_state",
            ),
        )
        op.create_index("ix_storage_move_journals_account_id", "storage_move_journals", ["account_id"])
        op.create_index(
            "ix_storage_move_journals_account_state",
            "storage_move_journals",
            ["account_id", "state"],
        )


def downgrade() -> None:
    bind = op.get_bind()

    if _table_exists(bind, "storage_move_journals"):
        op.drop_table("storage_move_journals")

    if _table_exists(bind, "users") and _column_exists(bind, "users", "storage_mode_chosen_at"):
        op.drop_column("users", "storage_mode_chosen_at")
